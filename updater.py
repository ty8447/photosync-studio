"""Checks GitHub for a newer release and installs it, depending on the user's choice in Settings."""
from __future__ import annotations
import hashlib, json, os, re, subprocess, sys, tempfile, threading, urllib.request, webbrowser
import tkinter as tk
from tkinter import ttk, messagebox
from theme import BG, PANEL, FG, MUTED, ACC, FONT

REPO = 'ty8447/photosync-studio'
MODES = {'prompt': 'Ask me when an update is available', 'auto': 'Install updates automatically', 'off': "Don't check for updates"}
EVERY = 6 * 60 * 60 * 1000


def version_tuple(text):
    return tuple(int(x) for x in re.findall(r'\d+', text)[:3]) or (0,)


def latest():
    """The newest published release as a dict, or None when GitHub cannot be reached or the repo is private."""
    req = urllib.request.Request(f'https://api.github.com/repos/{REPO}/releases/latest', headers={'Accept': 'application/vnd.github+json', 'User-Agent': 'PhotoSync-Studio-updater'})
    try:
        with urllib.request.urlopen(req, timeout=15) as res: return json.load(res)
    except (OSError, ValueError): return None


class Updater:
    def __init__(self, app, config, version):
        self.app = app; self.config = config; self.version = version; self.busy = False
        app.after(8000, self.tick)

    @property
    def mode(self): return self.config.values.get('updates', 'prompt')

    def tick(self):
        if self.mode != 'off': self.check(quiet=True)
        self.app.after(EVERY, self.tick)

    def check(self, quiet=False):
        if self.busy: return
        self.busy = True
        def work():
            release = latest(); self.app.after(0, lambda: self.found(release, quiet))
        threading.Thread(target=work, daemon=True).start()

    def found(self, release, quiet):
        self.busy = False
        if not release:
            if not quiet: messagebox.showinfo('Updates', "Couldn't reach GitHub to check for updates. If the project's repository is private, updates have to be downloaded by hand.", parent=self.app)
            return
        tag = release.get('tag_name', ''); newer = version_tuple(tag) > version_tuple(self.version)
        if not newer:
            if not quiet: messagebox.showinfo('Updates', f'PhotoSync Studio {self.version} is the newest version.', parent=self.app)
            return
        if quiet and self.config.values.get('skipped') == tag: return
        tray = getattr(self.app, 'tray', None)
        if tray: tray.notify('Update available', f'PhotoSync Studio {tag.lstrip("v")} is ready to install.' if self.mode != 'auto' else f'Installing PhotoSync Studio {tag.lstrip("v")}.')
        if self.mode == 'auto' and quiet and self.installable(release): self.install(release, ask=False); return
        self.prompt(release)

    def asset(self, release): return next((a for a in release.get('assets', []) if a['name'].lower().endswith('.exe')), None)
    def installable(self, release): return getattr(sys, 'frozen', False) and os.name == 'nt' and self.asset(release) is not None

    def prompt(self, release):
        tag = release['tag_name']; win = tk.Toplevel(self.app); win.title('Update available'); win.configure(bg=BG); win.transient(self.app); win.geometry('620x480')
        f = ttk.Frame(win, padding=20); f.pack(fill='both', expand=True)
        ttk.Label(f, text=f'PhotoSync Studio {tag.lstrip("v")} is available', style='Heading.TLabel').pack(anchor='w'); ttk.Label(f, text=f'You have {self.version}.', style='Muted.TLabel').pack(anchor='w', pady=(2, 10))
        notes = tk.Text(f, bg=PANEL, fg=FG, relief='flat', wrap='word', font=(FONT, 10), padx=10, pady=8, height=12); notes.insert('1.0', release.get('body') or ''); notes.configure(state='disabled'); notes.pack(fill='both', expand=True)
        bar = ttk.Frame(f); bar.pack(fill='x', pady=(12, 0)); b = self.app.button
        def skip(): self.config['skipped'] = tag; self.config.save(); win.destroy()
        def go():
            win.destroy()
            if self.installable(release): self.install(release, ask=False)
            else: webbrowser.open(release.get('html_url') or f'https://github.com/{REPO}/releases/latest')
        b(bar, 'Update now' if self.installable(release) else 'Open download page', go, 'Accent.TButton', side='right'); b(bar, 'Remind me later', win.destroy, side='right'); b(bar, 'Skip this version', skip, side='left')

    def install(self, release, ask=True):
        """Download the installer, check it, run it silently, and close so it can replace the app."""
        asset = self.asset(release)
        if self.app.immich.import_page.active or self.app.busy:
            self.app.status.set(f'Update {release["tag_name"]} will install when the current job finishes.'); self.app.after(60000, lambda: self.install(release, ask)); return
        self.app.status.set(f'Downloading update {release["tag_name"]}…'); hub = self.app.immich; task = hub.activity.begin(f'Downloading update {release["tag_name"]}'); total = asset.get('size', 0)
        def work():
            path = os.path.join(tempfile.gettempdir(), asset['name']); h = hashlib.sha256(); size = 0
            req = urllib.request.Request(asset['browser_download_url'], headers={'User-Agent': 'PhotoSync-Studio-updater'})
            with urllib.request.urlopen(req, timeout=60) as res, open(path, 'wb') as out:
                while block := res.read(1 << 20):
                    out.write(block); h.update(block); size += len(block); hub.queue.put((lambda a: task.update(f'{a[0] >> 20} of {a[1] >> 20} MB', *a), (size, total)))
            if size != asset.get('size', size): raise OSError('the download was incomplete')
            digest = (asset.get('digest') or '').removeprefix('sha256:')
            if digest and digest != h.hexdigest(): raise OSError('the download did not match the published checksum')
            return path
        def done(path):
            task.end()
            subprocess.Popen([path, '/SILENT', '/SUPPRESSMSGBOXES', '/NOCANCEL', '/CLOSEAPPLICATIONS', '/NORESTART'], close_fds=True); self.app.status.set('Installing the update; PhotoSync Studio will reopen.'); self.app.after(800, self.app.close)
        def failed(exc): task.end(); self.app.status.set(f'Update failed: {exc}'); messagebox.showerror('Update', f'The update could not be installed: {exc}', parent=self.app)
        def run():
            try: path = work()
            except Exception as exc: self.app.after(0, lambda: failed(exc)); return
            self.app.after(0, lambda: done(path))
        threading.Thread(target=run, daemon=True).start()
