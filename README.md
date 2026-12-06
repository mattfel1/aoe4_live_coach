# AoE4 Live Coach

Watches your screen while you play Age of Empires IV, flashes an overlay when you need to act, and gives short strategy tips.

```
screenshot every N s ──> SambaNova vision model ──> HUD as JSON ──> local rules ──> flashing overlay (+ optional voice)
                                       └──> every ~30 s: strategy tip from screenshot + recent history
```

**Alerts** (instant, local, `rules.py`):
- **QUEUE VILLAGERS**: villager count hasn't gone up in 30s
- **BUILD HOUSE**: within 3 of pop cap
- **IDLE VILLAGER**
- **SPEND X**: floating resources beyond what the next age-up needs
- **AGE UP**: behind your plan's age-up benchmark

**Openings** (`plans.py`): `feudal` (feudal aggression), `fc` (fast castle), `2tc`, or `auto`. With `auto`, the model reads both civs off the loading screen and picks one. The benchmark timings are rough defaults, so tune them to your own builds.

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

Options: `--interval 4` (seconds between screenshots), `--tip-every 30` (0 turns tips off), `--monitor 1`, `--save-frames`, `--civ English --vs French`.

Each game's HUD reads are logged to `logs/<timestamp>/states.jsonl` for post-game review.

## Known limits

- The model gets one composite image: the full frame plus a 3x zoom of the bottom-left resource panel. If you use a non-default UI scale and the zoom misses the panel, tune `HUD_TOP` / `HUD_WIDTH` in `capture.py`.
- Every alert depends on the model reading the HUD correctly, so run `--image` on a few screenshots first. If the model misreads things, try `COACH_VISION_MODEL=MiniMax-M3.1-Flash`.
- With 2 TCs, the villager alert only fires when both TCs are idle.
- AGE UP keeps nagging (on a 45s cooldown) while your landmark is under construction.
- `python test_rules.py` runs offline tests of the alert logic.
