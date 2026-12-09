"""Transparent, click-through, always-on-top overlay (Windows).

Messages on the queue: ("alert", text), ("tip", text), ("plan", text), ("build", text).
Anything else is ignored.
"""
import ctypes
import queue
import sys
import tkinter as tk

TRANS = "#010101"  # this color becomes fully transparent
RED, WHITE, YELLOW, CYAN = "#ff3b30", "#ffffff", "#ffd60a", "#64d2ff"
BUILD_SECS = 12  # a build order step shows this long, then hides until the next step


class Overlay:
    # Tip area: the opening explanation plus villager splits (~6 lines); below it, the
    # current build order step, shown for BUILD_SECS when it changes.
    W, H = 1000, 380
    BUILD_Y = 265
    # Top of the overlay as a fraction of screen height: below the age numeral, landmark
    # progress bar and clock (which end around 11-12% down).
    Y_FRAC = 0.15

    def __init__(self, q: queue.Queue):
        self.q = q
        self.root = tk.Tk()
        self.root.overrideredirect(True)
        self.root.attributes("-topmost", True)
        self.root.configure(bg=TRANS)
        if sys.platform == "win32":
            self.root.attributes("-transparentcolor", TRANS)
        sw, sh = self.root.winfo_screenwidth(), self.root.winfo_screenheight()
        self.root.geometry(f"{self.W}x{self.H}+{(sw - self.W) // 2}+{int(sh * self.Y_FRAC)}")

        self.c = tk.Canvas(self.root, width=self.W, height=self.H, bg=TRANS, highlightthickness=0)
        self.c.pack()
        self.alert = self._text(40, ("Segoe UI", 34, "bold"), RED)
        self.tip = self._text(78, ("Segoe UI", 17, "bold"), YELLOW, anchor="n")  # grows downwards
        self.build = self._text(self.BUILD_Y, ("Segoe UI", 15, "bold"), CYAN, anchor="n")
        self._alert_gen = 0
        self._tip_gen = 0

        self.root.after(100, self._win_setup)
        self.root.after(50, self._poll)

    def _text(self, y, font, color, anchor="center"):
        x, w = self.W // 2, self.W - 20
        kw = dict(text="", font=font, width=w, anchor=anchor, justify="center")
        ids = [self.c.create_text(x + dx, y + dy, fill="#000000", **kw)
               for dx, dy in ((2, 2), (-2, -2), (2, -2), (-2, 2))]
        ids.append(self.c.create_text(x, y, fill=color, **kw))
        return ids

    def _set(self, ids, text):
        for i in ids:
            self.c.itemconfigure(i, text=text)

    def _win_setup(self):
        if sys.platform != "win32":
            return
        u32 = ctypes.windll.user32
        try:
            hwnd = int(self.root.wm_frame(), 16)  # the real top-level window
        except (tk.TclError, ValueError):
            hwnd = u32.GetParent(self.root.winfo_id())
        GWL_EXSTYLE = -20
        style = u32.GetWindowLongW(hwnd, GWL_EXSTYLE)
        # layered | click-through | no alt-tab entry | never takes focus
        u32.SetWindowLongW(hwnd, GWL_EXSTYLE, style | 0x80000 | 0x20 | 0x80 | 0x08000000)
        # Hide the overlay from screen capture so the model doesn't read our own alerts
        # (WDA_EXCLUDEFROMCAPTURE, Windows 10 2004+).
        u32.SetWindowDisplayAffinity(hwnd, 0x11)

    def show_alert(self, text):
        self._alert_gen += 1
        gen = self._alert_gen
        self._set(self.alert, text)

        def tick(n):
            if gen != self._alert_gen:
                return
            if n >= 12:  # ~2.4s of flashing, then hold briefly and clear
                self.c.itemconfigure(self.alert[-1], fill=RED)
                self.root.after(1500, lambda: gen == self._alert_gen and self._set(self.alert, ""))
                return
            self.c.itemconfigure(self.alert[-1], fill=WHITE if n % 2 else RED)
            self.root.after(200, tick, n + 1)

        tick(0)

    def show_tip(self, text, secs=15):
        self._tip_gen += 1
        gen = self._tip_gen
        self._set(self.tip, text)
        self.root.after(secs * 1000, lambda: gen == self._tip_gen and self._set(self.tip, ""))

    def show_build(self, text, secs=BUILD_SECS):
        self._build_gen = getattr(self, "_build_gen", 0) + 1
        gen = self._build_gen
        self._set(self.build, text)
        if text:
            self.root.after(secs * 1000, lambda: gen == self._build_gen and self._set(self.build, ""))

    def _poll(self):
        try:
            while True:
                kind, text = self.q.get_nowait()
                if kind == "alert":
                    self.show_alert(text)
                elif kind == "tip":
                    self.show_tip(text)
                elif kind == "plan":  # opening pick on the loading screen: longer read, stays up
                    self.show_tip(text, secs=60)
                elif kind == "build":  # new build order step: shown for BUILD_SECS
                    self.show_build(text)
        except queue.Empty:
            pass
        self.root.after(50, self._poll)

    def run(self):
        try:
            self.root.mainloop()
        except KeyboardInterrupt:
            pass
