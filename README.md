# AoE4 Live Coach

Watches your screen while you play Age of Empires IV, flashes an overlay when you need to act, and gives short strategy tips.

## TL;DR

Once installed ([Getting started](#getting-started-windows)), open a terminal in this folder before you queue:

```
python coach.py            # 1v1 (team games in ranked/QM are detected automatically)
python coach.py --team     # team game vs AI or in a custom lobby: macro alerts only
python coach.py --voice    # also read alerts out loud
python coach.py --build https://aoe4guides.com/builds/<id>   # walk a build order you picked
```

Press **Ctrl+C** when you're done playing. Missed the post-game review? Run `python review.py`.

```
screenshot every N s ──> SambaNova vision model ──> HUD as JSON ──> local rules ──> flashing overlay (+ optional voice)
                                       └──> every ~90 s (from 3:00): strategy tip from screenshot + recent history
```

**Alerts** (instant, local, `rules.py`; house and spend alerts stay quiet for the first 1:30):
- **BUILD HOUSE**: within 3 of pop cap
- **QUEUE VILLAGERS**: no villager icon in the global production queue (left of the screen, above the age panel) for ~12s. Needs the global production queue visible in AoE4's settings. It's matched locally, pixel by pixel: in the first ~40s of each game it saves your civ's villager icon to `logs/vil_icons/`, and it only alerts after it has seen that icon once in the game. If it ever learned the wrong icon, delete that file.
- **IDLE VILLAGER**
- **SPEND X**: floating resources beyond what the next age-up needs
- **AGE UP**: behind your plan's age-up benchmark

**Openings** (`plans.py`): `feudal` (feudal aggression), `fc` (fast castle), `2tc`, or `auto`. With `auto`, the model reads both civs off the loading screen and picks one. The benchmark timings are rough defaults, so tune them to your own builds.

**Build order walk** (`buildorder.py`): in 1v1 the coach walks the community build behind the opening pick step by step, in blue under the tips. Each step shows when your villager count reaches it (steps at the same count go by game time), with a preview of the next one. Pick your own build with `--build <aoe4guides URL or id>` (fetched once, cached in `logs/builds/`, also used in team games), or turn it off with `--no-build`. If HUD reads fail it holds on the current step.

**Team games**: detected from aoe4world (ranked/quick match), or forced with `--team`. The coach runs macro alerts only (house, idle, spend): no opening pick, no AGE UP benchmark, no strategy tips.

**Knowledge** (`knowledge/`): the opening pick and tips get a counter cheat sheet plus a strategy triangle (`counters.md`, hand-written, edit freely) and both civs' real units by age (`civs.json`, generated from aoe4world's game data by `python -I tools/build_knowledge.py`; rerun after a patch). The model is told to make no civ claims beyond these facts. With the opening pick, the coach shows the villager split to aim for when clicking Feudal and at the end of Feudal, from a recent, well-rated community build for your civ and that opening (`openings.json`, from aoe4guides.com via `python -I tools/build_openings.py`; rerun each season).

**Post-game review** (`review.py`): when a game ends the coach waits for aoe4world's game summary (a minute or two) and prints a breakdown: age-ups vs the opponent, villager production gaps, banked resources with what to do about them, idle villagers, and both armies checked against the counter data, plus the model's "3 things to fix" (given only those numbers). Saved as `review_<game>.md` in the game's `logs/` folder. Run it yourself with `python review.py` (last game) or `python review.py --game <id>`. Needs `COACH_PROFILE_ID`; only ranked/quick match games have aoe4world summaries. The review also lists the game's fights (from when units died on both sides, valued at unit cost).

**Profile** (`player_profile.py`): every review adds the game's key numbers to `logs/profile.json` (Castle time vs the opponent, whether you built the counter to their main unit, army spread, fight trades, villager gaps, idle, banked resources). A weakness that shows up in at least 2 and at least half of your last 5 games is "recurring": it's listed in a Trends section at the top of each review, the opening pick and tips are told to coach it eagerly, and a recurring late Castle adds an AGE UP reminder for Castle by 10:00. Rebuild it from saved games with `python review.py --rebuild-profile`.

## Getting started (Windows)

1. **Install Python 3.10 or newer** (python.org or the Microsoft Store), then in a terminal:
   ```
   git clone https://github.com/mattfel1/aoe4_live_coach
   cd aoe4_live_coach
   pip install -r requirements.txt
   copy .env.example .env
   ```
2. **Get your own SambaNova API key** at cloud.sambanova.ai (free tier works, but slows down at busy times). Every screenshot is one API call, roughly 500-900 an hour while the coach runs.
3. **Fill in `.env`** (open it in any text editor):
   - `SAMBANOVA_API_KEY=` your key. Never commit or share this file.
   - `COACH_PLAYER=` your in-game name (without emoji), so the model knows which player is you.
   - `COACH_PROFILE_ID=` the number in your aoe4world profile URL (`aoe4world.com/players/<number>-YourName`). Use your own, not someone else's. It gives exact civs, detects team games, and powers the post-game review. Only ranked/quick match games show up there.
4. **Set AoE4 to borderless fullscreen** (Settings > Graphics > Display Mode). Exclusive fullscreen hides the overlay. A small dot at the top of the overlay shows the coach is alive: green = reading your game (blinks on each read), amber = reads failing (SambaNova slow), grey = running, not in a game.

## Run

Start the coach before queueing, leave it running, press **Ctrl+C** when you're done for the day (wait for the post-game review to print first, or run `python review.py` later).

```
python coach.py                       # 1v1: opening pick, alerts, tips, post-game review
python coach.py --team                # team game outside ranked/QM: macro alerts only
python coach.py --plan fc             # pick the opening yourself (feudal, fc, 2tc)
python coach.py --debug               # also print every HUD read
python review.py                      # breakdown of your last ranked/QM game (prints a link to the page)
python review.py --ago 2              # ...or the game 2 before that (--game <id> also works)
python coach.py --image shot.png      # test the HUD read on a screenshot (writes hud_debug.jpg)
```

Don't leave it running when you're not playing: it keeps sending screenshots of whatever is on screen.

Options: `--interval 4` (seconds between screenshots), `--tip-every 90` (0 turns tips off), `--monitor 1`, `--no-frames`, `--civ English --vs French`.

Each game's HUD reads are logged to `logs/<timestamp>/states.jsonl` for post-game review.

**Screenshots in the review.** The coach saves a 720p screenshot with every read (about 100 MB for a 25-minute game). The review (`review_<game>.html`; the terminal prints a link to paste into your browser) shows the frames around each problem, like the worst fight or the peak of banked resources. After that it keeps only those frames (a few MB) and deletes the rest. A reviewed game keeps those few. Leftovers, like games that never got a review, are deleted after 3 days (`COACH_FRAME_DAYS` in `.env` to change). The HTML has the pictures built in, so old reviews keep theirs. `--no-frames` turns screenshots off.

## Known limits

- The model gets one composite image: the full frame plus a 3x zoom of the bottom-left resource panel. If you use a non-default UI scale and the zoom misses the panel, tune `HUD_TOP` / `HUD_WIDTH` in `capture.py`.
- Every alert depends on the model reading the HUD correctly, so run `--image` on a few screenshots first. If the model misreads things, try `COACH_VISION_MODEL=MiniMax-M3.1-Flash`.
- No villager-production alert: the HUD only counts gathering and idle villagers (garrisoned, building and walking ones vanish), so it can't tell whether your TC is producing.
- AGE UP keeps nagging (on a 45s cooldown) while your landmark is under construction.
- `python test_rules.py` runs offline tests of the alert logic (also `test_knowledge.py`, `test_profile.py`, `test_buildorder.py`, `test_vilqueue.py`).
