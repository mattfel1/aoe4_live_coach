"""Transparent, click-through, always-on-top overlay (Windows).

Messages on the queue: ("alert", text), ("tip", text), ("status", text).
"""
import ctypes
import queue
import sys
import tkinter as tk

TRANS = "#010101"  # this color becomes fully transparent
RED, WHITE, YELLOW, GREY = "#ff3b30", "#ffffff", "#ffd60a", "#cfcfcf"


class Overlay:
    W, H = 1000, 175

    def __init__(self, q: queue.Queue, y: int = 90):
        self.q = q
        self.root = tk.Tk()
        self.root.overrideredirect(True)
        self.root.attributes("-topmost", True)
        self.root.configure(bg=TRANS)
        if sys.platform == "win32":
            self.root.attributes("-transparentcolor", TRANS)
        sw = self.root.winfo_screenwidth()
        self.root.geometry(f"{self.W}x{self.H}+{(sw - self.W) // 2}+{y}")

        self.c = tk.Canvas(self.root, width=self.W, height=self.H, bg=TRANS, highlightthickness=0)
        self.c.pack()
        self.alert = self._text(50, ("Segoe UI", 34, "bold"), RED)
        self.tip = self._text(115, ("Segoe UI", 17, "bold"), YELLOW)
        self.status = self._text(158, ("Segoe UI", 10), GREY)
        self._alert_gen = 0
        self._tip_gen = 0

        self.root.after(100, self._win_setup)
        self.root.after(50, self._poll)

    def _text(self, y, font, color):
        x, w = self.W // 2, self.W - 20
        ids = [self.c.create_text(x + dx, y + dy, text="", font=font, fill="#000000", width=w)
               for dx, dy in ((2, 2), (-2, -2), (2, -2), (-2, 2))]
        ids.append(self.c.create_text(x, y, text="", font=font, fill=color, width=w))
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

    def _poll(self):
        try:
            while True:
                kind, text = self.q.get_nowait()
                if kind == "alert":
                    self.show_alert(text)
                elif kind == "tip":
                    self.show_tip(text)
                elif kind == "status":
                    self._set(self.status, text)
        except queue.Empty:
            pass
        self.root.after(50, self._poll)

    def run(self):
        try:
            self.root.mainloop()
        except KeyboardInterrupt:
            pass
