"""Opening plans. Timings are game seconds and are rough starting points:
tune them to the exact build you play (aoe4guides.com has timed build orders)."""

PLANS = {
    "feudal": {
        "name": "Feudal aggression",
        "desc": "Fast Feudal (~4:30), immediately add military production, pressure and "
                "raid the opponent's gold and wood. Keep villager production constant.",
        "age_targets": {2: 270},
        "vil_target": 100,
    },
    "fc": {
        "name": "Fast Castle",
        "desc": "Go Feudal quickly with minimal military, boom food and gold, click Castle "
                "as early as possible (~8:30). Defend pressure with towers, walls, spears.",
        "age_targets": {2: 270, 3: 510},
        "vil_target": 100,
    },
    "2tc": {
        "name": "2 TC boom",
        "desc": "Build a second Town Center early (~4:00-5:00), produce villagers from both "
                "nonstop, Feudal around 5:00, get eco upgrades, scout for early aggression.",
        "age_targets": {2: 300},
        "vil_target": 120,
    },
}
