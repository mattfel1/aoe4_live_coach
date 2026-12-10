"""Is a villager in the global production queue? Local template matching, no API call.

The vision model can't tell the small queue icons apart (tested 2026-12-09: it "saw" villagers
in a busy queue with none), so this matches the villager portrait pixel by pixel instead.

Templates live at a reference screen height (REF_H) and are rescaled to the screen:
- knowledge/vil_icons/*.png: built in, cut from test1.png/test2.png.
- logs/vil_icons/<civ>.png: learned per civ. In the first ~40s of a game the TC is
  training villagers, so the first slot of the unit queue row is the villager icon: it's cut
  out and saved. Villager portraits differ between civs, so this keeps it working for any civ
  and any resolution.

check() only answers False (no villager queued) after a villager icon has matched at least
once this game, so an unknown portrait can't cause false alerts.
"""
from __future__ import annotations

import re
from pathlib import Path

from PIL import Image, ImageChops, ImageOps, ImageStat

ROOT = Path(__file__).resolve().parent
BUILTIN = ROOT / "knowledge" / "vil_icons"
LEARNED = ROOT / "logs" / "vil_icons"
REF_H = 1162        # templates are stored at this screen height
WORK = 1.0          # match scale vs REF_H (0.5 was 3x faster but too close to call)
# Where to look (fractions of screen height): the unit row of the queue, just above the
# age/pop panel. The template is the lower-right part of the icon (the count sits top-left).
ROW = (0.0, 0.675, 0.50, 0.73)
FIRST_SLOT = (0.009, 0.694, 0.030, 0.713)
THRESHOLD = 30      # mean grey difference after autocontrast: the other screenshot's
                    # villager icon scored 7-10, other icons / empty queue 50+ (2026-12-09)
LEARN_WINDOW = (5, 40)


def _norm(c: Image.Image) -> Image.Image:
    return ImageOps.autocontrast(c.convert("L"))


def _civ_file(civ: str) -> str:
    return re.sub(r"[^a-z0-9]+", "_", civ.lower()).strip("_") + ".png"


class VilQueue:
    def __init__(self):
        self.templates: dict[str, Image.Image] = {}
        for d in (BUILTIN, LEARNED):
            if d.exists():
                for p in sorted(d.glob("*.png")):
                    self.templates[p.stem] = _norm(Image.open(p))
        self.reset()

    def reset(self):
        self.seen = False  # a villager icon matched this game

    def _scaled(self, img: Image.Image, box) -> Image.Image:
        h = img.height
        c = img.crop(tuple(int(f * h) for f in box))
        s = WORK * REF_H / h
        return c.resize((max(1, round(c.width * s)), max(1, round(c.height * s))), Image.BILINEAR)

    def learn(self, img: Image.Image, civ: str | None) -> bool:
        if not civ or _civ_file(civ)[:-4] in self.templates:
            return False
        h = img.height
        slot = img.crop(tuple(int(f * h) for f in FIRST_SLOT))
        if ImageStat.Stat(slot.convert("L")).stddev[0] < 25:  # empty background, nothing queued
            return False
        slot = slot.resize((round(slot.width * REF_H / h), round(slot.height * REF_H / h)), Image.LANCZOS)
        LEARNED.mkdir(parents=True, exist_ok=True)
        slot.save(LEARNED / _civ_file(civ))
        self.templates[_civ_file(civ)[:-4]] = _norm(slot)
        return True

    def score(self, img: Image.Image) -> float:
        """Best (lowest) match of any villager template in the queue row."""
        row = _norm(self._scaled(img, ROW))
        best = 1e9
        for t in self.templates.values():
            t = t.resize((max(1, round(t.width * WORK)), max(1, round(t.height * WORK))), Image.BILINEAR)
            for y in range(0, row.height - t.height + 1):
                for x in range(0, row.width - t.width + 1):
                    d = ImageStat.Stat(ImageChops.difference(
                        ImageOps.autocontrast(row.crop((x, y, x + t.width, y + t.height))), t)).mean[0]
                    if d < best:
                        best = d
                        if best < THRESHOLD * 0.5:
                            return best
        return best

    def check(self, img: Image.Image, t: float | None, civ: str | None,
              score: float | None = None) -> bool | None:
        """True: villager queued. False: none queued (only once the icon has been seen this
        game). None: can't tell. score: a score(img) computed earlier (e.g. in parallel)."""
        if t is not None and LEARN_WINDOW[0] <= t <= LEARN_WINDOW[1] and self.learn(img, civ):
            score = None  # new template: rescore
        if not self.templates:
            return None
        found = (self.score(img) if score is None else score) < THRESHOLD
        if found:
            self.seen = True
            return True
        return False if self.seen else None
