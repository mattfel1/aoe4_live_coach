"""Offline tests for the long-term profile (python test_profile.py)."""
import player_profile as pp


def game(i, **kw):
    g = {"game_id": i, "started": i, "civ": "rus", "vs": ["mongols"], "result": "win",
         "castle": 500, "their_castle": 520, "vil_gap_s": 0, "vils_lost": 0, "float_min": 0,
         "idle_s": 0, "army_types": 3, "counter": None, "fight_lost": 100, "fight_killed": 200}
    g.update(kw)
    return g


def prof(*games):
    return {"games": {str(g["game_id"]): g for g in games}}


def test_needs_two_hits_and_half():
    late = dict(castle=700, their_castle=500, castle_trade="bad")
    assert not pp.weaknesses(prof(game(1, **late)))                       # one game: not a pattern
    assert [w["key"] for w in pp.weaknesses(prof(game(1, **late), game(2, **late)))] == ["late_castle"]
    ws = pp.weaknesses(prof(game(1, **late), game(2, **late), game(3), game(4), game(5)))
    assert not ws                                                          # 2 of 5: under half


def test_only_recent_games_count():
    late = dict(castle=700, their_castle=500, castle_trade="bad")
    p = prof(game(1, **late), game(2, **late), *(game(i) for i in range(3, 8)))
    assert not pp.weaknesses(p)                                            # old habit, fixed since


def test_counter_and_notes():
    def c(made, lost, killed, fights=3):
        return dict(counter={"unit": "Keshik", "count": 89, "answers": ["Spearman"], "made": made,
                             "fights": fights, "fight_lost": lost, "fight_killed": killed})
    miss = c(0, 3000, 1000)
    won_anyway = c(0, 1000, 3000)   # no counters, but won the fights: not a weakness
    built = c(60, 3000, 1000)       # built them, still lost: not this weakness
    no_fights = c(0, 0, 0, fights=0)
    p = prof(game(1, **miss), game(2, **won_anyway), game(3, **miss), game(4, **built), game(5, **no_fights))
    ws = pp.weaknesses(p)
    assert ws[0]["key"] == "counter" and (ws[0]["hits"], ws[0]["games"]) == (2, 4), ws
    notes = pp.coach_notes(p)
    assert "counter to the opponent's main unit" in notes and "2 of last 4" in notes


def test_alert_covered_weaknesses_stay_out_of_prompts():
    idle = dict(idle_s=300, float_min=5)
    p = prof(game(1, **idle), game(2, **idle))
    assert {w["key"] for w in pp.weaknesses(p)} == {"idle", "floating"}
    assert pp.coach_notes(p) == ""


def test_trend_marks():
    p = prof(game(1, army_types=6), game(2), game(3, army_types=5))
    line = next(l for l in pp.trend_lines(p) if "spread" in l)
    assert "2 of last 3 `x.x`" in line


if __name__ == "__main__":
    for name, fn in list(globals().items()):
        if name.startswith("test_"):
            fn()
            print("ok", name)
