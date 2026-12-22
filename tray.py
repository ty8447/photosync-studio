"""System tray icon, the close-to-tray choice and desktop notifications."""
import tkinter as tk
from tkinter import ttk
from PIL import Image
from theme import BG, MUTED, FONT

CLOSE = {'ask': 'Ask me each time', 'tray': 'Keep running in the tray', 'quit': 'Quit PhotoSync Studio'}


class Tray:
    def __init__(self, app, hub, icon_path):
        self.app = app; self.hub = hub; self.config = hub.config; self.icon = None; self.icon_path = icon_path; self.told = False

    @property
    def notifications(self): return self.config.values.get('notifications', True)

    # Main thread -------------------------------------------------------------
    def request_close(self):
        """The window's close button: hide to the tray or quit, asking the first time unless told not to."""
        choice = self.config.values.get('on_close', 'ask')
        if choice == 'ask': choice = self.ask()
        if choice == 'tray': self.hide()
        elif choice == 'quit': self.quit()

    def ask(self):
        win = tk.Toplevel(self.app); win.title('Close PhotoSync Studio'); win.transient(self.app); win.configure(bg=BG); win.resizable(False, False); result = [None]
        f = ttk.Frame(win, padding=22); f.pack(fill='both')
        ttk.Label(f, text='Keep PhotoSync Studio running?', style='Heading.TLabel').pack(anchor='w')
        ttk.Label(f, text='In the tray it keeps syncing your folders, checks for duplicates and updates, and can notify you when something needs you.', style='Muted.TLabel', wraplength=400).pack(anchor='w', pady=(6, 12))
        remember = tk.BooleanVar(value=False); notify = tk.BooleanVar(value=self.notifications)
        ttk.Checkbutton(f, text='Show notifications while in the tray', variable=notify).pack(anchor='w')
        ttk.Checkbutton(f, text="Remember my choice (change it later in Settings)", variable=remember).pack(anchor='w', pady=(2, 14))
        row = ttk.Frame(f); row.pack(fill='x')
        def pick(choice):
            result[0] = choice; self.config['notifications'] = notify.get()
            if remember.get(): self.config['on_close'] = choice
            self.config.save(); win.destroy()
        ttk.Button(row, text='Quit', command=lambda: pick('quit')).pack(side='right')
        ttk.Button(row, text='Keep running in tray', style='Accent.TButton', command=lambda: pick('tray')).pack(side='right', padx=8)
        ttk.Button(row, text='Cancel', command=win.destroy).pack(side='left')
        win.bind('<Escape>', lambda e: win.destroy()); win.grab_set(); win.wait_window()
        return result[0]

    def hide(self):
        if not self.start(): self.quit(); return  # No tray available: closing really closes.
        self.app.withdraw()
        if not self.told and self.notifications:
            self.told = True; self.notify('Still running', 'PhotoSync Studio is in the tray. Click its icon to open it, or right-click to quit.', force=True)

    def show(self):
        self.app.deiconify(); self.app.state('normal'); self.app.lift(); self.app.focus_force()

    def quit(self):
        self.stop(); self.app.close()

    def notify(self, title, text, force=False):
        """A Windows notification, when the window is hidden or not in front and notifications are on."""
        if not self.icon or not (force or self.notifications): return
        try: hidden = self.app.state() == 'withdrawn' or self.app.focus_displayof() is None
        except tk.TclError: hidden = True
        if force or hidden:
            try: self.icon.notify(text[:250], title[:60])
            except Exception: pass

    # Tray icon (runs on its own thread) ---------------------------------------
    def start(self):
        if self.icon: return True
        try:
            import pystray
            def later(fn): return lambda icon=None, item=None: self.hub.queue.put((lambda _: fn(), None))
            menu = pystray.Menu(
                pystray.MenuItem('Open PhotoSync Studio', later(self.show), default=True),
                pystray.MenuItem('Review duplicates', later(lambda: (self.show(), self.hub.open_reviews()))),
                pystray.MenuItem('Sync folders now', later(lambda: self.hub.import_page.sync(manual=True))),
                pystray.MenuItem('Check for updates', later(lambda: self.app.updater.check())),
                pystray.Menu.SEPARATOR,
                pystray.MenuItem('Quit', later(self.quit)))
            self.icon = pystray.Icon('PhotoSyncStudio', Image.open(self.icon_path), 'PhotoSync Studio', menu); self.icon.run_detached(); return True
        except Exception:
            self.icon = None; return False

    def stop(self):
        if self.icon:
            try: self.icon.stop()
            except Exception: pass
            self.icon = None
