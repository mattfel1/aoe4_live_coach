"""Instant local alert rules. Pure Python, no network."""
from __future__ import annotations

from dataclasses import dataclass

VIL_TIME = 20  # seconds per villager from one TC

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
NEED = {"vils": 1, "house": 1, "idle": 2, "age": 1}  # float_* default 2
COOLDOWN = {"age": 45}  # others use Rules.cooldown
PRIORITY = ["vils", "house", "idle", "age", "float_wood", "float_food", "float_gold", "float_stone"]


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
        self.reset()

    def reset(self):
        self.last_fired: dict[str, float] = {}
        self.streak: dict[str, int] = {}
        self.vils: int | None = None
        self.vils_up_at: float | None = None

    def check(self, s: dict, t: float) -> dict[str, str]:
        """Conditions that are true right now (before streak/cooldown filtering)."""
        found: dict[str, str] = {}
        age = _int(s.get("age")) or 1

        # Villager production: count hasn't gone up for longer than one vil takes.
        vils = _int(s.get("villagers"))
        if vils is not None:
            if self.vils is None or vils > self.vils:
                self.vils_up_at = t
            self.vils = vils
            gap = self.plan.get("vil_gap", VIL_TIME + 10)
            if vils < self.plan.get("vil_target", 100) and t - self.vils_up_at > gap:
                found["vils"] = "QUEUE VILLAGERS"

        # About to be housed.
        pop, cap = _int(s.get("pop")), _int(s.get("pop_cap"))
        if pop is not None and cap is not None and cap < 200 and cap - pop <= 3:
            found["house"] = "BUILD HOUSE"

        # Idle villagers.
        idle = _int(s.get("idle_villagers")) or 0
        if idle > 0:
            found["idle"] = f"IDLE VILLAGER x{idle}"

        # Floating resources (beyond what the next age-up needs).
        for res in ("food", "wood", "gold", "stone"):
            v = _int(s.get(res))
            limit = FLOAT_BASE.get(age, 800) + NEXT_AGE_COST.get(age, {}).get(res, 0)
            if v is not None and v > limit:
                found[f"float_{res}"] = f"SPEND {res.upper()}"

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
        out = []
        for key, text in found.items():
            self.streak[key] = self.streak.get(key, 0) + 1
            cd = COOLDOWN.get(key, self.cooldown)
            if self.streak[key] >= NEED.get(key, 2) and t - self.last_fired.get(key, -1e9) >= cd:
                self.last_fired[key] = t
                out.append(Alert(key, text))
        out.sort(key=lambda a: PRIORITY.index(a.key) if a.key in PRIORITY else 99)
        return out
