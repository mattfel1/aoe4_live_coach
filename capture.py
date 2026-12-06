"""Screen capture -> JPEG bytes."""
import io

from PIL import Image


def to_jpeg(img: Image.Image, max_w: int = 1920, quality: int = 80) -> bytes:
    if img.width > max_w:
        img = img.resize((max_w, round(img.height * max_w / img.width)), Image.LANCZOS)
    buf = io.BytesIO()
    img.convert("RGB").save(buf, "JPEG", quality=quality)
    return buf.getvalue()


def grab(monitor: int = 1, max_w: int = 1920) -> bytes:
    import mss
    with mss.mss() as sct:
        raw = sct.grab(sct.monitors[monitor])
    return to_jpeg(Image.frombytes("RGB", raw.size, raw.bgra, "raw", "BGRX"), max_w)


def load(path: str, max_w: int = 1920) -> bytes:
    return to_jpeg(Image.open(path), max_w)
