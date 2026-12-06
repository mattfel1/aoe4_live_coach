"""Offline tests for the alert rules: python test_rules.py"""
from plans import PLANS
from rules import Rules, parse_clock


def st(**kw):
    base = dict(food=100, wood=100, gold=0, stone=0, villagers=6, pop=6, pop_cap=10,
                idle_villagers=0, age=1)
    base.update(kw)
    return base


def keys(alerts):
    return [a.key for a in alerts]


def test_vils():
    r = Rules(PLANS["fc"])
    assert keys(r.update(st(villagers=6), 0)) == []
    assert keys(r.update(st(villagers=7), 20)) == []
    assert keys(r.update(st(villagers=7), 44)) == []
    assert "vils" in keys(r.update(st(villagers=7), 52))
    assert "vils" not in keys(r.update(st(villagers=7), 60))  # cooldown
    assert "vils" not in keys(r.update(st(villagers=8), 64))  # produced again


def test_house_and_idle_streak():
    r = Rules(PLANS["fc"])
    assert keys(r.update(st(pop=8, pop_cap=10, idle_villagers=1), 0)) == ["house"]
    assert "idle" in keys(r.update(st(pop=6, idle_villagers=1), 4))  # needs 2 reads
    assert keys(r.update(st(pop=195, pop_cap=200), 8)) == []  # max pop


def test_float_ignores_age_up_savings():
    r = Rules(PLANS["fc"])
    for t in (0, 4):
        a = r.update(st(food=650, gold=450), t)
    assert keys(a) == []  # 650F/450G is under 300 + feudal cost
    for t in (8, 12):
        a = r.update(st(wood=900), t)
    assert keys(a) == ["float_wood"]


def test_age_benchmark():
    r = Rules(PLANS["fc"])
    assert "age" not in keys(r.update(st(), 280))
    assert "age" in keys(r.update(st(), 290))
    r = Rules(PLANS["fc"])
    assert "age" not in keys(r.update(st(aging_up=True), 290))
    r = Rules(PLANS["fc"])
    assert "age" not in keys(r.update(st(age=2), 400))
    assert "age" in keys(r.update(st(age=2), 530))


def test_clock():
    assert parse_clock("4:05") == 245
    assert parse_clock("1:02:03") == 3723
    assert parse_clock("abc") is None and parse_clock(None) is None


if __name__ == "__main__":
    for name, fn in list(globals().items()):
        if name.startswith("test_"):
            fn()
            print("ok", name)
