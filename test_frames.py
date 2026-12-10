"""Screenshots for the review: picking moments, pruning, the age sweep, the HTML page."""
import os
import tempfile
import time
from pathlib import Path

from PIL import Image

import frames


def _game(d: Path, secs) -> None:
    img = Image.new("RGB", (3600, 1000), (40, 90, 40))
    for t in secs:
        frames.save(img, t, d)


def test_save_downscales():
    with tempfile.TemporaryDirectory() as tmp:
        d = Path(tmp)
        _game(d, [65])
        with Image.open(d / "00065.jpg") as im:
            assert im.size[1] == frames.FRAME_H, im.size


def test_pick():
    idx = {t: Path(f"{t:05d}.jpg") for t in range(0, 600, 4)}
    point = [t for t, _ in frames.pick(idx, 300)]
    assert point == [292, 300, 308], point
    span = [t for t, _ in frames.pick(idx, 300, 360)]
    assert span == [288, 300, 328, 360], span
    assert frames.pick({}, 300) == []
    assert frames.pick({10: Path("x")}, 300) == []  # nothing near: no picture rather than a wrong one


def test_prune_and_sweep():
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        d = root / "20261210-090000"
        d.mkdir()
        _game(d, range(0, 100, 4))
        (d / "tip_00050.jpg").write_bytes(b"x")
        keep = {d / "00040.jpg", d / "00044.jpg"}
        n = frames.prune([d], keep)
        assert n == 23 and sorted(p.name for p in d.glob("*.jpg")) == ["00040.jpg", "00044.jpg", "tip_00050.jpg"]
        old = time.time() - 5 * 86400
        for f in d.glob("*.jpg"):
            os.utime(f, (old, old))
        (d / "00048.jpg").write_bytes(b"new")
        assert frames.sweep(3, root) == 3  # never reviewed: all old frames go
        assert [p.name for p in d.glob("*.jpg")] == ["00048.jpg"]
        # A reviewed game keeps its (already pruned) frames, however old; tip frames still go
        r = root / "20261201-090000"
        r.mkdir()
        _game(r, [40, 44])
        (r / "tip_00050.jpg").write_bytes(b"x")
        (r / "review_1.html").write_text("x")
        for f in r.glob("*.jpg"):
            os.utime(f, (old, old))
        assert frames.sweep(3, root) == 1
        assert sorted(p.name for p in r.glob("*.jpg")) == ["00040.jpg", "00044.jpg"]


def test_page():
    with tempfile.TemporaryDirectory() as tmp:
        d = Path(tmp)
        _game(d, [100])
        h = frames.page("Rus vs French: WIN", "# Rus vs French: WIN\nDry Arabia", "1. Make spears.",
                        ["late castle"], [("Worst fight 1:40-2:00: you lost **800** res", [(100, d / "00100.jpg")]),
                                          ("They made 20 Knight", [])], ["spending"], "## Armies\n- You: 3")
        assert "data:image/jpeg;base64," in h and "<figcaption>1:40</figcaption>" in h
        assert "<b>800</b>" in h and "<h1>Rus vs French: WIN</h1>" in h and "<li>You: 3</li>" in h


if __name__ == "__main__":
    for name, fn in list(globals().items()):
        if name.startswith("test_"):
            fn()
            print("ok", name)

