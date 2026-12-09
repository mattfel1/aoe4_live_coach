"""Long-term player profile: one row of numbers per reviewed game (logs/profile.json), and the
weaknesses that keep coming back in recent games.

The coach feeds the recurring ones into its opening pick and tips, and the review puts a trend
section at the top. Rows come from review.metrics(); rebuild from saved summaries with
`python review.py --rebuild-profile`.
"""
import json
from pathlib import Path

PATH = Path(__file__).resolve().parent / "logs" / "profile.json"
RECENT = 5      # games looked at
MIN_GAMES = 2   # a weakness needs at least this many hits, and in at least half the recent games


def load() -> dict:
    try:
        return json.loads(PATH.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {"games": {}}


def add(m: dict) -> None:
    p = load()
    p["games"][str(m["game_id"])] = m
    PATH.parent.mkdir(parents=True, exist_ok=True)
    PATH.write_text(json.dumps(p, indent=1), encoding="utf-8")


def recent(p: dict | None = None, n: int = RECENT) -> list[dict]:
    gs = sorted((p or load())["games"].values(), key=lambda g: g.get("started") or 0)
    return gs[-n:]


def _fmt(s) -> str:
    return f"{int(s) // 60}:{int(s) % 60:02d}"


# key -> (applies to this game?, did it happen?, short label, coaching instruction)
CHECKS = {
    "counter": (
        # Only games with fights once their main unit was out: no fights, no evidence.
        # applies only if you had a counter available in the ages you reached
        lambda g: bool((g.get("counter") or {}).get("fights") and g["counter"].get("answers")),
        # Too few counters AND it cost you: lost more than you killed in those fights.
        lambda g: (g["counter"]["made"] < 0.5 * g["counter"]["count"]
                   and g["counter"]["fight_lost"] > g["counter"]["fight_killed"]),
        "Didn't build the counter to their main unit, and lost fights to it",
        "This player keeps NOT building the counter to the opponent's main unit. As soon as "
        "enemy units are visible, name the counter from the player's units and tell them to "
        "switch production to it now; repeat it until they have.",
    ),
    "late_castle": (
        # Late is fine while your army stays even with theirs; it's a mistake once you fall
        # behind in army while still in Feudal (review.age_trade).
        lambda g: g.get("their_castle") is not None,
        lambda g: g.get("castle_trade") == "bad",
        "Late to Castle and fell behind in army while still in Feudal",
        "This player goes Castle late and falls behind in army while doing it. Once the "
        "opponent is in Castle Age, push them to click Castle instead of adding more Feudal units.",
    ),
    "spread_army": (
        lambda g: True,
        lambda g: g.get("army_types", 0) >= 5,
        "Army spread over 5+ unit types",
        "This player builds a bit of everything. Push them to one main unit plus one support "
        "unit chosen against what the opponent is making.",
    ),
    "lost_fights": (
        lambda g: g.get("fight_lost", 0) + g.get("fight_killed", 0) > 0,
        lambda g: g["fight_lost"] > 1.3 * g["fight_killed"],
        "Lost more in fights than they killed",
        "This player loses fights on trade. Tell them not to fight into the opponent's counter "
        "units and to fight near their own towers or keeps.",
    ),
    "vil_gaps": (
        lambda g: True,
        lambda g: g.get("vil_gap_s", 0) > 120,
        "Villager production gaps over 2 minutes in total",
        "This player stops villager production during fights. Remind them to keep the TC busy.",
    ),
    "idle": (
        lambda g: g.get("idle_s") is not None,
        lambda g: g["idle_s"] > 120,
        "2+ idle villagers for over 2 minutes",
        None,  # the IDLE VILLAGER alert already covers it
    ),
    "floating": (
        lambda g: True,
        lambda g: g.get("float_min", 0) >= 3,
        "Resources banked for 3+ minutes",
        None,  # the SPEND alerts already cover it
    ),
}


def weaknesses(p: dict | None = None) -> list[dict]:
    """Recurring weaknesses in recent games, worst first: {key, label, hits, games, coach}."""
    out = []
    for key, (applies, hit, label, coach) in CHECKS.items():
        gs = [g for g in recent(p) if applies(g)]
        hits = sum(1 for g in gs if hit(g))
        if hits >= MIN_GAMES and hits * 2 >= len(gs):
            out.append({"key": key, "label": label, "hits": hits, "games": len(gs), "coach": coach})
    return sorted(out, key=lambda w: -w["hits"] / w["games"])


def repeated_in(game_id, p: dict | None = None) -> list[str]:
    """Labels of recurring weaknesses that also happened in this game."""
    p = p or load()
    g = p["games"].get(str(game_id))
    if not g:
        return []
    out = []
    for w in weaknesses(p):
        applies, hit = CHECKS[w["key"]][:2]
        if applies(g) and hit(g):
            out.append(f"{w['label']} ({w['hits']} of last {w['games']})")
    return out


def trend_lines(p: dict | None = None) -> list[str]:
    """Every check over recent games, for the top of the review."""
    lines = []
    for key, (applies, hit, label, _) in CHECKS.items():
        gs = [g for g in recent(p) if applies(g)]
        if not gs:
            continue
        marks = "".join("x" if hit(g) else "." for g in gs)
        lines.append(f"- {label}: {sum(c == 'x' for c in marks)} of last {len(gs)} `{marks}`")
    return lines


def details(g: dict) -> str:
    """One line per game for the trends section."""
    c = g.get("counter")
    civ = lambda c: c.replace("_", " ").title()
    bits = [f"{civ(g['civ'])} vs {', '.join(map(civ, g['vs']))} {str(g.get('result', '?')).upper()}"]
    if g.get("castle") is not None:
        their = _fmt(g["their_castle"]) if g.get("their_castle") is not None else "-"
        bits.append(f"Castle {_fmt(g['castle'])} vs {their}")
    if c:
        bit = f"{c['count']} {c['unit']} vs {c['made']} of your counters"
        if c.get("fights"):
            bit += f" (fights after: lost {c['fight_lost']}, killed {c['fight_killed']})"
        bits.append(bit)
    return "; ".join(bits)


def coach_notes(p: dict | None = None) -> str:
    """Text for the opening-pick and tip prompts ('' when nothing recurs)."""
    ws = [w for w in weaknesses(p) if w["coach"]]
    if not ws:
        return ""
    return "PLAYER'S RECURRING WEAKNESSES (from their recent games; coach these eagerly):\n" + "\n".join(
        f"- {w['label']} ({w['hits']} of last {w['games']} games). {w['coach']}" for w in ws)


def has(key: str, p: dict | None = None) -> bool:
    return any(w["key"] == key for w in weaknesses(p))
