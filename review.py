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

import knowledge
import samba  # also loads .env
from rules import FLOAT_BASE, NEXT_AGE_COST, fmt, spend_advice

LOGS = Path(__file__).resolve().parent / "logs"
API = "https://aoe4world.com/api/v0/players/{pid}/games/last"
SUMMARY = "https://aoe4world.com/players/{pid}/games/{gid}/summary"
EXCLUDE = re.compile(r"villager|scout|trader|fishing|caravan|ship|boat|dhow|junk|galley|hulk|canoe")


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


def nice(u: dict) -> str:
    return re.sub(r"^(Early|Hardened|Veteran|Elite) ", "", u["name"])


def nearest(reads: list[dict], t: float, within: float = 10) -> dict | None:
    if not reads:
        return None
    r = min(reads, key=lambda r: abs(r["t"] - t))
    return r if abs(r["t"] - t) <= within else None


# ---------------------------------------------------------------- report
def build(summary: dict, pid: str, reads: list[dict]) -> str:
    me = next(p for p in summary["players"] if str(p["profile_id"]) == str(pid))
    foes = [p for p in summary["players"] if p.get("team") != me.get("team")]
    L = []
    civ = lambda p: p["civilization"].replace("_", " ").title()
    civs = " + ".join(civ(f) for f in foes)
    L.append(f"# {civ(me)} vs {civs}: {me.get('result', '?').upper()}")
    L.append(f"{summary.get('map_name', '?')}, {fmt(summary.get('duration', 0))}, game {summary['game_id']}")

    # Ages
    my_ages = ages(me)
    L.append("\n## Age-ups")
    for n, label in ((2, "Feudal"), (3, "Castle"), (4, "Imperial")):
        mine = fmt(my_ages[n]) if n in my_ages else "-"
        theirs = ", ".join(fmt(ages(f)[n]) if n in ages(f) else "-" for f in foes)
        L.append(f"- {label}: you {mine}, them {theirs}")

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
        if rd and isinstance(rd.get("vils_food"), int):
            line += (f" (vils F{rd.get('vils_food')} W{rd.get('vils_wood')} G{rd.get('vils_gold')}"
                     f" S{rd.get('vils_stone')}). Fix: {spend_advice(r, rd, age_at(pt, my_ages))}")
        L.append(line)
    if not any_float:
        L.append("- Nothing banked for more than a minute.")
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
    my_units = knowledge.units(me["civilization"])
    L.append("\nTheir main units, and your units with bonus damage against them:")
    for n, e in sorted(theirs.values(), key=lambda x: -x[0]):
        if not their_total or n / their_total < 0.10 or not e["class"]:
            continue
        answers = [u for u in my_units if knowledge.beats(u, e)]
        made_ans = ", ".join(f"{nice(u)} ({mine.get(u['id'], [0])[0]} made)" for u in answers) or "none"
        L.append(f"- {n} {nice(e)} [{e['class']}]: {made_ans}")
    L.append("\nYour main units, and how many of their counters they made:")
    their_units = [u for f in foes for u in knowledge.units(f["civilization"])]
    for n, u in sorted(mine.values(), key=lambda x: -x[0]):
        if not my_total or n / my_total < 0.10 or not u["class"]:
            continue
        hits = [(theirs[c["id"]][0], nice(c)) for c in their_units if knowledge.beats(c, u) and c["id"] in theirs]
        made_c = ", ".join(f"{k} {name}" for k, name in sorted(hits, reverse=True)) or "none"
        L.append(f"- {n} {nice(u)} [{u['class']}]: they made {made_c}")

    # How well the coach read the HUD
    if reads and ts:
        ok = tot = 0
        for rd in reads:
            i = min(range(len(ts)), key=lambda k: abs(ts[k] - rd["t"]))
            if abs(ts[i] - rd["t"]) > 2:
                continue
            for r in ("food", "wood", "gold"):
                if isinstance(rd.get(r), int):
                    tot += 1
                    ok += abs(rd[r] - res[r][i]) <= max(30, 0.1 * res[r][i])
        if tot:
            L.append(f"\n_Coach HUD reads: {ok}/{tot} stockpile reads within 10% of aoe4world._")
    return "\n".join(L)


def ai_fixes(report: str) -> str | None:
    prompt = f"""You are an Age of Empires IV coach. Below is a post-game report computed from
game data. Using ONLY facts in this report (no outside claims about civs or balance), give the
3 most impactful things for the player to fix next game, most important first. Each one line,
max 25 words, concrete (times, unit names, numbers). No praise, no intro.
Weigh every section: age-up timing vs the opponent, army composition vs the counter lists
(making a unit the opponent massed counters for, or too few of the units that counter their
main army, is usually the most costly mistake), banked resources, idle villagers, production gaps.

{report}"""
    try:
        return samba._ask(samba.TIP_MODEL, prompt, 300, timeout=60).strip()
    except Exception as e:
        print("AI summary failed:", e)
        return None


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
    report = build(summary, pid, load_reads(dirs))
    if ai:
        fixes = ai_fixes(report)
        if fixes:  # after the 2-line header
            head, _, rest = report.partition("\n\n")
            report = f"{head}\n\n## Fix next game (AI, from the numbers below)\n{fixes}\n\n{rest}"
    out_dir = dirs[-1] if dirs else LOGS / "reviews"
    out_dir.mkdir(parents=True, exist_ok=True)
    (out_dir / f"aoe4world_summary_{gid}.json").write_text(json.dumps(summary), encoding="utf-8")
    path = out_dir / f"review_{gid}.md"
    path.write_text(report + "\n", encoding="utf-8")
    print("\n" + report + f"\n\n(saved to {path})")
    return path


def main():
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(errors="replace")
    ap = argparse.ArgumentParser(description="AoE4 post-game breakdown")
    ap.add_argument("--game", type=int, help="aoe4world game id (default: your last game)")
    ap.add_argument("--log", action="append", type=Path, help="coach log folder(s) to use")
    ap.add_argument("--no-ai", action="store_true", help="skip the model's 3 things to fix")
    ap.add_argument("--wait", type=float, default=0, help="seconds to wait for aoe4world's summary")
    args = ap.parse_args()
    pid = os.environ.get("COACH_PROFILE_ID", "").strip()
    if not pid:
        raise SystemExit("Set COACH_PROFILE_ID in .env (the number in your aoe4world profile URL).")
    run(pid, args.game, args.log, args.wait, ai=not args.no_ai)


if __name__ == "__main__":
    main()
