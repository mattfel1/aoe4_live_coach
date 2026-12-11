"""Offline tests for knowledge.py: python test_knowledge.py"""
import knowledge as k


def test_civ_names():
    cases = {
        "Abbasid Dynasty": "ab", "abbasid_dynasty": "ab", "Scots": "sco", "Jin Dynasty": "jin",
        "Order of the Dragon": "od", "Holy Roman Empire": "hr", "Rus": "ru", "Zhu Xi's Legacy": "zx",
        "Jeanne d'Arc": "je", "the French": "fr",
    }
    for name, code in cases.items():
        assert k.civ_code(name) == code, (name, k.civ_code(name))
    assert k.civ_code("Worrier Scout") is None  # player name, not a civ
    assert k.civ_code(None) is None


def test_jin_has_no_feudal_gunpowder():
    feudal = k.civ_units("Jin Dynasty", max_age=2)
    assert "Iron Pagoda" in feudal and "Nest of Bees" not in feudal and "Bombard" not in feudal


def test_counter_table():
    t = k.counter_table("Abbasid Dynasty", "Scots", 3)
    maa = next(l for l in t.splitlines() if l.startswith("- Early Man-at-Arms"))
    assert "Crossbowman" in maa and "Springald" in maa and "Archer" not in maa  # heavy armor
    pike = next(l for l in t.splitlines() if l.startswith("- Pikeman"))
    assert "Springald" in pike  # springalds have bonus vs melee infantry (patch 13+)


def test_unknown_civ_is_flagged():
    assert "Make NO claims" in k.matchup_facts("Abbasid Dynasty", None)


def test_opening_split():
    saved = dict(k._OPENINGS)
    k._OPENINGS.clear()
    k._OPENINGS["ru"] = {"fc": {"title": "1TC FC", "author": "X", "season": "Season 13",
                                "feudal_click": {"time": 245, "vils": 20, "food": 12, "wood": 3, "gold": 0,
                                                 "stone": 0, "builder": 5},
                                "feudal_end": {"time": 500, "vils": 30, "food": 14, "wood": 8, "gold": 8,
                                               "stone": 0, "builder": 0}}}
    try:
        s = k.opening_split("Rus", "fc")
        assert s.startswith("Clicking Feudal: 20 vils at 4:05 = 12 food / 3 wood / 5 building."), s
        assert "End of Feudal: 30 vils at 8:20 = 14 food / 8 wood / 8 gold." in s and '"1TC FC" by X' in s
        assert k.opening_split("Rus", "2tc") is None and k.opening_split("Unknown", "fc") is None
    finally:
        k._OPENINGS.clear()
        k._OPENINGS.update(saved)


def test_naval():
    kt = k.civ_navy("Knights Templar")
    assert "Harbor: 2250 HP" in kt and "fire armor" in kt and "Flaming Ballista" in kt, kt
    ru = k.civ_navy("Rus")
    assert "Lodya Attack Ship" in ru and "+45 vs archer ship" in ru, ru
    facts = k.matchup_facts("Rus", "Knights Templar", 2)
    assert "NAVAL" in facts and "water boom" in facts.lower()


if __name__ == "__main__":
    for name, fn in list(globals().items()):
        if name.startswith("test_"):
            fn()
            print("ok", name)


def test_every_civ_has_a_name():
    """A data code with no name means its games get no counters, unit names or fight values."""
    missing = [c for c in k._CIVS if c not in k.CIV_NAMES]
    assert not missing, missing
    assert k.civ_code("vikings") == "vik"


def test_ribauldequin():
    en, ru = {u["id"]: u for u in k.units("English")}, {u["id"]: u for u in k.units("Rus")}
    assert k.beats(en["ribauldequin"], ru["man-at-arms"])  # shreds infantry
    assert not k.beats(en["ribauldequin"], ru["knight"])
    assert k.beats(ru["crossbowman"], en["ribauldequin"])  # ranged beats it
    assert not k.beats(ru["man-at-arms"], en["ribauldequin"])
    assert "ribauldequin" in [u["id"] for u in k.answers("English", ru["man-at-arms"], 4)]
    assert "ribauldequin" not in [u["id"] for u in k.answers("English", ru["man-at-arms"], 3)]


if __name__ == "__main__":
    test_ribauldequin()
    print("ok test_ribauldequin")
