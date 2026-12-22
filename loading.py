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
        self.job = self.frame._root().after(30, self.spin)

    def hide(self):
        if self.frame:
            if self.job: self.frame._root().after_cancel(self.job)
            self.frame.destroy(); self.frame = None

    @property
    def visible(self): return self.frame is not None


class Activity:
    """Header indicator for background work: a spinner, what is running, and a progress bar.

    begin() returns a task; call task.update(text, n, total) from the main thread and task.end() when done.
    """
    def __init__(self, parent):
        self.tasks = []; self.angle = 0; self.job = None
        self.frame = tk.Frame(parent, bg=BG)
        self.canvas = tk.Canvas(self.frame, width=18, height=18, bg=BG, highlightthickness=0); self.canvas.pack(side='left', padx=(0, 8))
        box = tk.Frame(self.frame, bg=BG); box.pack(side='left')
        self.text = tk.StringVar(); tk.Label(box, textvariable=self.text, bg=BG, fg=MUTED, font=(FONT, 9), anchor='w', width=58).pack(anchor='w')
        self.bar = tk.Canvas(box, height=3, width=300, bg='#2a2f37', highlightthickness=0); self.bar.pack(anchor='w', pady=(2, 0), fill='x')

    def begin(self, title):
        task = Task(self, title); self.tasks.append(task); self.show(); return task

    def show(self):
        if not self.tasks:
            if self.job: self.frame._root().after_cancel(self.job); self.job = None
            self.frame.pack_forget(); return
        t = self.tasks[-1]; more = len(self.tasks) - 1
        self.text.set(t.title + (f' · {t.detail}' if t.detail else '') + (f'   (+{more} more)' if more else ''))
        if not self.frame.winfo_ismapped(): self.frame.pack(side='right', padx=14)
        if not self.job: self.spin()

    def spin(self):
        c = self.canvas; c.delete('all'); self.angle = (self.angle + 14) % 360
        c.create_oval(2, 2, 16, 16, outline='#2a2f37', width=2); c.create_arc(2, 2, 16, 16, start=self.angle, extent=110, style='arc', outline=ACC, width=2)
        b = self.bar; b.delete('all'); w = max(1, b.winfo_width()); t = self.tasks[-1] if self.tasks else None
        if t and t.total: b.create_rectangle(0, 0, w * min(1, t.n / t.total), 3, fill=ACC, width=0)
        else: x = (self.angle / 360) * (w + 80) - 80; b.create_rectangle(x, 0, x + 80, 3, fill=ACC, width=0)  # Indeterminate sweep.
        self.job = self.frame._root().after(33, self.spin)


class Task:
    def __init__(self, activity, title): self.activity = activity; self.title = title; self.detail = ''; self.n = 0; self.total = 0

    def update(self, detail='', n=0, total=0):
        self.detail, self.n, self.total = detail, n, total
        if self in self.activity.tasks: self.activity.show()

    def end(self):
        if self in self.activity.tasks: self.activity.tasks.remove(self); self.activity.show()
