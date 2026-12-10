"""Instant local alert rules. Pure Python, no network."""
from __future__ import annotations

from dataclasses import dataclass

# Villager production is judged from the global production queue (a villager icon there means
# a TC is training one), NOT from the villager count: the HUD only counts villagers that are
# gathering or idle, so a count-based alert was always false (checked 2026-12-06).
NO_VIL_NEED = 3  # reads (~12s) with no villager icon in the queue before alerting

# Approximate standard age-up costs (a few civs differ). Saving up for the next
# age shouldn't count as floating.
NEXT_AGE_COST = {
    1: {"food": 400, "gold": 200},
    2: {"food": 1200, "gold": 600},
    3: {"food": 2000, "gold": 1500},
    4: {},
}
FLOAT_BASE = {1: 300, 2: 500, 3: 800, 4: 1200}

# How many consecutive reads a condition must hold before it fires
# (filters out one-off misreads from the vision model).
NEED = {"house": 1, "idle": 2, "age": 1, "stone_sitting": 1, "vils": NO_VIL_NEED}  # float_* default 2
COOLDOWN = {"age": 45, "house": 40, "stone_sitting": 60}  # others use Rules.cooldown
QUIET_START = 90  # no house/float nags in the scripted opening (game starts at 7/10 pop)
PRIORITY = ["house", "vils", "idle", "age", "float_wood", "float_food", "float_gold", "float_stone",
            "stone_sitting"]
# A small stone bank that doesn't move for a minute was probably forgotten (or the stone
# villagers got pulled). Emplacement costs from data.aoe4world.com (2026-12-09): arrowslits
# 50 stone (Feudal), springald emplacement 125 (Castle), cannon emplacement 375 (Imperial).
STONE_SITTING_MIN, STONE_SITTING_SECS, STONE_SITTING_JITTER = 125, 60, 15
IDLE_ONE_NEED = 4  # reads a single idle villager must persist (~16s) before alerting
BACKOFF_MAX = 2  # cooldown doubles per repeat of a still-true alert, up to 4x


KEEP_STONE, TC_STONE, TC_WOOD = 900, 300, 400
MAX_TCS = 2  # never suggest more than 2 new TCs at once


def stone_advice(age: int, civ_code: str | None = None, stone: int | None = None,
                 wood: int | None = None) -> str:
    """Stone doesn't buy military production for most civs: it goes into keeps, towers,
    outposts and extra TCs. Given the bank, says how many keeps/TCs it pays for.
    Costs and civ exceptions checked against data.aoe4world.com (2026-12-09): keep 900 stone,
    TC 400 wood + 300 stone, KT Fortress (Feudal) 650 stone + 350 gold, Japanese Castle
    (Imperial) 900 stone; Mongols' improved (Ovoo) techs, Golden Horde's Khan/Torguud and stone
    techs, Japanese Daimyo Manor/Palace/Shogunate Castle TC upgrades."""
    if civ_code == "mo":
        return "SPEND STONE: OVOO TECHS / DOUBLE PRODUCTION"
    if civ_code == "gol":
        return "SPEND STONE: TORGUUD, KHAN, STONE TECHS"
    if civ_code == "ja" and age <= 3:
        return "SPEND STONE: DAIMYO TC UPGRADE"
    if stone is None:
        return "SPEND STONE: KEEP OR EXTRA TC" if age >= 3 else "SPEND STONE: EXTRA TC OR TOWERS"
    parts = []
    big, big_cost = None, KEEP_STONE
    if civ_code == "kt" and age >= 2:
        big, big_cost = "FORTRESS", 650
    elif civ_code == "ja" and age >= 4:
        big = "CASTLE"
    elif age >= 3:
        big = "KEEP"
    if big:
        n = stone // big_cost
        if n:
            parts.append(f"{n} {big}{'S' if n > 1 else ''}")
            stone -= n * big_cost
    tcs = min(stone // TC_STONE, MAX_TCS, (wood // TC_WOOD) if wood is not None else MAX_TCS)
    if tcs:
        parts.append(f"{tcs} TC{'S' if tcs > 1 else ''}")
        stone -= tcs * TC_STONE
    if not parts or stone >= 250:
        parts.append("TOWERS")
    return "SPEND STONE: " + " + ".join(parts)


def spend_advice(res: str, s: dict, age: int, civ_code: str | None = None) -> str:
    """What to do about a floating resource, from the villager split on the HUD.

    The HUD shows villagers per resource but not buildings, so this is about where villagers
    are and whether pop is maxed; production is the fallback answer (except for stone)."""
    vils = {r: _int(s.get(f"vils_{r}")) or 0 for r in ("food", "wood", "gold", "stone")}
    stock = {r: _int(s.get(r)) for r in ("food", "wood", "gold", "stone")}
    total = sum(vils.values())
    R = res.upper()
    # Wood piling up while food income is thin and the food bank is empty: farm transition.
    if (res == "wood" and age >= 2 and total and vils["food"] < 0.35 * total
            and (stock["food"] or 0) < 400):
        return "SPEND WOOD: BUILD FARMS, MOVE VILS TO FOOD"
    # Many gatherers on the floating resource while another eco resource has few. (Judged by
    # villagers, not stockpile: 0 food with 50 on food just means the food is being spent.)
    if vils[res] >= 8 and total:
        starved = [r for r in ("food", "wood", "gold") if r != res and vils[r] < 0.15 * total]
        if starved:
            to = min(starved, key=lambda r: vils[r])
            return f"{R} BANKED: MOVE ~{max(3, vils[res] // 3)} {R} VILS TO {to.upper()}"
    if res == "stone":
        return stone_advice(age, civ_code, stock["stone"], stock["wood"])
    pop, cap = _int(s.get("pop")), _int(s.get("pop_cap"))
    if pop is not None and cap is not None and cap >= 200 and pop >= cap - 5:
        return f"MAXED POP: SPEND {R} ON UPGRADES"
    return f"SPEND {R}: ADD PRODUCTION"


@dataclass
class Alert:
    key: str
    text: str


def parse_clock(s) -> float | None:
    """'12:34' or '1:02:03' -> seconds."""
    if not isinstance(s, str):
        return None
    try:
        parts = [int(p) for p in s.strip().split(":")]
    except ValueError:
        return None
    if not 2 <= len(parts) <= 3:
        return None
    secs = 0
    for p in parts:
        secs = secs * 60 + p
    return float(secs)


def fmt(t: float) -> str:
    t = int(t)
    return f"{t // 60}:{t % 60:02d}"


def _int(v):
    return v if isinstance(v, int) and not isinstance(v, bool) else None


class Rules:
    def __init__(self, plan: dict, cooldown: float = 20.0):
        self.plan = plan
        self.cooldown = cooldown
        self.civ_code: str | None = None  # set by the coach once the civ is known
        self.reset()

    def reset(self):
        self.last_fired: dict[str, float] = {}
        self.streak: dict[str, int] = {}
        self.repeats: dict[str, int] = {}  # times fired while the condition stayed true
        self.idle_now = 0
        self.stone_held: tuple[float, int] | None = None  # (since, level) while stone sits still

    def _stone_sitting(self, stone: int | None, wood: int | None, t: float, age: int,
                       floating: bool) -> str | None:
        if stone is None or floating or age < 2 or self.civ_code in ("mo", "gol"):
            self.stone_held = None
            return None
        if stone < STONE_SITTING_MIN:
            self.stone_held = None
            return None
        if self.stone_held is None or abs(stone - self.stone_held[1]) > STONE_SITTING_JITTER:
            self.stone_held = (t, stone)  # moved (spent, or still saving up): start over
            return None
        if t - self.stone_held[0] < STONE_SITTING_SECS:
            return None
        if stone >= TC_STONE:  # enough for a keep/TC: same advice as a big bank
            what = stone_advice(age, self.civ_code, stone, wood).removeprefix("SPEND STONE: ")
            if what != "TOWERS":
                return f"{stone} STONE UNSPENT: BUILD {what}"
        if age >= 4 and stone >= 375:
            what = "CANNON EMPLACEMENT"
        elif age >= 3:
            what = "SPRINGALD EMPLACEMENT"
        else:
            what = "ARROWSLITS ON A TOWER/OUTPOST"
        return f"{stone} STONE UNSPENT: ADD {what}"

    def check(self, s: dict, t: float) -> dict[str, str]:
        """Conditions that are true right now (before streak/cooldown filtering)."""
        found: dict[str, str] = {}
        age = _int(s.get("age")) or 1

        # About to be housed.
        pop, cap = _int(s.get("pop")), _int(s.get("pop_cap"))
        if (t >= QUIET_START and pop is not None and cap is not None
                and cap < 200 and cap - pop <= 3):
            found["house"] = "BUILD HOUSE"

        # No villager in the production queue (only when the model actually answered, pop isn't
        # maxed or housed, and the plan's villager target isn't reached yet).
        vils = _int(s.get("villagers"))
        if (s.get("vil_queued") is False and t >= 20
                and not (pop is not None and cap is not None and pop >= cap)
                and not (vils is not None and vils >= self.plan.get("vil_target", 999))):
            found["vils"] = "QUEUE VILLAGERS"

        # Idle villagers.
        idle = _int(s.get("idle_villagers")) or 0
        self.idle_now = idle
        if idle > 0:
            found["idle"] = f"IDLE VILLAGER x{idle}"

        # Floating resources (beyond what the next age-up needs), with a concrete fix.
        for res in ("food", "wood", "gold", "stone"):
            v = _int(s.get(res))
            limit = FLOAT_BASE.get(age, 800) + NEXT_AGE_COST.get(age, {}).get(res, 0)
            if t >= QUIET_START and v is not None and v > limit:
                found[f"float_{res}"] = spend_advice(res, s, age, self.civ_code)
        if t >= QUIET_START:
            msg = self._stone_sitting(_int(s.get("stone")), _int(s.get("wood")), t, age,
                                      "float_stone" in found)
            if msg:
                found["stone_sitting"] = msg

        # Behind the plan's age-up benchmark (unless a landmark is already going up).
        for target_age, by in sorted(self.plan.get("age_targets", {}).items()):
            if by is not None and age < target_age and t > by + 15 and not s.get("aging_up"):
                found["age"] = f"AGE UP (target {fmt(by)})"
                break

        return found

    def update(self, s: dict, t: float) -> list[Alert]:
        found = self.check(s, t)
        for key in list(self.streak):
            if key not in found:
                self.streak[key] = 0
                self.repeats[key] = 0
        out = []
        for key, text in found.items():
            self.streak[key] = self.streak.get(key, 0) + 1
            need = NEED.get(key, 2)
            if key == "idle" and self.idle_now == 1:
                need = IDLE_ONE_NEED  # one idle villager is often just between tasks
            # Same alert still true: back off (20s, 40s, 80s...) instead of nagging every 20s.
            cd = COOLDOWN.get(key, self.cooldown) * 2 ** min(self.repeats.get(key, 0), BACKOFF_MAX)
            if self.streak[key] >= need and t - self.last_fired.get(key, -1e9) >= cd:
                self.last_fired[key] = t
                self.repeats[key] = self.repeats.get(key, 0) + 1
                out.append(Alert(key, text))
        out.sort(key=lambda a: PRIORITY.index(a.key) if a.key in PRIORITY else 99)
        return out
