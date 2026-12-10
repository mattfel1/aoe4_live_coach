#!/usr/bin/env python3
"""Post-game breakdown from aoe4world's game summary plus the coach's own log.

  python review.py                 # your last finished ranked/quick match game
  python review.py --game 264281707
  python review.py --no-ai         # skip the model's "3 things to fix"

The coach runs this automatically when it sees a game end. Everything in the report is
computed from data; the optional AI part only gets those numbers.
"""
import argparse
import collections
import json
import os
import re
import sys
import time
import urllib.error
import urllib.request
from pathlib import Path

import frames
import knowledge
import player_profile
import samba  # also loads .env
from rules import FLOAT_BASE, NEXT_AGE_COST, fmt, spend_advice, stone_advice

LOGS = Path(__file__).resolve().parent / "logs"
API = "https://aoe4world.com/api/v0/players/{pid}/games/last"
SUMMARY = "https://aoe4world.com/players/{pid}/games/{gid}/summary"
EXCLUDE = re.compile(r"villager|scout|trader|fishing|caravan|ship|boat|dhow|junk|galley|hulk|canoe")


class Problem(str):
    """A problem line, plus when it happened (start, end or None) for the review's screenshots."""
    def __new__(cls, text: str, t0: float | None = None, t1: float | None = None):
        p = super().__new__(cls, text)
        p.at = None if t0 is None else (t0, t1)
        return p


def _get(url: str):
    req = urllib.request.Request(url, headers={"User-Agent": "aoe4-coach"})
    return json.load(urllib.request.urlopen(req, timeout=20))


def fetch_summary(pid: str, gid: int, wait: float = 0) -> dict | None:
    """aoe4world needs a little while after a game to build the summary; retry up to `wait` s."""
    deadline = time.time() + wait
    while True:
        try:
            s = _get(SUMMARY.format(pid=pid, gid=gid))
            if s.get("players") and any(p.get("build_order") for p in s["players"]):
                return s
        except (urllib.error.URLError, json.JSONDecodeError):
            pass
        if time.time() >= deadline:
            return None
        time.sleep(20)


def find_logs(started: float, duration: float) -> list[Path]:
    """Coach log folders (named by local start time) that belong to this game."""
    out = []
    for d in sorted(LOGS.glob("2*-*")):
        try:
            t = time.mktime(time.strptime(d.name, "%Y%m%d-%H%M%S"))
        except ValueError:
            continue
        if started - 180 <= t <= started + duration and (d / "states.jsonl").exists():
            out.append(d)
    return out


def load_reads(dirs: list[Path]) -> list[dict]:
    rows = []
    for d in dirs:
        for line in open(d / "states.jsonl", encoding="utf-8"):
            r = json.loads(line)
            if "t" in r:
                rows.append(r)
    return sorted(rows, key=lambda r: r["t"])


# ---------------------------------------------------------------- analysis helpers
def ages(p: dict) -> dict[int, float]:
    """Age reached -> time. 'actions' covers every civ (Abbasid ages via wings, which leave
    the build order's Age entries empty); the build order is the fallback."""
    acts = p.get("actions") or {}
    out = {n: min(acts[k]) for n, k in ((2, "feudal_age"), (3, "castle_age"), (4, "imperial_age"))
           if acts.get(k)}
    if out:
        return out
    for b in p["build_order"]:
        m = re.search(r"(\d)$", b.get("icon", ""))
        if b.get("type") == "Age" and m and b.get("finished"):
            out[int(m.group(1))] = min(b["finished"])
    return out


def age_at(t: float, a: dict[int, float]) -> int:
    return max([1] + [n for n, at in a.items() if at <= t])


def army(p: dict) -> dict[str, list]:
    """unit id -> [count, unit] using game ids (icon names mislead)."""
    idx = knowledge.unit_by_pbgid(p["civilization"])
    out: dict[str, list] = {}
    for b in p["build_order"]:
        if b.get("type") != "Unit" or EXCLUDE.search(b.get("icon", "")):
            continue
        n = len(b.get("finished", []))
        u = idx.get(b.get("pbgid"))
        if not n:
            continue
        if u is None:  # not in the data: keep it, by icon name, without class info
            name = b["icon"].split("/")[-1].replace("_", " ").title()
            u = {"id": name, "name": name, "class": "", "bonus": []}
        out.setdefault(u["id"], [0, u])[0] += n
    return out


def deaths(p: dict, who: str) -> list[tuple]:
    """(time, who, name, cost, is_villager) for every unit of this player that died."""
    idx = knowledge.unit_by_pbgid(p["civilization"])
    out = []
    for b in p["build_order"]:
        icon = b.get("icon", "")
        if b.get("type") != "Unit" or not b.get("destroyed"):
            continue
        vil = "villager" in icon
        if not vil and EXCLUDE.search(icon):
            continue
        u = idx.get(b.get("pbgid"))
        name = "Villager" if vil else (nice(u) if u else icon.split("/")[-1].replace("_", " ").title())
        cost = 50 if vil else (u or {}).get("cost", 0)
        out += [(t, who, name, cost, vil) for t in b["destroyed"]]
    return out


def fights(me: dict, foes: list[dict], gap: float = 25, min_deaths: int = 6) -> list[dict]:
    """Group unit deaths (both sides) into fights: deaths less than `gap` s apart belong to the
    same fight; keep the ones where at least `min_deaths` units died."""
    ev = sorted(deaths(me, "me") + [d for f in foes for d in deaths(f, "them")])
    groups, cur = [], []
    for e in ev:
        if cur and e[0] - cur[-1][0] > gap:
            groups.append(cur)
            cur = []
        cur.append(e)
    if cur:
        groups.append(cur)
    out = []
    for g in groups:
        if len(g) < min_deaths:
            continue
        side = {}
        for who in ("me", "them"):
            ds = [d for d in g if d[1] == who]
            side[who] = {"value": sum(d[3] for d in ds), "vils": sum(d[4] for d in ds),
                         "units": collections.Counter(d[2] for d in ds if not d[4])}
        out.append({"start": g[0][0], "end": g[-1][0], **side})
    return out


def alive_at(p: dict, t: float) -> tuple[int, int]:
    """(army value in resources, villagers) this player had alive at time t."""
    idx = knowledge.unit_by_pbgid(p["civilization"])
    value = vils = 0
    for b in p["build_order"]:
        icon = b.get("icon", "")
        if b.get("type") != "Unit":
            continue
        n = sum(x <= t for x in b.get("finished", [])) - sum(x <= t for x in b.get("destroyed", []))
        if "villager" in icon:
            vils += n
        elif not EXCLUDE.search(icon):
            value += n * (idx.get(b.get("pbgid")) or {}).get("cost", 0)
    return max(value, 0), max(vils, 0)


def age_trade(me: dict, foes: list[dict], n: int, end: float, step: float = 20) -> dict | None:
    """Was being later to age n than the opponent a good trade? While you're the age behind,
    your army should be at least as big as theirs: you spent the resources on units instead.
    Returns None if you weren't late, else {late_s, from, to, behind_at, you, them} where
    behind_at is the first moment your army fell clearly behind (None = it never did)."""
    mine = ages(me).get(n)
    theirs = min((ages(f)[n] for f in foes if n in ages(f)), default=None)
    if theirs is None or (mine is not None and mine - theirs <= 30):
        return None
    to = mine if mine is not None else end
    out = {"late_s": round(to - theirs), "from": theirs, "to": to, "behind_at": None,
           "never": mine is None, "you": 0, "them": 0}
    t = theirs
    while t <= to:
        you = alive_at(me, t)[0]
        them = sum(alive_at(f, t)[0] for f in foes)
        if them - you > 200 and you < 0.9 * them:  # clearly behind, not noise
            out.update(behind_at=t, you=you, them=them)
            break
        t += step
    return out


def age_trade_line(label: str, a: dict) -> str:
    late = f"{a['late_s']}s" if not a["never"] else "never reached it"
    if a["behind_at"] is None:
        return (f"  - Later {label} ({late}) was a fair trade: your army stayed at least even "
                f"with theirs until you aged up.")
    return (f"  - Later {label} ({late}) cost you: at {fmt(a['behind_at'])}, still an age behind, your army "
            f"was {a['you']} vs their {a['them']}. Those resources should have gone into aging up.")


def _losses(s: dict) -> str:
    parts = [f"{n} {u}" for u, n in s["units"].most_common(3)]
    if s["vils"]:
        parts.append(f"{s['vils']} villager" + "s" * (s["vils"] > 1))
    return f"{s['value']} res" + (f" ({', '.join(parts)})" if parts else "")


_SHIP = re.compile(r"galley|hulk|cog|junk|dhow|baghlah|lodya|carrack|xebec|baochuan|galleass|dromon|"
                   r"canoe|drakkar|longship|atakebune|warship|demolition|fireship|explosive|general_ship")


def water(p: dict) -> dict[str, list]:
    """Times of docks built, fishing boats and warships made (aoe4world puts some of these
    under 'unknown' event codes, so take every timestamp)."""
    out = {"docks": [], "fish": [], "war": []}
    for b in p["build_order"]:
        name = b.get("icon", "").split("/")[-1]
        ts = sorted(t for k in ("finished", "constructed") for t in b.get(k) or []) + sorted(
            t for v in (b.get("unknown") or {}).values() for t in v)
        if re.search(r"dock|harbor", name) and b.get("type") == "Building":
            out["docks"] += ts
        elif "fishing" in name:
            out["fish"] += ts
        elif b.get("type") == "Unit" and _SHIP.search(name) and "transport" not in name and "trade" not in name:
            out["war"] += ts
    return {k: sorted(v) for k, v in out.items()}


WATER_MAPS = LOGS / "water_maps.json"  # maps where someone built a dock in your games


def remember_water_map(name: str | None) -> None:
    if not name:
        return
    try:
        maps = set(json.loads(WATER_MAPS.read_text(encoding="utf-8")))
    except (OSError, ValueError):
        maps = set()
    if name not in maps:
        WATER_MAPS.parent.mkdir(parents=True, exist_ok=True)
        WATER_MAPS.write_text(json.dumps(sorted(maps | {name})), encoding="utf-8")


def is_water_map(name: str | None) -> bool:
    try:
        return bool(name) and name in json.loads(WATER_MAPS.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return False


def nice(u: dict) -> str:
    return re.sub(r"^(Early|Hardened|Veteran|Elite) ", "", u["name"])


def nearest(reads: list[dict], t: float, within: float = 10) -> dict | None:
    if not reads:
        return None
    r = min(reads, key=lambda r: abs(r["t"] - t))
    return r if abs(r["t"] - t) <= within else None


# ---------------------------------------------------------------- report
GAME = "https://aoe4world.com/api/v0/players/{pid}/games/{gid}"
GAMES = "https://aoe4world.com/api/v0/players/{pid}/games?limit={n}"


def win_chance(pid: str, gid, result: str | None) -> str | None:
    """Pre-game win probability from aoe4world's hidden MMR (team average in team games),
    with the standard Elo formula. On Matt's last 245 ranked 1v1s (checked 2026-12-09) it was
    well calibrated: predicted 38/50/59% in three buckets, actual 36/53/59%."""
    try:
        g = _get(GAME.format(pid=pid, gid=gid))
    except Exception:
        return None
    mine = them = None
    for team in g.get("teams", []):
        ps = [p.get("player", p) for p in team]
        mmrs = [p.get("mmr") or p.get("rating") for p in ps]
        if not mmrs or None in mmrs:
            return None
        avg = sum(mmrs) / len(mmrs)
        if any(str(p.get("profile_id")) == str(pid) for p in ps):
            mine = avg
        else:
            them = avg if them is None else (them + avg) / 2
    if mine is None or them is None:
        return None
    p = 1 / (1 + 10 ** ((them - mine) / 400))
    verdict = ""
    if result == "win" and p < 0.4:
        verdict = " Upset win."
    elif result == "loss" and p > 0.6:
        verdict = " Upset loss."
    return (f"Win chance by hidden MMR: {p:.0%} ({int(mine)} vs {int(them)})."
            + verdict)


def build(summary: dict, pid: str, reads: list[dict]) -> tuple[str, list[str], list[str]]:
    """(full report, problems this game as one-liners, areas that were fine)."""
    me = next(p for p in summary["players"] if str(p["profile_id"]) == str(pid))
    foes = [p for p in summary["players"] if p.get("team") != me.get("team")]
    L, bad, ok = [], [], []
    civ = lambda p: p["civilization"].replace("_", " ").title()
    civs = " + ".join(civ(f) for f in foes)
    L.append(f"# {civ(me)} vs {civs}: {me.get('result', '?').upper()}")
    L.append(f"{summary.get('map_name', '?')}, {fmt(summary.get('duration', 0))}, game {summary['game_id']}")
    odds = win_chance(pid, summary["game_id"], me.get("result"))
    if odds:
        L.append(odds)

    # Ages
    my_ages = ages(me)
    L.append("\n## Age-ups")
    for n, label in ((2, "Feudal"), (3, "Castle"), (4, "Imperial")):
        mine = fmt(my_ages[n]) if n in my_ages else "-"
        theirs = ", ".join(fmt(ages(f)[n]) if n in ages(f) else "-" for f in foes)
        L.append(f"- {label}: you {mine}, them {theirs}")
        a = age_trade(me, foes, n, summary.get("duration", 0))
        if a:
            L.append(age_trade_line(label, a))
            if a["behind_at"] is not None:
                bad.append(Problem(f"Late {label} ({mine} vs their {theirs}) cost you: at {fmt(a['behind_at'])} your army "
                                   f"was {a['you']} vs their {a['them']}. That should have gone into aging up.",
                                   a["behind_at"]))

    # Villagers
    vil = [b for b in me["build_order"] if b.get("type") == "Unit" and "villager" in b.get("icon", "")]
    made = sorted(t for b in vil for t in b.get("finished", []))
    lost = sum(len(b.get("destroyed", [])) for b in vil)
    gaps = sorted(((b - a, a) for a, b in zip(made, made[1:]) if b - a > 40), reverse=True)
    L.append("\n## Villagers")
    L.append(f"- Made {len(made)}, lost {lost}.")
    if gaps:
        L.append("- Production gaps over 40s: " + ", ".join(f"{int(g)}s at {fmt(a)}" for g, a in gaps[:5]))
    else:
        L.append("- No production gaps over 40s.")
    if sum(g for g, _ in gaps) > 120:
        bad.append(Problem(f"Villager production stopped for {int(sum(g for g, _ in gaps))}s in total: "
                           + ", ".join(f"{int(g)}s at {fmt(a)}" for g, a in gaps[:3]),
                           gaps[0][1], gaps[0][1] + gaps[0][0]))
    else:
        ok.append("villager production")
    # Villager raiding, both ways: losing 11 means little if you killed 20.
    def vil_deaths(p):
        return sorted(t for b in p["build_order"] if b.get("type") == "Unit" and "villager" in b.get("icon", "")
                      for t in b.get("destroyed", []))
    mine_d, theirs_d = vil_deaths(me), sorted(t for f in foes for t in vil_deaths(f))
    killed = len(theirs_d)
    events = sorted([(t, 1) for t in theirs_d] + [(t, -1) for t in mine_d])  # +1 = you're ahead
    lead, flip = 0, None
    best = (0, None)
    for t, d in events:
        lead += d
        if lead > best[0]:
            best = (lead, t)
        if lead < 0 and best[0] > 0 and flip is None:
            flip = t  # you were ahead on villager kills until here
    L.append(f"- Villager kills: you killed {killed}, lost {lost}."
             + (f" You were ahead by up to {best[0]} (at {fmt(best[1])})" if best[0] > 0 else "")
             + (f", behind from {fmt(flip)}." if flip else ("." if best[0] > 0 else "")))
    if lost >= 10 and lost > killed:
        # Show the worst burst of villager deaths (most within 30s)
        burst = max(mine_d, key=lambda t: sum(t <= u <= t + 30 for u in mine_d)) if mine_d else None
        bad.append(Problem(f"Lost {lost} villagers and killed {killed}"
                           + (f"; you were ahead until {fmt(flip)}" if flip else "") + ".",
                           burst, None if burst is None else burst + 30))
    elif killed >= 5 and killed >= lost:
        ok.append(f"villager raiding ({killed} killed, {lost} lost)")

    # Floating resources (aoe4world 20s samples), with what the coach would have advised
    res = me.get("resources", {})
    ts = res.get("timestamps", [])
    L.append("\n## Floating resources")
    any_float = False
    for r in ("food", "wood", "gold", "stone"):
        over = []
        for i, t in enumerate(ts):
            a = age_at(t, my_ages)
            lim = FLOAT_BASE.get(a, 800) + NEXT_AGE_COST.get(a, {}).get(r, 0)
            if res[r][i] > lim:
                over.append((res[r][i], t))
        if len(over) < 3:  # under a minute: not a pattern
            continue
        any_float = True
        peak, pt = max(over)
        line = f"- {r.title()}: banked for ~{len(over) * 20 // 60} min, peak {int(peak)} at {fmt(pt)}"
        rd = nearest(reads, pt)
        code = knowledge.civ_code(me.get("civilization"))
        if rd and isinstance(rd.get("vils_food"), int):
            line += (f" (vils F{rd.get('vils_food')} W{rd.get('vils_wood')} G{rd.get('vils_gold')}"
                     f" S{rd.get('vils_stone')}). Fix: {spend_advice(r, rd, age_at(pt, my_ages), code)}")
        elif r == "stone":
            i = ts.index(pt)
            line += f". Fix: {stone_advice(age_at(pt, my_ages), code, int(res['stone'][i]), int(res['wood'][i]))}"
        L.append(line)
        bad.append(Problem(line[2:], pt))
    if not any_float:
        L.append("- Nothing banked for more than a minute.")
        ok.append("spending")
    g, s = me.get("total_resources_gathered", {}), me.get("total_resources_spent", {})
    L.append(f"- Gathered {g.get('total', '?')}, spent {s.get('total', '?')}.")

    # Idle villagers (coach log only)
    if reads:
        idle_s, peak = 0.0, (0, 0)
        for a, b in zip(reads, reads[1:]):
            n = a.get("idle_villagers") or 0
            if isinstance(n, int) and n >= 2:
                idle_s += min(b["t"] - a["t"], 10)
            if isinstance(n, int) and n > peak[0]:
                peak = (n, a["t"])
        L.append("\n## Idle villagers (from the coach's reads)")
        L.append(f"- 2+ idle for about {int(idle_s // 60)}m{int(idle_s % 60):02d}s total; "
                 f"peak {peak[0]} at {fmt(peak[1])}.")
        if idle_s > 120:
            bad.append(Problem(f"2+ idle villagers for {int(idle_s // 60)}m{int(idle_s % 60):02d}s; "
                               f"peak {peak[0]} at {fmt(peak[1])}.", peak[1]))
        else:
            ok.append("idle villagers")

    # Army vs army, checked against counters from game data
    mine = army(me)
    theirs: dict[str, list] = {}
    for f in foes:
        for k, (n, u) in army(f).items():
            theirs.setdefault(k, [0, u])[0] += n
    my_total, their_total = sum(n for n, _ in mine.values()), sum(n for n, _ in theirs.values())
    L.append("\n## Armies")
    for label, a, total in (("You", mine, my_total), ("Them", theirs, their_total)):
        top = sorted(a.values(), key=lambda x: -x[0])
        main = sum(1 for n, _ in top if total and n / total >= 0.08)
        L.append(f"- {label}: {total} units, {main} main types: "
                 + ", ".join(f"{n} {nice(u)}" for n, u in top[:8]))
    top_age = max([1] + list(my_ages))  # only units you could actually build count as answers
    L.append(f"\nTheir main units, and your units with bonus damage against them "
             f"(up to {knowledge.AGES[top_age]}, the age you reached):")
    for n, e in sorted(theirs.values(), key=lambda x: -x[0]):
        if not their_total or n / their_total < 0.10 or not e["class"]:
            continue
        ans = knowledge.answers(me["civilization"], e, top_age)
        made_ans = ", ".join(f"{nice(u)} ({mine.get(u['id'], [0])[0]} made)" for u in ans) or "none"
        later = [u for u in knowledge.answers(me["civilization"], e) if u["age"] > top_age]
        nxt = (f" (next age: {', '.join(nice(u) for u in later if u['age'] == top_age + 1)})"
               if any(u["age"] == top_age + 1 for u in later) else "")
        L.append(f"- {n} {nice(e)} [{e['class']}]: {made_ans}{nxt}")
        if n >= 10 and ans and sum(mine.get(u["id"], [0])[0] for u in ans) < n / 2:
            bad.append(f"They made {n} {nice(e)}; your answers in {knowledge.AGES[top_age]}: {made_ans}.")
        elif n >= 10 and not ans and nxt:
            bad.append(f"They made {n} {nice(e)} and you had no answer in {knowledge.AGES[top_age]}"
                       f"{nxt}: aging up was the fix.")
    L.append("\nYour main units, and how many of their counters they made:")
    their_units = [u for f in foes for u in knowledge.units(f["civilization"])]
    for n, u in sorted(mine.values(), key=lambda x: -x[0]):
        if not my_total or n / my_total < 0.10 or not u["class"]:
            continue
        hits = [(theirs[c["id"]][0], nice(c)) for c in their_units
                if c["id"] in theirs and c["id"] not in knowledge.NOT_ARMY_ANSWERS and knowledge.beats(c, u)]
        made_c = ", ".join(f"{k} {name}" for k, name in sorted(hits, reverse=True)) or "none"
        L.append(f"- {n} {nice(u)} [{u['class']}]: they made {made_c}")
        if n >= 10 and sum(k for k, _ in hits) >= 2 * n:
            bad.append(f"You made {n} {nice(u)} into {made_c}, which counter them.")
    if my_total and sum(1 for n, _ in mine.values() if n / my_total >= 0.08) >= 5:
        bad.append("Army spread over 5+ unit types: " + ", ".join(
            f"{n} {nice(u)}" for n, u in sorted(mine.values(), key=lambda x: -x[0])[:6]))

    # Water: docks, fishing boats, warships
    mw = water(me)
    tw = {k: sorted(t for f in foes for t in water(f)[k]) for k in ("docks", "fish", "war")}
    if tw["docks"] or mw["docks"]:
        L.append("\n## Water")
        for label, w in (("You", mw), ("Them", tw)):
            first = f" (first at {fmt(w['docks'][0])})" if w["docks"] else ""
            L.append(f"- {label}: {len(w['docks'])} docks{first}, {len(w['fish'])} fishing boats, "
                     f"{len(w['war'])} warships")
        # A water boom left alone: 8+ fishing boats, and no warship of yours within 3 minutes
        # of their 8th boat (later than that, the boom has already paid off).
        if len(tw["fish"]) >= 8 and len(mw["fish"]) < len(tw["fish"]) / 2:
            deadline = tw["fish"][7] + 180
            if not mw["war"] or mw["war"][0] > deadline:
                since = f" from {fmt(tw['docks'][0])}" if tw["docks"] else ""
                yours = (f"your first warship came at {fmt(mw['war'][0])}" if mw["war"]
                         else "you never built a warship")
                bad.append(Problem(f"They boomed on water ({len(tw['docks'])} docks{since}, {len(tw['fish'])} fishing "
                                   f"boats, the 8th at {fmt(tw['fish'][7])}) and {yours}.", tw["fish"][7]))

    # Fights, from when units died (both sides), valued at unit cost
    fs = fights(me, foes)
    L.append("\n## Fights (6+ units dead within 25s of each other)")
    if fs:
        lost = sum(f["me"]["value"] for f in fs)
        killed = sum(f["them"]["value"] for f in fs)
        won = sum(f["them"]["value"] > f["me"]["value"] for f in fs)
        L.append(f"- {len(fs)} fights, you came out ahead in {won}. Lost {lost} res, killed {killed} res.")
        for f in sorted(fs, key=lambda f: -(f["me"]["value"] + f["them"]["value"]))[:6]:
            verdict = "won" if f["them"]["value"] > f["me"]["value"] else "lost"
            L.append(f"- {fmt(f['start'])}-{fmt(f['end'])} ({verdict}): you lost {_losses(f['me'])}; "
                     f"they lost {_losses(f['them'])}")
        worst = max(fs, key=lambda f: f["me"]["value"] - f["them"]["value"])
        if worst["me"]["value"] > 1.3 * worst["them"]["value"] and worst["me"]["value"] >= 800:
            bad.append(Problem(f"Worst fight {fmt(worst['start'])}-{fmt(worst['end'])}: you lost {_losses(worst['me'])}; "
                               f"they lost {_losses(worst['them'])}.", worst["start"], worst["end"]))
        elif lost <= killed:
            ok.append("fights")
    else:
        L.append("- No fights found.")

    # How well the coach read the HUD
    if reads and ts:
        good = tot = 0
        for rd in reads:
            i = min(range(len(ts)), key=lambda k: abs(ts[k] - rd["t"]))
            if abs(ts[i] - rd["t"]) > 2:
                continue
            for r in ("food", "wood", "gold"):
                if isinstance(rd.get(r), int):
                    tot += 1
                    good += abs(rd[r] - res[r][i]) <= max(30, 0.1 * res[r][i])
        if tot:
            L.append(f"\n_Coach HUD reads: {good}/{tot} stockpile reads within 10% of aoe4world._")
    return "\n".join(L), bad, ok


def metrics(summary: dict, pid: str, reads: list[dict]) -> dict:
    """The numbers the long-term profile tracks for one game (see profile.py)."""
    me = next(p for p in summary["players"] if str(p["profile_id"]) == str(pid))
    foes = [p for p in summary["players"] if p.get("team") != me.get("team")]
    my_ages = ages(me)
    their_castle = min((ages(f)[3] for f in foes if 3 in ages(f)), default=None)

    made = sorted(t for b in me["build_order"] if b.get("type") == "Unit" and "villager" in b.get("icon", "")
                  for t in b.get("finished", []))
    gaps = sum(b - a for a, b in zip(made, made[1:]) if b - a > 40)

    res = me.get("resources", {})
    over = 0
    for r in ("food", "wood", "gold", "stone"):
        for i, t in enumerate(res.get("timestamps", [])):
            a = age_at(t, my_ages)
            over += res[r][i] > FLOAT_BASE.get(a, 800) + NEXT_AGE_COST.get(a, {}).get(r, 0)

    idle = None
    if reads:
        idle = sum(min(b["t"] - a["t"], 10) for a, b in zip(reads, reads[1:])
                   if isinstance(a.get("idle_villagers"), int) and a["idle_villagers"] >= 2)

    mine = army(me)
    theirs: dict[str, list] = {}
    for f in foes:
        for k, (n, u) in army(f).items():
            theirs.setdefault(k, [0, u])[0] += n
    my_total, their_total = sum(n for n, _ in mine.values()), sum(n for n, _ in theirs.values())
    fs = fights(me, foes)
    counter = None
    if their_total:
        n, e = max(theirs.values(), key=lambda x: x[0])
        if n >= 15 and n / their_total >= 0.25 and e["class"]:
            answers = knowledge.answers(me["civilization"], e, max([1] + list(my_ages)))
            # How the fights went once their main unit was on the field: not building the
            # counter only matters if it cost you.
            first = min((t for f in foes for b in f["build_order"]
                         if knowledge.unit_by_pbgid(f["civilization"]).get(b.get("pbgid"), {}).get("id") == e["id"]
                         for t in b.get("finished", [])), default=0)
            later = [f for f in fs if f["end"] >= first]
            counter = {"unit": nice(e), "count": n,
                       "answers": [nice(u) for u in answers],
                       "made": sum(mine.get(u["id"], [0])[0] for u in answers),
                       "fights": len(later),
                       "fight_lost": sum(f["me"]["value"] for f in later),
                       "fight_killed": sum(f["them"]["value"] for f in later)}

    return {
        "game_id": summary["game_id"],
        "started": summary.get("started_at"),
        "civ": me["civilization"],
        "vs": [f["civilization"] for f in foes],
        "team": len(summary["players"]) > 2,
        "result": me.get("result"),
        "castle": my_ages.get(3), "their_castle": their_castle,
        "castle_trade": (lambda a: None if a is None else ("bad" if a["behind_at"] is not None else "fair"))(
            age_trade(me, foes, 3, summary.get("duration", 0))),
        "vil_gap_s": round(gaps), "vils_lost": sum(len(b.get("destroyed", [])) for b in me["build_order"]
                                                    if b.get("type") == "Unit" and "villager" in b.get("icon", "")),
        "float_min": round(over * 20 / 60, 1),
        "idle_s": None if idle is None else round(idle),
        "army_types": sum(1 for n, _ in mine.values() if my_total and n / my_total >= 0.08),
        "counter": counter,
        "fight_lost": sum(f["me"]["value"] for f in fs),
        "fight_killed": sum(f["them"]["value"] for f in fs),
    }


def ai_fixes(report: str, problems: list[str] | None = None, fine: list[str] | None = None) -> str | None:
    if problems is not None:
        report += ("\n\nPROBLEMS FOUND (pick your 3 fixes from these, most costly first):\n"
                   + "\n".join(f"- {p}" for p in problems or ["none"])
                   + ("\nFINE THIS GAME (never give a fix about these): " + ", ".join(fine) if fine else ""))
    prompt = f"""You are an Age of Empires IV coach. Below is a post-game report computed from
game data. Using ONLY facts in this report (no outside claims about civs or balance), give the
3 most impactful things for the player to fix next game, most important first. Each one line,
max 25 words, concrete (times, unit names, numbers). No praise, no intro.
Weigh every section: age-up timing vs the opponent (a later age-up is only a mistake when the
report says it "cost you"; "a fair trade" is NOT a mistake, don't mention it), army composition vs the counter lists
(making a unit the opponent massed counters for, or too few of the units that counter their
main army, is usually the most costly mistake), fights lost on trade, banked resources, idle
villagers, production gaps. Every fix must be about something that happened in THIS game.
For banked resources use the "Fix:" given in the data. Stone never buys military production
(except Mongol Ovoo double production and Golden Horde units): it goes into keeps, towers,
outposts, extra TCs and civ-specific stone techs or landmarks.
Only the problems listed after "Recurring problems that happened again this game" may be called
recurring, and those come first; ignore the rest of the Trends section.

{report}"""
    try:
        return samba._ask(samba.TIP_MODEL, prompt, 300, timeout=60).strip()
    except Exception as e:
        print("AI summary failed:", e)
        return None


def with_trends(report: str, gid) -> str:
    """Insert the recent-games trend section after the 2-line header."""
    p = player_profile.load()
    lines = player_profile.trend_lines(p)
    if len(player_profile.recent(p)) < 2 or not lines:
        return report
    games = [f"  {i + 1}. {player_profile.details(g)}" for i, g in enumerate(player_profile.recent(p))]
    again = player_profile.repeated_in(gid, p)
    again_line = "Recurring problems that happened again this game: " + ("; ".join(again) if again else "none")
    head, _, rest = report.partition("\n\n")
    return (f"{head}\n\n## Trends (last {len(games)} games, oldest first; x = happened)\n"
            + "\n".join(lines) + "\n" + "\n".join(games) + f"\n**{again_line}**\n\n{rest}")


def rebuild_profile(pid: str) -> None:
    """Recompute logs/profile.json from every saved aoe4world summary."""
    seen = {}
    for f in sorted(LOGS.rglob("aoe4world_summary*.json")):
        try:
            s = json.loads(f.read_text(encoding="utf-8"))
        except ValueError:
            continue
        if s.get("game_id") and any(str(p.get("profile_id")) == str(pid) for p in s.get("players", [])):
            seen[s["game_id"]] = s
    for s in seen.values():
        dirs = find_logs(s.get("started_at", 0), s.get("duration", 0))
        player_profile.add(metrics(s, pid, load_reads(dirs)))
        if any(water(p)["docks"] for p in s["players"]):
            remember_water_map(s.get("map_name"))
    print(f"Profile rebuilt from {len(seen)} games: {player_profile.PATH}")
    print("\n".join(player_profile.trend_lines()))
    for g in player_profile.recent():
        print("  " + player_profile.details(g))


def run(pid: str, gid: int | None = None, log_dirs: list[Path] | None = None,
        wait: float = 0, ai: bool = True) -> Path | None:
    if gid is None:
        g = _get(API.format(pid=pid))
        if g.get("ongoing"):
            print("Your last game is still in progress on aoe4world.")
            return None
        gid = g["game_id"]
    summary = fetch_summary(pid, gid, wait)
    if not summary:
        print(f"No aoe4world summary for game {gid} (only ranked/quick match games have one).")
        return None
    dirs = log_dirs or find_logs(summary.get("started_at", 0), summary.get("duration", 0))
    reads = load_reads(dirs)
    full, bad, ok = build(summary, pid, reads)
    if any(water(p)["docks"] for p in summary["players"]):
        remember_water_map(summary.get("map_name"))
    player_profile.add(metrics(summary, pid, reads))
    full = with_trends(full, gid)
    head = full.partition("\n\n")[0]
    fixes = ai_fixes(full, bad, ok) if ai else None  # the model sees every number
    if fixes:
        full = f"{head}\n\n## Fix next game (AI, from the numbers below)\n{fixes}\n\n{full.partition(chr(10) * 2)[2]}"
    out_dir = dirs[-1] if dirs else LOGS / "reviews"
    out_dir.mkdir(parents=True, exist_ok=True)
    (out_dir / f"aoe4world_summary_{gid}.json").write_text(json.dumps(summary), encoding="utf-8")
    full_path = out_dir / f"review_{gid}_full.md"
    full_path.write_text(full + "\n", encoding="utf-8")

    # What you read: only what to fix, and the numbers behind it.
    S = [head]
    if fixes:
        S.append(f"## Fix next game\n{fixes}")
    again = player_profile.repeated_in(gid)
    if again:
        S.append("**Keeps happening:** " + "; ".join(again))
    S.append("## What went wrong\n" + ("\n".join(f"- {b}" for b in bad) if bad else "- Nothing stood out."))
    if ok:
        S.append("Fine this game: " + ", ".join(ok) + ".")
    S.append(f"_All the numbers: {full_path.name}_")
    report = "\n\n".join(S)
    path = out_dir / f"review_{gid}.md"
    path.write_text(report + "\n", encoding="utf-8")

    # The same review as a web page, with screenshots of each problem's moment embedded.
    # Then keep only those frames and delete the rest of the game's screenshots.
    idx = frames.index(dirs)
    problems, keep = [], set()
    for b in bad:
        at = getattr(b, "at", None)
        shots = frames.pick(idx, *at) if at and idx else []
        keep |= {f for _, f in shots}
        problems.append((str(b), shots))
    page = out_dir / f"review_{gid}.html"
    page.write_text(frames.page(head.splitlines()[0].lstrip("# "), head, fixes, again, problems, ok, full),
                    encoding="utf-8")
    if idx:
        n = frames.prune(dirs, keep)
        print(f"Kept {len(keep)} screenshots for the review, deleted {n}.")
    print("\n" + report + f"\n\n(saved to {path}, with screenshots: {page})")
    return page


def main():
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(errors="replace")
    ap = argparse.ArgumentParser(description="AoE4 post-game breakdown")
    ap.add_argument("--game", type=int, help="aoe4world game id (default: your last game)")
    ap.add_argument("--log", action="append", type=Path, help="coach log folder(s) to use")
    ap.add_argument("--no-ai", action="store_true", help="skip the model's 3 things to fix")
    ap.add_argument("--wait", type=float, default=0, help="seconds to wait for aoe4world's summary")
    ap.add_argument("--no-open", action="store_true", help="don't open the review in the browser")
    ap.add_argument("--ago", type=int, default=0, help="review the game N games before your last (1 = the one before)")
    ap.add_argument("--rebuild-profile", action="store_true",
                    help="recompute logs/profile.json from all saved game summaries")
    args = ap.parse_args()
    pid = os.environ.get("COACH_PROFILE_ID", "").strip()
    if not pid:
        raise SystemExit("Set COACH_PROFILE_ID in .env (the number in your aoe4world profile URL).")
    if args.rebuild_profile:
        rebuild_profile(pid)
        return
    gid = args.game
    if gid is None and args.ago:
        games = _get(GAMES.format(pid=pid, n=args.ago + 1)).get("games", [])
        if len(games) <= args.ago:
            raise SystemExit(f"aoe4world only lists {len(games)} recent games.")
        g = games[args.ago]
        print(f"Game {args.ago} ago: {g['game_id']} on {g.get('map', '?')}, {g.get('started_at', '')[:16]}")
        gid = g["game_id"]
    page = run(pid, gid, args.log, args.wait, ai=not args.no_ai)
    frames.sweep()  # after the review: a game you review late still gets its screenshots
    if page and not args.no_open:
        os.startfile(page)


if __name__ == "__main__":
    main()
