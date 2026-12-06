"""Screen capture -> JPEG bytes.

The model gets one composite image:
  +----------------------------------+
  | full frame (downscaled)          |
  +----------------+-----------------+
  | resource panel | top center      |
  | (zoomed)       | (age + clock)   |
  +----------------+-----------------+
"""
import io
import math

from PIL import Image

# Crop boxes as fractions of screen HEIGHT (the HUD scales with height, so this works
# for 16:9 and ultrawide). Tune if you use a non-default UI scale; check hud_debug.jpg.
HUD_TOP = 0.68      # resource panel: from 68% down to the bottom...
HUD_WIDTH = 0.20    # ...and 0.20 * height pixels in from the left
TOP_HALF_W = 0.20   # top center: +-0.20 * height around the middle...
TOP_H = 0.17        # ...from the top edge down to 0.17 * height


def _clean(img: Image.Image) -> Image.Image:
    """Fresh RGB image with no metadata (ICC, EXIF, gamma) attached."""
    img = img.convert("RGB")
    out = Image.new("RGB", img.size)
    out.paste(img)
    return out


def to_jpeg(img: Image.Image, max_w: int = 1920, quality: int = 85) -> bytes:
    img = _clean(img)
    if img.width > max_w:
        img = img.resize((max_w, round(img.height * max_w / img.width)), Image.LANCZOS)
    buf = io.BytesIO()
    img.save(buf, "JPEG", quality=quality, progressive=False, optimize=False)
    return buf.getvalue()


def _zoom(c: Image.Image, min_h: int) -> Image.Image:
    z = math.ceil(min_h / c.height) if c.height < min_h else 1
    return c.resize((c.width * z, c.height * z), Image.LANCZOS) if z > 1 else c


def hud_crop(img: Image.Image) -> Image.Image:
    h = img.height
    return _zoom(img.crop((0, int(h * HUD_TOP), int(h * HUD_WIDTH), h)), 900)


def top_crop(img: Image.Image) -> Image.Image:
    h, mid = img.height, img.width // 2
    box = (int(mid - h * TOP_HALF_W), 0, int(mid + h * TOP_HALF_W), int(h * TOP_H))
    return _zoom(img.crop(box), 350)


def composite(img: Image.Image, max_w: int = 1920) -> Image.Image:
    img = _clean(img)

    def fit(c, w):
        return c.resize((w, round(c.height * w / c.width)), Image.LANCZOS) if c.width > w else c

    full = fit(img, max_w)
    hud, top = hud_crop(img), top_crop(img)
    row_w = hud.width + top.width
    if row_w > max_w:  # scale the bottom row down together
        s = max_w / row_w
        hud = hud.resize((round(hud.width * s), round(hud.height * s)), Image.LANCZOS)
        top = top.resize((round(top.width * s), round(top.height * s)), Image.LANCZOS)
    row_h = max(hud.height, top.height)
    out = Image.new("RGB", (max(full.width, hud.width + top.width), full.height + row_h))
    out.paste(full, (0, 0))
    out.paste(hud, (0, full.height))
    out.paste(top, (hud.width, full.height))
    return out


def encode(img: Image.Image) -> tuple[bytes, bytes]:
    """-> (composite jpeg for HUD reading, full frame jpeg for tips)"""
    return to_jpeg(composite(img), max_w=10_000, quality=85), to_jpeg(img)


def grab(monitor: int = 1) -> Image.Image:
    import mss
    with mss.mss() as sct:
        raw = sct.grab(sct.monitors[monitor])
    return Image.frombytes("RGB", raw.size, raw.bgra, "raw", "BGRX")


def load(path: str) -> Image.Image:
    img = Image.open(path)
    print(f"source: {img.format} {img.mode} {img.size} info={sorted(img.info)}")
    return img
