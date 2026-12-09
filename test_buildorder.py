"""Offline tests for the build order walker: python test_buildorder.py"""
import buildorder
import knowledge


def test_note_text():
    n = "5 @unit_worker/villager-abbasid.webp@ to @resource/berrybush.webp@ (build a @building_economy/house.webp@ )"
    assert buildorder.note_text(n) == "5 villager to berries (build a house)", buildorder.note_text(n)
    assert buildorder.note_text("@resource/resource_gold.webp@ <b>now</b>") == "gold now"
    assert buildorder.note_text("@unit_military/spearman-1.webp@") == "spearman"


def test_build_id():
    assert buildorder.build_id("https://aoe4guides.com/builds/gDccAtaDw2l9hOfTD7Xd") == "gDccAtaDw2l9hOfTD7Xd"
    assert buildorder.build_id("gDccAtaDw2l9hOfTD7Xd") == "gDccAtaDw2l9hOfTD7Xd"


def test_walk():
    steps = [{"age": 1, "time": 0, "vils": 6, "text": "a"},
             {"age": 1, "time": 30, "vils": 6, "text": "b"},      # same count: by clock
             {"age": 1, "time": 140, "vils": 12, "text": "c"},
             {"age": 1, "time": None, "vils": 12, "text": "d"},   # same count, no time: with c
             {"age": 2, "time": 245, "vils": 17, "text": "e"},
             {"age": 2, "time": None, "vils": None, "text": "f"}]  # nothing: with e
    w = buildorder.Walker({"steps": steps})
    m = w.update(0, 6)
    assert m.startswith("BUILD: a") and "Next (0:30): b" in m, m
    assert w.update(10, 6) is None
    assert w.update(21, 6).startswith("BUILD: b")
    assert w.update(100, 11) is None  # behind on villagers: hold
    m = w.update(150, 12)
    assert m.startswith("BUILD: c / d") and "Next (17 vils): e" in m, m
    assert w.update(160, None) is None  # failed villager read: hold
    m = w.update(250, 17)
    assert m.startswith("BUILD: e / f") and "end of build order" in m and w.done, m


def test_restart_jumps_to_latest():
    steps = [{"age": 1, "time": None, "vils": v, "text": str(v)} for v in (6, 8, 10, 12)]
    w = buildorder.Walker({"steps": steps})
    assert w.update(200, 13) == "BUILD: 10 / 12\n(end of build order)"


def test_community_builds_walk_to_the_end():
    """Every stored build finishes for a player who keeps making villagers on time."""
    n = 0
    for civ, plans in knowledge._OPENINGS.items():
        for plan, o in plans.items():
            steps = o.get("steps") or []
            if not steps:
                continue
            n += 1
            w = buildorder.Walker(o)
            for t in range(0, 1800, 4):
                w.update(t, 6 + t // 20)  # a villager every 20s
            assert w.done, f"{civ} {plan} stuck at step {w.i + 1}/{len(steps)}: {steps[w.i + 1]}"
    assert n >= 50, n


def test_opening_build():
    b = knowledge.opening_build("Rus", "fc")
    assert b and b["steps"] and b["title"], b


if __name__ == "__main__":
    for name, fn in list(globals().items()):
        if name.startswith("test_"):
            fn()
            print("ok", name)
    print("all build order tests passed")
