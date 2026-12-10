"""Villager-in-queue matching on the test screenshots. Run: python test_vilqueue.py"""
import shutil
import tempfile
from pathlib import Path

from PIL import Image

import vilqueue

# (screenshot, villager icon box to paint out, a background patch to paint over it with)
SHOTS = {"test1": ((0, 790, 42, 832), (260, 790)), "test2": ((0, 786, 40, 832), (250, 786))}


def shot(name, with_vil=True):
    im = Image.open(f"{name}.png").convert("RGB")
    if not with_vil:
        box, src = SHOTS[name]
        w, h = box[2] - box[0], box[3] - box[1]
        im.paste(im.crop((src[0], src[1], src[0] + w, src[1] + h)), box[:2])
    return im


def other_only(name):
    """A matcher that only has the OTHER screenshot's icon (no self-match)."""
    q = vilqueue.VilQueue()
    q.templates = {k: v for k, v in q.templates.items() if k in SHOTS and k != name}
    return q


def test_cross_match():
    for name in SHOTS:
        q = other_only(name)
        assert q.score(shot(name)) < vilqueue.THRESHOLD, name
        assert q.score(shot(name, with_vil=False)) > vilqueue.THRESHOLD, name  # busy or empty queue


def test_check_needs_a_sighting_first():
    q = other_only("test2")
    assert q.check(shot("test2", with_vil=False), 300, None) is None  # never seen: can't tell
    assert q.check(shot("test2"), 304, None) is True
    assert q.check(shot("test2", with_vil=False), 308, None) is False
    q.reset()
    assert q.check(shot("test2", with_vil=False), 300, None) is None  # new game


def test_learns_civ_icon():
    tmp = Path(tempfile.mkdtemp())
    old = vilqueue.LEARNED
    vilqueue.LEARNED = tmp
    try:
        q = vilqueue.VilQueue()
        q.templates = {}
        assert q.check(shot("test1"), 10, "Abbasid Dynasty") is True  # learned from the first slot
        assert (tmp / "abbasid_dynasty.png").exists()
        assert q.check(shot("test1", with_vil=False), 60, "Abbasid Dynasty") is False
        assert not q.learn(shot("test1", with_vil=False), "Rus")  # empty slot: nothing to learn
    finally:
        vilqueue.LEARNED = old
        shutil.rmtree(tmp, ignore_errors=True)


if __name__ == "__main__":
    for name, fn in list(globals().items()):
        if name.startswith("test_"):
            fn()
            print("ok", name)
