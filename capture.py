"""Screen capture -> JPEG bytes (full frame + zoomed HUD crop)."""
import io

from PIL import Image

# Bottom-left resource panel, as fractions of screen HEIGHT (the HUD scales with
# height and is anchored bottom-left, so this works for 16:9 and ultrawide).
# Tune if you use a non-default UI scale: run with --dump-hud and look at hud.png.
HUD_TOP = 0.68     # crop from 68% of the way down...
HUD_WIDTH = 0.20   # ...and 0.20 * height pixels in from the left (just the resource column)
HUD_ZOOM = 3       # upscale so the small digits are easy to read


def to_jpeg(img: Image.Image, max_w: int = 1920, quality: int = 85) -> bytes:
    if img.width > max_w:
        img = img.resize((max_w, round(img.height * max_w / img.width)), Image.LANCZOS)
    buf = io.BytesIO()
    img.convert("RGB").save(buf, "JPEG", quality=quality)
    return buf.getvalue()


def hud_crop(img: Image.Image) -> Image.Image:
    h = img.height
    c = img.crop((0, int(h * HUD_TOP), int(h * HUD_WIDTH), h))
    if c.height < 400:
        z = HUD_ZOOM
        c = c.resize((c.width * z, c.height * z), Image.LANCZOS)
    return c


def composite(img: Image.Image, max_w: int = 1920) -> Image.Image:
    """One image: downscaled full frame on top, zoomed HUD panel below.
    (Single image because some models reject multiple images per request.)"""
    full = img
    if full.width > max_w:
        full = full.resize((max_w, round(full.height * max_w / full.width)), Image.LANCZOS)
    hud = hud_crop(img)
    if hud.width > max_w:
        hud = hud.resize((max_w, round(hud.height * max_w / hud.width)), Image.LANCZOS)
    out = Image.new("RGB", (max(full.width, hud.width), full.height + hud.height), (0, 0, 0))
    out.paste(full, (0, 0))
    out.paste(hud, (0, full.height))
    return out


def encode(img: Image.Image) -> tuple[bytes, bytes]:
    """-> (composite jpeg for HUD reading, full frame jpeg for tips)"""
    return to_jpeg(composite(img), max_w=10_000, quality=90), to_jpeg(img)


def grab(monitor: int = 1) -> Image.Image:
    import mss
    with mss.mss() as sct:
        raw = sct.grab(sct.monitors[monitor])
    return Image.frombytes("RGB", raw.size, raw.bgra, "raw", "BGRX")


def load(path: str) -> Image.Image:
    return Image.open(path).convert("RGB")
