# AoE4 Live Coach: context for Claude Code

Owner: Matt. Casual, direct, wants concise answers, no em dashes, honest assessments.
Runs on Windows (Python 3.13 from the MS Store), AoE4 on a super-ultrawide monitor (~3.6:1).
SambaNova Cloud key is in `.env` (gitignored). Never commit keys.

## What it does
Every `--interval` seconds: screenshot -> one composite JPEG -> SambaNova vision model
(`gemma-4-31B-it`, OpenAI-compatible API at https://api.sambanova.ai/v1) returns HUD state as
JSON -> local rules (`rules.py`) fire alerts -> flashing click-through overlay (`overlay.py`).
Every ~30 game seconds, a strategy tip from the same model. `--plan fc|2tc|feudal|auto`.

- `capture.py`: composite = full frame on top, zoomed bottom-left resource panel and zoomed
  top-center (age numeral + game clock) below. Crop boxes are fractions of screen height.
- `samba.py`: prompts. Villagers = sum of per-resource counts + idle (computed in code).
- `rules.py`: QUEUE VILLAGERS, BUILD HOUSE, IDLE VILLAGER, SPEND X, AGE UP (suppressed when
  `aging_up`). Streaks filter misreads; cooldowns prevent spam. `python test_rules.py` = offline tests.
- `coach.py`: main loop, game start/end detection, JSONL logs in `logs/`, `--image` test mode
  (writes `hud_debug.jpg`, what the model actually sees).

## Status (2026-12-06)
- test1.png (Steam recording snip) with the panel zoom: all resource, villager, pop, idle numbers
  read correctly. Clock/age were wrong before the top-center zoom was added; that fix is untested.
- test2.png fails with SambaNova HTTP 400 "Unable to decode image". Not a size limit. Metadata
  stripping + baseline JPEG was added as a guess; untested. `--image` prints source format/info.
- Never run live in a game yet. Overlay and voice untested on real Windows.

Ground truth for the two test screenshots:
| | test1 | test2 |
|---|---|---|
| time | 12:36 | 19:53 |
| age | 2 | 3 |
| F/W/G/S | 420/366/783/31 | 18/380/1502/66 |
| vils F/W/G/S | 30/18/7/0 | 27/21/48/0 |
| pop | 63/70 | 155/200 |
| idle | 0 | 18 |
| villagers | 55 | 114 |
Matt is the red player ("Worrier Scout"); the top-center numeral matches his age.

## Next steps
1. Get test2 decoding; verify clock/age on both.
2. First live game with `--debug`; check latency (~3-5s per read) and alert noise.
3. Later: post-game review (aoe4world summary API + our state log, big-context model on Samba),
   short video clips of fights to MiniMax-M3.1-Flash.

Plan benchmark timings in `plans.py` are rough guesses; Matt should tune them.
