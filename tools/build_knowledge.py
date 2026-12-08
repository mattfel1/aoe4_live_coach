"""Regenerate knowledge/civs.json from aoe4world's public game data (run after a patch).

  python -I tools/build_knowledge.py

For each civ: land military units by the age they first become available, with their
class (e.g. "Heavy Melee Cavalry") and bonus damage. This is what keeps the model from
inventing things like gunpowder units in the wrong age.
"""
import json
import urllib.request
from pathlib import Path

URL = "https://data.aoe4world.com/units/all.json"
OUT = Path(__file__).resolve().parent.parent / "knowledge" / "civs.json"
SKIP_BASE = {"scout"}  # every civ has one; not useful for planning


def bonuses(u) -> list[str]:
    out = []
    for w in u.get("weapons", []):
        for m in w.get("modifiers", []):
            if m.get("type") == "passive" and m.get("effect") == "change" and m.get("value", 0) > 0:
                tgt = "/".join(" ".join(c) for c in m["target"]["class"])
                if "naval" in tgt or "building" in tgt or "wall" in tgt or "worker" in tgt:
                    continue
                s = f"+{m['value']} vs {tgt}"
                if s not in out:
                    out.append(s)
    return out


def main():
    req = urllib.request.Request(URL, headers={"User-Agent": "aoe4-coach-knowledge-builder"})
    data = json.load(urllib.request.urlopen(req, timeout=60))
    units = data["data"]

    civs: dict[str, dict] = {}
    for u in units:
        if u.get("type") != "unit" or "military" not in u.get("classes", []):
            continue
        if any("naval" in c for c in u["classes"]) or u["baseId"] in SKIP_BASE:
            continue
        for civ in u.get("civs", []):
            base = civs.setdefault(civ, {})
            cur = base.get(u["baseId"])
            pbgids = sorted(set((cur or {}).get("pbgids", [])) | {u["pbgid"]})
            if cur is None or u["age"] < cur["age"]:
                base[u["baseId"]] = cur = {
                    "id": u["baseId"],
                    "name": u["name"],
                    "age": u["age"],
                    "class": ", ".join(u.get("displayClasses", [])),
                    "unique": bool(u.get("unique")),
                    "bonus": bonuses(u),
                    "cost": (u.get("costs") or {}).get("total", 0),
                }
            # Every age/civ variant's game id, so aoe4world game summaries (which list units by
            # pbgid) map to the right unit: their icon names mislead (Ottoman "knight_3" = Lancer).
            cur["pbgids"] = pbgids

    out = {civ: sorted(us.values(), key=lambda x: (x["age"], x["name"])) for civ, us in sorted(civs.items())}
    OUT.parent.mkdir(exist_ok=True)
    OUT.write_text(json.dumps({"source": URL, "version": data.get("__version__"), "civs": out},
                              indent=1, ensure_ascii=False), encoding="utf-8")
    print(f"wrote {OUT} ({len(out)} civs)")


if __name__ == "__main__":
    main()
