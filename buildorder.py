"""Walk a community build order (aoe4guides.com) step by step during the game.

Steps advance on your villager count from the HUD read, the way build orders are written
("at 12 vils: ..."). Several steps at the same villager count advance by game time.
"""
import json
import re
import urllib.request
from pathlib import Path

API = "https://aoe4-guides-api-7h2vti5ckq-ey.a.run.app/builds/{id}?overlay=true"
CACHE_DIR = Path("logs") / "builds"  # a chosen build is fetched once, then read from here

_WORDS = {"gaiatreeprototypetree": "trees", "berrybush": "berries", "age_2": "Feudal",
          "age_3": "Castle", "age_4": "Imperial", "sacred_sites": "sacred sites"}


def _icon(path: str) -> str:
    name = path.split("/")[-1].rsplit(".", 1)[0]
    if name in _WORDS:
        return _WORDS[name]
    name = re.sub(r"^resource_", "", name)
    if name.startswith("villager"):
        return "villager"
    name = re.sub(r"-\d+$", "", name)  # spearman-1 -> spearman
    return name.replace("-", " ").replace("_", " ")


def note_text(note: str) -> str:
    """'5 @unit_worker/villager-abbasid.webp@ to @resource/berrybush.webp@' -> '5 villager to berries'."""
    s = re.sub(r"<[^>]+>", " ", note)
    s = re.sub(r"@([^@\s]+)@", lambda m: f" {_icon(m.group(1))} ", s)
    s = re.sub(r"\s+([,.)])", r"\1", re.sub(r"\(\s+", "(", s))
    return re.sub(r"\s+", " ", s).strip()


def _secs(t) -> int | None:
    m = re.fullmatch(r"\s*(\d*):(\d\d)\s*", str(t or ""))
    return int(m.group(1) or 0) * 60 + int(m.group(2)) if m else None


def steps_of(build_order: list[dict]) -> list[dict]:
    """aoe4guides overlay steps -> [{age, time, vils, text}], dropping steps with no notes."""
    out = []
    for s in build_order or []:
        text = " / ".join(t for t in (note_text(n) for n in s.get("notes") or []) if t)
        if not text:
            continue
        vils = s.get("villager_count")
        out.append({"age": s.get("age"), "time": _secs(s.get("time")),
                    "vils": vils if isinstance(vils, int) and vils > 0 else None, "text": text})
    return out


def build_id(spec: str) -> str:
    """An aoe4guides build URL (aoe4guides.com/builds/<id>) or a bare id -> the id."""
    m = re.search(r"builds/([A-Za-z0-9_-]+)", spec)
    return m.group(1) if m else spec.strip()


def fetch(spec: str) -> dict:
    """{title, author, civ, steps} for a build chosen with --build; cached in logs/builds/."""
    bid = build_id(spec)
    path = CACHE_DIR / f"{bid}.json"
    if path.exists():
        b = json.loads(path.read_text(encoding="utf-8"))
    else:
        req = urllib.request.Request(API.format(id=bid), headers={"User-Agent": "aoe4-coach"})
        b = json.load(urllib.request.urlopen(req, timeout=20))
        CACHE_DIR.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(b), encoding="utf-8")
    return {"title": (b.get("name") or "").strip(), "author": b.get("author", ""),
            "civ": b.get("civilization", ""), "steps": steps_of(b.get("build_order"))}


class Walker:
    """Tracks which build step you're on. update() returns what to show when it changes."""

    def __init__(self, build: dict):
        self.title = build.get("title", "")
        self.steps = build["steps"]
        self.i = -1  # last reached step

    def _reached(self, j: int, t: float, vils) -> bool:
        s = self.steps[j]
        has_vils = isinstance(vils, int) and s["vils"] is not None and vils >= s["vils"]
        same_count = s["vils"] is None or (j > 0 and s["vils"] == self.steps[j - 1]["vils"])
        if not same_count:
            return has_vils
        # Same villager count as the step before (or none given): go by the clock, and with
        # no time either, it belongs with the step before.
        if s["vils"] is not None and not has_vils:
            return False
        return s["time"] is None or t >= s["time"] - 10

    def update(self, t: float, vils) -> str | None:
        new = []
        while self.i + 1 < len(self.steps) and self._reached(self.i + 1, t, vils):
            self.i += 1
            new.append(self.steps[self.i]["text"])
        if not new:
            return None
        msg = "BUILD: " + " / ".join(new[-2:])  # a big jump shows only the latest two
        if len(msg) > 200:  # long step: keep the overlay to ~3 lines, skip the preview
            return msg
        if self.i + 1 < len(self.steps):
            nxt = self.steps[self.i + 1]
            at = f"{nxt['vils']} vils" if nxt["vils"] and nxt["vils"] != self.steps[self.i]["vils"] else (
                f"{nxt['time'] // 60}:{nxt['time'] % 60:02d}" if nxt["time"] is not None else "next")
            msg += f"\nNext ({at}): {nxt['text']}"
        else:
            msg += "\n(end of build order)"
        return msg

    @property
    def done(self) -> bool:
        return self.i + 1 >= len(self.steps)
