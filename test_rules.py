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


def test_quiet_start():
    r = Rules(PLANS["fc"])
    for t in (0, 4, 30, 60):
        assert keys(r.update(st(pop=7, pop_cap=10, wood=900), t)) == []


def test_house_and_idle_streak():
    r = Rules(PLANS["fc"])
    assert keys(r.update(st(pop=8, pop_cap=10, idle_villagers=2), 100)) == ["house"]
    assert "idle" in keys(r.update(st(pop=6, idle_villagers=2), 104))  # needs 2 reads
    assert keys(r.update(st(pop=195, pop_cap=200), 108)) == []  # max pop


def test_float_ignores_age_up_savings():
    r = Rules(PLANS["fc"])
    for t in (100, 104):
        a = r.update(st(food=650, gold=450), t)
    assert keys(a) == []  # 650F/450G is under 300 + feudal cost
    for t in (108, 112):
        a = r.update(st(wood=900), t)
    assert keys(a) == ["float_wood"]


def advice(**kw):
    from rules import spend_advice
    return spend_advice(kw.pop("res"), st(**kw), kw.get("age", 3))


def test_stone_advice():
    from rules import spend_advice
    s = st(stone=900, vils_food=20, vils_wood=15, vils_gold=10, vils_stone=4)
    for civ, age in ((None, 3), ("ru", 2), ("ja", 2), ("mo", 3), ("gol", 2)):
        assert "PRODUCTION" not in spend_advice("stone", s, age, civ) or civ == "mo"
    assert "KEEP" in spend_advice("stone", s, 3, "ru")
    from rules import stone_advice as sa
    assert sa(3, "ru", 1841, 1000) == "SPEND STONE: 2 KEEPS", sa(3, "ru", 1841, 1000)
    assert sa(3, "ru", 1250, 1000) == "SPEND STONE: 1 KEEP + 1 TC"
    assert sa(2, "ru", 700, 1000) == "SPEND STONE: 2 TCS"
    assert sa(2, "ru", 700, 300) == "SPEND STONE: TOWERS"  # no wood for a TC
    assert sa(2, "kt", 700, 0) == "SPEND STONE: 1 FORTRESS"
    assert sa(2, "ru", 1500, 2000) == "SPEND STONE: 2 TCS + TOWERS"
    assert "DAIMYO" in spend_advice("stone", s, 2, "ja")
    assert "OVOO" in spend_advice("stone", s, 3, "mo")
    assert "TORGUUD" in spend_advice("stone", s, 3, "gol")


def test_queue_villagers():
    from rules import Rules
    r = Rules({"vil_target": 100})
    fire = lambda t, **kw: [a.text for a in r.update(st(**kw), t) if a.key == "vils"]
    assert not fire(100, vil_queued=False) and not fire(104, vil_queued=False)
    assert fire(108, vil_queued=False) == ["QUEUE VILLAGERS"]
    r.reset()
    assert not any(fire(100 + 4 * i, vil_queued=True) for i in range(5))
    r.reset()
    assert not any(fire(100 + 4 * i, vil_queued=None) for i in range(5))  # model didn't say
    r.reset()
    assert not any(fire(100 + 4 * i, vil_queued=False, pop=10, pop_cap=10) for i in range(5))  # housed
    r.reset()
    assert not any(fire(100 + 4 * i, vil_queued=False, villagers=100) for i in range(5))  # at target


def test_stone_sitting():
    from rules import Rules
    r = Rules({})
    hit = lambda s, t: [a.text for a in r.update(st(stone=s, age=2), t) if a.key == "stone_sitting"]
    assert not hit(125, 200) and not hit(125, 240)
    assert hit(125, 264) == ["125 STONE UNSPENT: ADD ARROWSLITS ON A TOWER/OUTPOST"]
    r.reset()
    # still mining towards a keep or TC: the bank keeps moving, no nag
    assert not any(hit(125 + 40 * i, 200 + 4 * i) for i in range(30))
    r.reset()
    assert not hit(100, 200) and not hit(100, 300)  # below 125
    r.reset(); r.civ_code = "mo"
    assert not hit(200, 200) and not hit(200, 300)


def test_spend_advice():
    # Matt's examples: 2k wood, 20 on wood. 50 on food + 0 food = food is being spent, no farms.
    a = advice(res="wood", wood=2000, food=0, vils_food=50, vils_wood=20, vils_gold=15, age=3)
    assert "FARMS" not in a and "PRODUCTION" in a, a
    # ...but only 5 on food = farm transition.
    a = advice(res="wood", wood=2000, food=0, vils_food=5, vils_wood=20, vils_gold=15, age=3)
    assert "FARMS" in a, a
    # Game 2, 23:01: 1785 wood, 28 on wood, nobody on gold.
    a = advice(res="wood", wood=1785, food=455, vils_food=34, vils_wood=28, vils_gold=0, age=3)
    assert a == "WOOD BANKED: MOVE ~9 WOOD VILS TO GOLD", a
    # Game 2, 33:00: 3843 food at 200/200, 46 on food, 7 on wood.
    a = advice(res="food", food=3843, wood=187, vils_food=46, vils_wood=7, vils_gold=34,
               pop=200, pop_cap=200, age=4)
    assert a == "FOOD BANKED: MOVE ~15 FOOD VILS TO WOOD", a
    # Balanced eco at max pop: upgrades.
    a = advice(res="food", food=3000, vils_food=40, vils_wood=25, vils_gold=30, pop=198,
               pop_cap=200, age=4)
    assert "UPGRADES" in a, a


def test_backoff_and_single_idle():
    r = Rules(PLANS["fc"])
    fired = [t for t in range(100, 400, 4) if "float_wood" in keys(r.update(st(wood=5000), t))]
    assert fired == [104, 144, 224, 304, 384], fired  # then 40s, 80s, capped at 80s
    r = Rules(PLANS["fc"])
    one = [t for t in range(100, 120, 4) if r.update(st(idle_villagers=1), t)]
    assert one == [112], one  # needs 4 reads for a single idle villager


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
