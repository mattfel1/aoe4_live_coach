"""Regenerate knowledge/openings.json: for each civ and opening (feudal / fc / 2tc), a
recent, well-rated community build order from aoe4guides.com, reduced to the villager split
to aim for when clicking Feudal and at the end of Feudal.

  python -I tools/build_openings.py              (--use-cache: reuse the last download, however old)

aoe4guides asks API users to cache responses: this runs offline, rerun after a patch/season.
"""
import json
import re
import sys
import tempfile
import time
import urllib.error
import urllib.request
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import buildorder  # noqa: E402

API = "https://aoe4-guides-api-7h2vti5ckq-ey.a.run.app/builds?civ={civ}&orderBy={order}&overlay=true"
OUT = Path(__file__).resolve().parent.parent / "knowledge" / "openings.json"
MIN_SEASON = 12  # older builds are used only when nothing recent exists

# knowledge.py civ code -> aoe4guides civ code
CIVS = {"ab": "ABB", "ay": "AYY", "by": "BYZ", "ch": "CHI", "de": "DEL", "en": "ENG", "fr": "FRE",
        "gol": "GOH", "hr": "HRE", "hl": "HOL", "ja": "JAP", "je": "JDA", "jin": "JIN", "kt": "KTE",
        "mac": "MAC", "ma": "MAL", "mo": "MON", "od": "DRA", "ot": "OTT", "ru": "RUS", "sco": "SCO",
        "sen": "SEN", "tug": "TUG", "zx": "ZXL"}


CACHE = Path(tempfile.gettempdir()) / "aoe4guides_cache.json"  # reruns within a day reuse it
_cache = {}


def fetch(civ: str, order: str) -> list[dict]:
    global _cache
    if not _cache and CACHE.exists() and (time.time() - CACHE.stat().st_mtime < 86400 or "--use-cache" in sys.argv):
        _cache = json.loads(CACHE.read_text(encoding="utf-8"))
    url = API.format(civ=civ, order=order)
    if url in _cache:
        return _cache[url]
    req = urllib.request.Request(url, headers={"User-Agent": "aoe4-coach"})
    for wait in (30, 60, 120, None):
        try:
            _cache[url] = json.load(urllib.request.urlopen(req, timeout=30))
            CACHE.write_text(json.dumps(_cache), encoding="utf-8")
            time.sleep(3)
            return _cache[url]
        except urllib.error.HTTPError as e:
            if e.code != 429 or wait is None:
                raise
            print(f"  rate limited, waiting {wait}s")
            time.sleep(wait)


def plan_of(b: dict) -> str | None:
    text = f"{b.get('name', '')} {b.get('strategy', '')}".lower()
    if re.search(r"\bteam|\b[234]v[234]\b|\btg\b", text):  # team-game builds don't fit 1v1 openings
        return None
    if re.search(r"\b(2|two|3)\s*-?tc\b|\bboom\b", text):
        return "2tc"
    if re.search(r"fast castle|\bfc\b|age (3|iii)|superfast castle|\bcastle\b", text):
        return "fc"
    if re.search(r"feudal|rush|aggr|timing|all.?in|tower|pressure|\bfa\b", text):
        return "feudal"
    return None


def season(b: dict) -> int:
    m = re.search(r"\d+", str(b.get("season", "")))
    return int(m.group()) if m else 0


def secs(t: str) -> int | None:
    m = re.fullmatch(r"\s*(\d*):(\d\d)\s*", str(t))
    return int(m.group(1) or 0) * 60 + int(m.group(2)) if m else None


def split(step: dict) -> dict | None:
    """The step's full villager split, or None if its numbers don't add up to its villager
    count (some authors only list the villagers that move)."""
    r = step.get("resources") or {}
    vals = {k: max(int(r.get(k) or 0), 0) for k in ("food", "wood", "gold", "stone", "builder")}
    total, vils = sum(vals.values()), step.get("villager_count") or 0
    if not total or (vils > 0 and abs(total - vils) > 2):
        return None
    return {"time": secs(step.get("time", "")), "vils": vils if vils > 0 else total, **vals}


def summarize(b: dict) -> dict | None:
    steps = b.get("build_order") or []
    dark = [s for s in steps if s.get("age") == 1 and split(s)]
    feudal = [s for s in steps if s.get("age") == 2 and split(s)]
    if not dark or split(dark[-1])["vils"] < 10:  # the Feudal click is never this early
        return None
    out = {"title": b.get("name", "").strip(), "author": b.get("author", ""), "season": b.get("season", ""),
           "url": b.get("source", ""), "feudal_click": split(dark[-1]),
           "steps": buildorder.steps_of(steps)}  # walked step by step during the game
    # Last full Feudal split; one with fewer villagers than at the click is a partial step.
    ends = [split(s) for s in feudal if split(s)["vils"] >= out["feudal_click"]["vils"] + 3]
    if ends:
        out["feudal_end"] = ends[-1]
    return out


def main():
    try:  # keep what an earlier run got if a civ fails this time
        result = json.loads(OUT.read_text(encoding="utf-8"))["civs"]
    except (OSError, ValueError, KeyError):
        result = {}
    for ours, theirs in CIVS.items():
        builds, seen, failed = [], set(), False
        for order in ("score", "scoreAllTime", "views"):
            try:
                for rank, b in enumerate(fetch(theirs, order)):
                    if b.get("name") not in seen:
                        seen.add(b.get("name"))
                        builds.append((rank, b))
            except Exception as e:
                print(ours, order, "failed:", e)
                failed = True
        if failed and result.get(ours):
            print(ours, "kept previous result")
            continue
        result[ours] = {}
        for plan in ("feudal", "fc", "2tc"):
            # Recent seasons first, then rank; personal copies of someone else's build last.
            cands = [(season(b) < MIN_SEASON or "copy" in b.get("name", "").lower(), rank, b)
                     for rank, b in builds if plan_of(b) == plan]
            for _, _, b in sorted(cands, key=lambda c: c[:2]):
                s = summarize(b)
                if s:
                    result[ours][plan] = s
                    break
        print(ours, {p: v["title"][:30] for p, v in result[ours].items()})
    OUT.write_text(json.dumps({"source": "aoe4guides.com community build orders", "civs": result},
                              indent=1, ensure_ascii=False), encoding="utf-8")
    print("wrote", OUT)


if __name__ == "__main__":
    main()
