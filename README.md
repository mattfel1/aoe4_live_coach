# AoE4 Live Coach

Watches your screen while you play Age of Empires IV, flashes an overlay when you need to act, and gives short strategy tips.

```
screenshot every N s ──> SambaNova vision model ──> HUD as JSON ──> local rules ──> flashing overlay (+ optional voice)
                                       └──> every ~90 s (from 3:00): strategy tip from screenshot + recent history
```

**Alerts** (instant, local, `rules.py`; house and spend alerts stay quiet for the first 1:30):
- **BUILD HOUSE**: within 3 of pop cap
- **IDLE VILLAGER**
- **SPEND X**: floating resources beyond what the next age-up needs
- **AGE UP**: behind your plan's age-up benchmark

**Openings** (`plans.py`): `feudal` (feudal aggression), `fc` (fast castle), `2tc`, or `auto`. With `auto`, the model reads both civs off the loading screen and picks one. The benchmark timings are rough defaults, so tune them to your own builds.

**Team games**: detected from aoe4world (ranked/quick match), or forced with `--team`. The coach runs macro alerts only (house, idle, spend): no opening pick, no AGE UP benchmark, no strategy tips.

**Knowledge** (`knowledge/`): the opening pick and tips get a counter cheat sheet plus a strategy triangle (`counters.md`, hand-written, edit freely) and both civs' real units by age (`civs.json`, generated from aoe4world's game data by `python -I tools/build_knowledge.py`; rerun after a patch). The model is told to make no civ claims beyond these facts.

**Post-game review** (`review.py`): when a game ends the coach waits for aoe4world's game summary (a minute or two) and prints a breakdown: age-ups vs the opponent, villager production gaps, banked resources with what to do about them, idle villagers, and both armies checked against the counter data, plus the model's "3 things to fix" (given only those numbers). Saved as `review_<game>.md` in the game's `logs/` folder. Run it yourself with `python review.py` (last game) or `python review.py --game <id>`. Needs `COACH_PROFILE_ID`; only ranked/quick match games have aoe4world summaries.

## Setup (Windows)

```
pip install -r requirements.txt
copy .env.example .env      # then put your SambaNova key in .env
```

Set AoE4 to **borderless / windowed fullscreen**. Exclusive fullscreen hides overlays.

## Run

```
python coach.py --image some_aoe4_screenshot.png   # test the HUD read first (writes hud_debug.jpg = what the model sees)
python coach.py --plan fc
python coach.py --plan auto --voice
python coach.py --plan 2tc --debug --no-overlay    # console only, print every read
```

Options: `--interval 4` (seconds between screenshots), `--tip-every 90` (0 turns tips off), `--monitor 1`, `--save-frames`, `--civ English --vs French`.

Each game's HUD reads are logged to `logs/<timestamp>/states.jsonl` for post-game review.

## Known limits

- The model gets one composite image: the full frame plus a 3x zoom of the bottom-left resource panel. If you use a non-default UI scale and the zoom misses the panel, tune `HUD_TOP` / `HUD_WIDTH` in `capture.py`.
- Every alert depends on the model reading the HUD correctly, so run `--image` on a few screenshots first. If the model misreads things, try `COACH_VISION_MODEL=MiniMax-M3.1-Flash`.
- No villager-production alert: the HUD only counts gathering and idle villagers (garrisoned, building and walking ones vanish), so it can't tell whether your TC is producing.
- Put `COACH_PLAYER=<your in-game name>` in `.env` so the model knows which civ is yours.
- AGE UP keeps nagging (on a 45s cooldown) while your landmark is under construction.
- `python test_rules.py` runs offline tests of the alert logic.
