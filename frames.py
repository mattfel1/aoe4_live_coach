"""Screenshots for the post-game review.

During a game the coach saves one downscaled screenshot per read (logs/<game>/<seconds>.jpg).
After the review, only the frames around key moments are kept (and embedded in the HTML
review, so it stays complete even once they're gone); the rest are deleted. Anything left
over (games with no review, tip frames) is deleted after KEEP_DAYS.
"""
import base64
import html
import os
import re
import time
from pathlib import Path

from PIL import Image

LOGS = Path(__file__).resolve().parent / "logs"
FRAME_H = 720          # saved screenshot height (px); ~150-250 KB each
QUALITY = 70
KEEP_DAYS = float(os.environ.get("COACH_FRAME_DAYS", "3"))
FRAME = re.compile(r"^(\d{5})\.jpg$")
GAME_DIR = re.compile(r"^\d{8}-\d{6}$")
NEAR = 6               # a frame within this many seconds of the wanted moment counts


def save(img: Image.Image, t: float, d: Path) -> None:
    w, h = img.size
    if h > FRAME_H:
        img = img.resize((round(w * FRAME_H / h), FRAME_H), Image.BILINEAR)
    img.convert("RGB").save(d / f"{int(t):05d}.jpg", quality=QUALITY)


def index(dirs: list[Path]) -> dict[int, Path]:
    """Game second -> frame file, across every log folder of the game."""
    out = {}
    for d in dirs:
        for f in d.glob("*.jpg"):
            m = FRAME.match(f.name)
            if m:
                out[int(m.group(1))] = f
    return out


def wanted(t0: float, t1: float | None = None) -> list[float]:
    """Times to show for a moment: a point gets a few seconds either side, a span gets
    a lead-in, its start, middle and end."""
    if t1 is None or t1 - t0 < 15:
        return [t0 - 8, t0, (t1 or t0) + 8]
    return [t0 - 10, t0, (t0 + t1) / 2, t1]


def pick(idx: dict[int, Path], t0: float, t1: float | None = None) -> list[tuple[int, Path]]:
    got = []
    keys = sorted(idx)
    for w in wanted(t0, t1):
        if not keys:
            break
        k = min(keys, key=lambda k: abs(k - w))
        if abs(k - w) <= NEAR and (k, idx[k]) not in got:
            got.append((k, idx[k]))
    return got


def prune(dirs: list[Path], keep: set[Path]) -> int:
    """Delete this game's frames except the kept ones. Returns how many were deleted."""
    n = 0
    for d in dirs:
        for f in d.glob("*.jpg"):
            if FRAME.match(f.name) and f not in keep:
                f.unlink(missing_ok=True)
                n += 1
    return n


def sweep(days: float = KEEP_DAYS, root: Path = LOGS) -> int:
    """Delete leftover screenshots older than `days`: every frame of a game that never got a
    review, and tip frames. A reviewed game's frames were already pruned to the few it shows,
    and they stay so the review can be regenerated."""
    if not root.exists():
        return 0
    cutoff, n = time.time() - days * 86400, 0
    for d in root.iterdir():
        if not (d.is_dir() and GAME_DIR.match(d.name)):
            continue
        reviewed = any(d.glob("review_*.html"))
        for f in d.glob("*.jpg"):
            if reviewed and FRAME.match(f.name):
                continue
            if f.stat().st_mtime < cutoff:
                f.unlink(missing_ok=True)
                n += 1
    return n


# ---- HTML review

def _inline(s: str) -> str:
    s = html.escape(s)
    s = re.sub(r"\*\*(.+?)\*\*", r"<b>\1</b>", s)
    s = re.sub(r"(?<!\w)_(.+?)_(?!\w)", r"<i>\1</i>", s)
    s = re.sub(r"`(.+?)`", r"<code>\1</code>", s)
    return s


def md(text: str) -> str:
    """Just enough markdown for the reports: headings, bullets, numbered lines, bold/italics."""
    out, in_list = [], False
    for line in text.splitlines():
        bullet = re.match(r"^\s*[-*] (.*)", line)
        if in_list and not bullet:
            out.append("</ul>")
            in_list = False
        if line.startswith("## "):
            out.append(f"<h2>{_inline(line[3:])}</h2>")
        elif line.startswith("# "):
            out.append(f"<h1>{_inline(line[2:])}</h1>")
        elif bullet:
            if not in_list:
                out.append("<ul>")
                in_list = True
            out.append(f"<li>{_inline(bullet.group(1))}</li>")
        elif line.strip():
            out.append(f"<p>{_inline(line)}</p>")
    if in_list:
        out.append("</ul>")
    return "\n".join(out)


def _fmt(t: int) -> str:
    return f"{int(t) // 60}:{int(t) % 60:02d}"


def _img(path: Path, t: int) -> str:
    b64 = base64.b64encode(path.read_bytes()).decode()
    return (f'<figure><img src="data:image/jpeg;base64,{b64}" alt="{_fmt(t)}">'
            f"<figcaption>{_fmt(t)}</figcaption></figure>")


CSS = """
body{background:#262a31;color:#c9ced6;font:15px/1.65 'Segoe UI',system-ui,sans-serif;max-width:1150px;margin:0 auto;padding:28px 24px 60px}
h1{color:#e4e7ec;font-size:24px;font-weight:600;margin:0 0 2px} h1+p,h1+p+p{margin:0;color:#9aa1ac}
h2{color:#dfe3e8;font-size:17px;font-weight:600;margin:30px 0 12px}
p{margin:6px 0}
.card{background:#2e333b;border-radius:10px;padding:14px 18px;margin:12px 0}
.fix{border-left:3px solid #7fa98a} .fix p{margin:4px 0}
.again{border-left:3px solid #c9a96b}
.problem p.what{margin:0 0 6px;color:#dfe3e8} .problem p.what:last-child{margin:0}
.shots{display:grid;grid-template-columns:repeat(auto-fill,minmax(300px,1fr));gap:10px}
figure{margin:0} figcaption{text-align:center;color:#8b929d;font-size:12px;margin-top:3px}
img{width:100%;height:auto;border-radius:6px;cursor:zoom-in;display:block;opacity:.95}
img:hover{opacity:1}
#big{display:none;position:fixed;inset:0;background:rgba(20,22,26,.94);align-items:center;justify-content:center;cursor:zoom-out}
#big img{width:auto;max-width:96vw;max-height:94vh;opacity:1}
details{margin-top:34px} summary{cursor:pointer;color:#9aa1ac}
details.ev{margin:0} details.ev summary{font-size:13px;color:#8fa6c4;user-select:none}
details.ev summary:hover{color:#b3c6de} details.ev[open] summary{margin-bottom:10px}
details h1{font-size:18px} details h2{font-size:15px}
code{background:#353b44;padding:1px 5px;border-radius:4px} .muted{color:#8b929d}
"""
JS = """
document.querySelectorAll('.shots img').forEach(i=>i.onclick=()=>{const b=document.getElementById('big');
b.firstElementChild.src=i.src;b.style.display='flex'});
document.getElementById('big').onclick=e=>e.currentTarget.style.display='none';
document.onkeydown=e=>{if(e.key==='Escape')document.getElementById('big').style.display='none'};
"""


def page(title: str, head: str, fixes: str | None, again: list[str],
         problems: list[tuple[str, list[tuple[int, Path]]]], ok: list[str], full: str) -> str:
    P = [f"<!DOCTYPE html><html><head><meta charset='utf-8'><title>{html.escape(title)}</title>"
         f"<style>{CSS}</style></head><body>", md(head)]
    if fixes:
        P.append("<h2>Fix next game</h2><div class='card fix'>"
                 + "".join(f"<p>{_inline(l)}</p>" for l in fixes.splitlines() if l.strip()) + "</div>")
    if again:
        P.append(f"<div class='card again'><b>Keeps happening:</b> {_inline('; '.join(again))}</div>")
    P.append("<h2>What went wrong</h2>")
    if not problems:
        P.append("<p>Nothing stood out.</p>")
    for text, shots in problems:
        P.append(f"<div class='card problem'><p class='what'>{_inline(text)}</p>")
        if shots:
            P.append(f"<details class='ev'><summary>Click for evidence ({len(shots)} screenshot"
                     f"{'s' if len(shots) > 1 else ''})</summary><div class='shots'>"
                     + "".join(_img(f, t) for t, f in shots) + "</div></details>")
        P.append("</div>")
    if ok:
        P.append(f"<p class='muted'>Fine this game: {_inline(', '.join(ok))}.</p>")
    P.append(f"<details><summary>All the numbers</summary>{md(full)}</details>")
    P.append(f"<div id='big'><img></div><script>{JS}</script></body></html>")
    return "\n".join(P)
