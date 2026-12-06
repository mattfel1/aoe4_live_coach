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


if __name__ == "__main__":
    for name, fn in list(globals().items()):
        if name.startswith("test_"):
            fn()
            print("ok", name)
