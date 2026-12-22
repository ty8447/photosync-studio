"""A loading screen that covers a widget with a spinner and a message while work runs in the background."""
import math
import tkinter as tk
from theme import BG, MUTED, ACC, FONT


class Overlay:
    def __init__(self, parent, bg=BG):
        self.parent = parent; self.bg = bg; self.frame = None; self.angle = 0; self.job = None; self.text = tk.StringVar()

    def show(self, text='Loading…'):
        self.text.set(text)
        if self.frame: return
        self.frame = tk.Frame(self.parent, bg=self.bg); self.frame.place(relx=0, rely=0, relwidth=1, relheight=1); self.frame.lift()
        self.canvas = tk.Canvas(self.frame, width=56, height=56, bg=self.bg, highlightthickness=0); self.canvas.place(relx=.5, rely=.42, anchor='center')
        tk.Label(self.frame, textvariable=self.text, bg=self.bg, fg=MUTED, font=(FONT, 11), wraplength=520, justify='center').place(relx=.5, rely=.42, y=48, anchor='n')
        self.spin()

    def spin(self):
        if not self.frame or not self.frame.winfo_exists(): return
        c = self.canvas; c.delete('all'); self.angle = (self.angle + 12) % 360
        c.create_oval(6, 6, 50, 50, outline='#2a2f37', width=4); c.create_arc(6, 6, 50, 50, start=self.angle, extent=100, style='arc', outline=ACC, width=4)
        self.job = self.frame.after(30, self.spin)

    def hide(self):
        if self.frame:
            if self.job: self.frame.after_cancel(self.job)
            self.frame.destroy(); self.frame = None

    @property
    def visible(self): return self.frame is not None
