#!/usr/bin/env python3
"""AoE4 live coach: screenshot -> SambaNova vision (HUD to JSON) -> local rules -> overlay.

  python coach.py --plan fc            # preload an opening
  python coach.py --plan auto          # pick an opening from the matchup (loading screen)
  python coach.py --image shot.png     # test the HUD read on a saved screenshot
"""
import argparse
import ctypes
import json
import os
import sys
import queue
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import aoe4world
import buildorder
import capture
import frames
import knowledge
import player_profile
import review
import samba
import vilqueue
from plans import PLANS
from rules import Rules, fmt, parse_clock

GAME_OVER_SECS = 45  # this long without gameplay on screen = game ended
TIPS_FROM = 180  # no strategy tips during the build order (game seconds)
PLAN_WAIT_SECS = 30  # if the loading screen was missed, pick the opening this far into the game
API_POLL_SECS = 15  # how often to ask aoe4world for the ongoing game while waiting for one
REVIEW_WAIT_SECS = 300  # how long to wait for aoe4world's post-game summary
LATE_PLAN_SECS = 90  # after a mid-game restart, don't announce an opening this late
LATE_CASTLE_TARGET = 600  # AGE UP nag for Castle by 10:00 when reviews keep showing a late Castle
# aoe4world profile id (the number in aoe4world.com/players/<id>-Name). .env is loaded by samba.
PROFILE_ID = os.environ.get("COACH_PROFILE_ID", "").strip() or None


class Voice:
    def __init__(self):
        self.q = queue.Queue()
        threading.Thread(target=self._run, daemon=True).start()

    def _run(self):
        try:  # SAPI is COM; COM must be initialized on this (non-main) thread
            import comtypes
            comtypes.CoInitialize()
        except Exception:
            pass
        import pyttsx3
        eng = pyttsx3.init()
        eng.setProperty("rate", 190)
        while True:
            text = self.q.get()
            while not self.q.empty():  # only say the latest, never a stale backlog
                text = self.q.get()
            eng.say(text)
            eng.runAndWait()

    def say(self, text):
        self.q.put(text)


class Coach:
    def __init__(self, args, ui: queue.Queue, voice: Voice | None, build: dict | None = None):
        self.args, self.ui, self.voice = args, ui, voice
        self.custom_build = build  # chosen with --build; otherwise the opening's community build
        self.pool = ThreadPoolExecutor(2)
        self.api_pool = ThreadPoolExecutor(1)
        self.vq_pool = ThreadPoolExecutor(1)  # villager-queue matching (local CPU)
        self.vq = vilqueue.VilQueue()
        self.done_games: set = set()  # aoe4world game ids already coached (API can lag the end)
        self.frames_on = not getattr(args, "no_frames", False)  # screenshots for the review, pruned after it
        try:
            n = frames.sweep()
            if n:
                print(f"Deleted {n} screenshots older than {frames.KEEP_DAYS:g} days.")
        except Exception as e:
            print("screenshot cleanup:", e)
        self.reset()

    def reset(self):
        self.vq.reset()
        try:  # recurring weaknesses from past reviews (logs/profile.json)
            prof = player_profile.load()
            self.notes = player_profile.coach_notes(prof)
            self.late_castle = player_profile.has("late_castle", prof)
        except Exception as e:
            print("profile:", e)
            self.notes, self.late_castle = "", False
        self.plan_key = None if self.args.plan == "auto" else self.args.plan
        self.rules = Rules(self.plan(self.plan_key or "feudal"))
        self.my_civ, self.enemy_civ = self.args.civ, self.args.vs
        self.plan_future = self.tip_future = None
        self.in_game = False
        self.last_game_seen = 0.0
        self.start_wall = None
        self.last_t = 0.0
        self.last_read_wall = None
        self.last_tip_t = 0.0
        self.history: list[str] = []
        self.log = None
        self.plan_msg: str | None = None
        self.age: int | None = None
        self.api_future = None
        self.api_next = 0.0
        self.api_game: dict | None = None
        self.team = self.args.team  # team game: macro alerts only
        self.split_shown = False
        self.map: str | None = None
        self.walker: buildorder.Walker | None = None
        self.build_off = self.args.no_build  # set once the walk is over (or never applies)
        self.build_done_t: float | None = None

    def plan(self, key: str) -> dict:
        """The plan, plus a Castle Age deadline if a late Castle keeps showing up in reviews."""
        p = PLANS[key]
        if self.late_castle and 3 not in p["age_targets"]:
            p = {**p, "age_targets": {**p["age_targets"], 3: LATE_CASTLE_TARGET}}
        return p

    def context(self) -> str:
        """Extra prompt context: recurring weaknesses, plus the map (water maps change openings)."""
        m = ""
        if self.map and review.is_water_map(self.map):  # learned from docks in past games
            m = (f"MAP: {self.map}, a WATER map (docks were built here in the player's past games). "
                 "Factor docks, fishing and warships into the advice (see NAVAL).\n")
        elif self.map:
            m = f"MAP: {self.map}.\n"
        return m + self.notes

    # ---- output helpers
    def say(self, text):
        if self.voice:
            self.voice.say(text)

    def post(self, kind, text):
        self.ui.put((kind, text))
        print(f"[{kind}] {text}")

    # ---- game lifecycle
    def start_game(self):
        self.in_game = True
        self.start_wall = time.time()
        d = Path("logs") / time.strftime("%Y%m%d-%H%M%S")
        d.mkdir(parents=True, exist_ok=True)
        self.log_dir = d
        self.log = open(d / "states.jsonl", "a", encoding="utf-8")
        print(f"Game started, logging to {d}")
        self._log_plan()

    def _log_plan(self):
        """The opening pick usually happens on the loading screen, before the log exists."""
        if self.log and self.plan_msg:
            self.log.write(json.dumps({"event": "plan", "text": self.plan_msg}) + "\n")
            self.log.flush()
            self.plan_msg = None

    def end_game(self):
        print("Game over, resetting.")
        if self.api_game:
            self.done_games.add(self.api_game["game_id"])
        if self.log:
            self.log.close()
            if PROFILE_ID and not self.args.no_review:
                self.start_review()
        self.post("tip", "")
        self.post("build", "")
        self.reset()

    def start_review(self):
        """Post-game breakdown in the background: aoe4world needs a minute or two to publish
        the game summary, so review.run waits for it (up to REVIEW_WAIT_SECS)."""
        gid = self.api_game["game_id"] if self.api_game else None
        # With a game id, let the review find every log folder of this game by time (a
        # mid-game restart splits one game over two folders).
        dirs = None if gid else [self.log_dir]

        def job():
            try:
                if gid is None:  # no live lookup this game: use the last game if it's this one
                    time.sleep(60)
                path = review.run(PROFILE_ID, gid, dirs, wait=REVIEW_WAIT_SECS)
                if path:
                    self.post("tip", "Post-game review ready: opens when you leave the game")
                    self.open_when_free(path)
            except Exception as e:
                print("review failed:", e, "(rerun with: python review.py)")

        print("Post-game review coming in a minute or two (or run: python review.py)")
        threading.Thread(target=job, daemon=True).start()

    def open_when_free(self, path, give_up=3600):
        """Open the review in the browser, but never over a game: wait until you're not in one
        and AoE4 isn't the window in front (e.g. you alt-tabbed out or closed it)."""
        end = time.time() + give_up
        while time.time() < end:
            if not self.in_game and "Age of Empires IV" not in foreground_title():
                os.startfile(path)
                self.post("tip", "")
                return
            time.sleep(5)
        print(f"Review not opened (you stayed in AoE4); it's at {path}")

    # ---- main loop
    def run(self):
        while True:
            t0 = time.time()
            try:
                self.step()
            except Exception as e:  # network hiccup, 429, bad JSON: just keep going
                print("step error:", e)
            time.sleep(max(0.0, self.args.interval - (time.time() - t0)))

    def step(self):
        img = capture.grab(self.args.monitor)
        comp, jpeg = capture.encode(img)
        vq_score = self.vq_pool.submit(self.vq.score, img)  # local, runs while the API call waits
        s = samba.read_state(comp)
        if not s:
            # Failed read (slow API): still keep the screenshot for the review, timed from the last good read
            if self.in_game and self.frames_on and self.last_read_wall:
                t_est = self.last_t + time.time() - self.last_read_wall
                self.vq_pool.submit(frames.save, img, t_est, self.log_dir)
            return
        t_now = parse_clock(s.get("game_time"))
        s["vil_queued"] = self.vq.check(img, t_now, self.my_civ, vq_score.result()) if s.get("in_game") else None
        if self.args.debug:
            print(json.dumps(s))

        self.poll_api()
        # Screen-read civs are a fallback: with a profile id, only once aoe4world has had 30
        # game seconds to show the game. Only real civ names count (the model misreads/guesses).
        if not PROFILE_ID or (self.in_game and self.last_t >= PLAN_WAIT_SECS and not self.api_game):
            if not self.my_civ and knowledge.civ_code(s.get("my_civ")):
                self.my_civ = s["my_civ"]
            if not self.enemy_civ and knowledge.civ_code(s.get("enemy_civ")):
                self.enemy_civ = s["enemy_civ"]
        self.check_plan()

        if not s.get("in_game"):
            if self.in_game and time.time() - self.last_game_seen > GAME_OVER_SECS:
                self.end_game()
            return
        self.last_game_seen = time.time()
        if not self.in_game:
            self.start_game()

        t = parse_clock(s.get("game_time"))
        if t is None:
            t = time.time() - self.start_wall
        if t < self.last_t - 60:  # clock jumped backwards: a new game started
            self.end_game()
            self.start_game()
        self.last_t = t
        self.last_read_wall = time.time()
        s["t"] = t
        if isinstance(s.get("age"), int):
            self.age = s["age"]

        self.log.write(json.dumps(s) + "\n")
        self.log.flush()
        if self.frames_on:
            self.vq_pool.submit(frames.save, img, t, self.log_dir)

        self.history.append(
            f"{fmt(t)} age{s.get('age')} vils{s.get('villagers')} pop{s.get('pop')}/{s.get('pop_cap')} "
            f"F{s.get('food')} W{s.get('wood')} G{s.get('gold')} S{s.get('stone')} idle{s.get('idle_villagers')}"
        )
        self.history = self.history[-10:]

        self.rules.civ_code = knowledge.civ_code(self.my_civ)
        alerts = self.rules.update(s, t)
        if alerts:
            self.post("alert", "  |  ".join(a.text for a in alerts))
            self.say(alerts[0].text.lower())

        self.check_build(s, t)
        self.check_tip(jpeg, t)

    def check_build(self, s, t):
        """Walk the build order on the villager count: show each step as you reach it."""
        if self.build_off:
            return
        if self.walker is None:
            if self.custom_build:
                build = self.custom_build
            elif self.team or not self.plan_key or not self.my_civ:
                return  # no build for team games; otherwise wait for the opening pick
            else:
                build = knowledge.opening_build(self.my_civ, self.plan_key)
            if not build:
                self.build_off = True
                return
            self.walker = buildorder.Walker(build)
            print(f"Build order: {build.get('title')} by {build.get('author')}")
        msg = self.walker.update(t, s.get("villagers"))
        if msg:
            self.post("build", msg)
            self.say(msg.split("\n")[0].removeprefix("BUILD: "))
        if self.walker.done:
            if self.build_done_t is None:
                self.build_done_t = t
            elif t > self.build_done_t + 60:  # leave the last step up for a minute
                self.post("build", "")
                self.build_off = True

    def poll_api(self):
        """Ask aoe4world (every API_POLL_SECS, in the background) for the ongoing game's civs."""
        if not PROFILE_ID or self.api_game:
            return
        f = self.api_future
        if f is not None and f.done():
            self.api_future = None
            try:
                g = f.result()
            except Exception as e:
                print("aoe4world:", e)
                g = None
            if g and g["game_id"] not in self.done_games:
                self.api_game = g
                self.my_civ = g["me"]
                es = g["enemies"]
                self.enemy_civ = es[0] if len(es) == 1 else (" + ".join(es) or None)
                self.team = self.team or bool(g["allies"])
                self.map = g.get("map")
                allies = f" (allies: {', '.join(g['allies'])})" if g["allies"] else ""
                print(f"aoe4world: {g['kind']} {self.my_civ} vs {self.enemy_civ}{allies}")
        if self.api_future is None and time.time() >= self.api_next:
            self.api_next = time.time() + API_POLL_SECS
            self.api_future = self.api_pool.submit(aoe4world.current_game, PROFILE_ID)

    def check_plan(self):
        if self.team:  # openings, benchmarks and matchup tips are 1v1 ideas
            if self.plan_key != "macro":
                self.plan_key, self.plan_future = "macro", None
                if not self.custom_build and self.walker:
                    self.walker = None
                    self.post("build", "")
                self.rules.plan = {}  # no AGE UP benchmark
                self.post("plan", "Team game: macro alerts only")
            return
        if self.plan_key:
            # Opening chosen with --plan: still show the villager split once the civ is known.
            if (not self.split_shown and self.args.plan != "auto" and self.my_civ
                    and not (self.in_game and self.last_t > LATE_PLAN_SECS)):
                self.split_shown = True
                split = None if self.custom_build else knowledge.opening_split(self.my_civ, self.plan_key)
                if split:
                    self.post("plan", f"{PLANS[self.plan_key]['name']}. {split}")
            return
        if self.plan_future is None:
            # Wait for both civs (loading screen). If that was missed, go with what we have
            # once the game is 30s in; with no civ at all, skip the pick silently.
            late = self.in_game and self.last_t >= PLAN_WAIT_SECS
            if self.my_civ and (self.enemy_civ or late):
                self.plan_future = self.pool.submit(samba.recommend_plan, self.my_civ, self.enemy_civ, PLANS, self.context())
            elif late and not self.my_civ:
                self.plan_key = "feudal"  # benchmarks only; nothing announced
                self.rules.plan = self.plan("feudal")
                print("No civs read; skipping the opening pick.")
        elif self.plan_future.done():
            res = None
            try:
                res = self.plan_future.result()
            except Exception as e:
                print("plan error:", e)
            if not res:  # don't announce a made-up "fallback" opening
                self.plan_key = "feudal"
                self.rules.plan = self.plan("feudal")
                return
            key, reason = res
            self.plan_key = key
            self.rules.plan = self.plan(key)
            if self.in_game and self.last_t > LATE_PLAN_SECS:  # coach restarted mid-game
                print(f"(opening pick {PLANS[key]['name']} not shown: game already underway)")
                return
            msg = f"Opening: {PLANS[key]['name']}. {reason}"
            split = None if self.custom_build else knowledge.opening_split(self.my_civ, key)
            if split:
                msg += f"\n{split}"
            self.plan_msg = f"{self.my_civ} vs {self.enemy_civ or '?'}: {msg}"
            self._log_plan()
            self.post("plan", msg)
            self.say(msg)

    def log_tip(self, tip):
        """Log each tip with the frame it was based on, so its claims can be checked later."""
        t, jpeg = getattr(self, "tip_req", (None, None))
        if not self.log or t is None:
            return
        name = f"tip_{int(t):05d}.jpg"
        (self.log_dir / name).write_bytes(jpeg)
        self.log.write(json.dumps({"event": "tip", "game_time": int(t), "text": tip, "frame": name}) + "\n")
        self.log.flush()

    def check_tip(self, jpeg, t):
        if self.team or not self.args.tip_every or t < TIPS_FROM:
            return
        f = self.tip_future
        if f is not None and f.done():
            self.tip_future = None
            try:
                tip = f.result()
                if tip:
                    self.post("tip", tip)
                    self.say(tip)
                    self.log_tip(tip)
            except Exception as e:
                print("tip error:", e)
        if self.tip_future is None and t - self.last_tip_t >= self.args.tip_every:
            self.last_tip_t = t
            self.tip_req = (t, jpeg)
            plan = PLANS[self.plan_key or "feudal"]
            self.tip_future = self.pool.submit(samba.coaching_tip, jpeg, plan, self.my_civ,
                                               self.enemy_civ, self.age, list(self.history), self.context())


def foreground_title() -> str:
    try:
        u = ctypes.windll.user32
        h = u.GetForegroundWindow()
        buf = ctypes.create_unicode_buffer(256)
        u.GetWindowTextW(h, buf, 256)
        return buf.value
    except Exception:
        return ""


def _dpi_aware():
    """With Windows display scaling (125%/150%), make capture and overlay use real pixels."""
    if sys.platform == "win32":
        try:
            ctypes.windll.shcore.SetProcessDpiAwareness(2)
        except Exception:
            try:
                ctypes.windll.user32.SetProcessDPIAware()
            except Exception:
                pass


def main():
    _dpi_aware()
    if hasattr(sys.stdout, "reconfigure"):  # odd characters in names/maps must not crash prints
        sys.stdout.reconfigure(errors="replace")
    ap = argparse.ArgumentParser(description="AoE4 live coach")
    ap.add_argument("--plan", choices=[*PLANS, "auto"], default="auto")
    ap.add_argument("--civ", default=os.environ.get("COACH_CIV") or None,
                    help="your civ (default: COACH_CIV in .env, else read from the loading screen)")
    ap.add_argument("--vs", help="opponent civ")
    ap.add_argument("--team", action="store_true",
                    help="macro alerts only (automatic for ranked/quick match team games)")
    ap.add_argument("--interval", type=float, default=4.0, help="seconds between screenshots")
    ap.add_argument("--tip-every", type=float, default=90.0, help="game seconds between strategy tips, 0=off")
    ap.add_argument("--monitor", type=int, default=1)
    ap.add_argument("--voice", action="store_true", help="also speak alerts and tips")
    ap.add_argument("--no-overlay", action="store_true", help="console only")
    ap.add_argument("--no-frames", action="store_true",
                    help="don't save screenshots for the review (normally saved, then pruned after the review)")
    ap.add_argument("--save-frames", action="store_true", help=argparse.SUPPRESS)  # old flag, now the default
    ap.add_argument("--debug", action="store_true", help="print every HUD read")
    ap.add_argument("--no-review", action="store_true", help="no automatic post-game review")
    ap.add_argument("--build", help="walk this aoe4guides build order step by step (its URL or id)")
    ap.add_argument("--no-build", action="store_true", help="don't walk a build order")
    ap.add_argument("--image", help="test mode: read one screenshot file, print, exit")
    args = ap.parse_args()

    build = None
    if args.build and not args.no_build:
        try:
            build = buildorder.fetch(args.build)
            print(f"Build order: {build['title']} by {build['author']} ({build['civ']}), {len(build['steps'])} steps")
        except Exception as e:
            sys.exit(f"Couldn't load build {args.build!r}: {e}")

    if args.image:
        img = capture.load(args.image)
        comp, jpeg = capture.encode(img)
        Path("hud_debug.jpg").write_bytes(comp)  # what the model sees (gitignored)
        sc = vilqueue.VilQueue().score(img)
        print(f"Villager icon in production queue: {'yes' if sc < vilqueue.THRESHOLD else 'no'} "
              f"(match {sc:.1f}, under {vilqueue.THRESHOLD} = yes)")
        t0 = time.time()
        s = samba.read_state(comp)
        print(f"HUD read ({time.time() - t0:.1f}s):", json.dumps(s, indent=2))
        plan = PLANS[args.plan if args.plan != "auto" else "feudal"]
        print("Tip:", samba.coaching_tip(jpeg, plan, args.civ or (s or {}).get("my_civ"),
                                         args.vs or (s or {}).get("enemy_civ"), (s or {}).get("age"), []))
        return

    ui: queue.Queue = queue.Queue()
    coach = Coach(args, ui, Voice() if args.voice else None, build)
    if args.no_overlay:
        coach.run()
    else:
        from overlay import Overlay
        threading.Thread(target=coach.run, daemon=True).start()
        Overlay(ui).run()


if __name__ == "__main__":
    main()
