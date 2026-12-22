"""Immich pages for PhotoSync Studio: import & upload, library, and connection settings."""
from __future__ import annotations
import io, os, queue, threading, time, webbrowser
import tkinter as tk
from collections import OrderedDict
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime
from pathlib import Path
from tkinter import ttk, filedialog, messagebox, simpledialog
from PIL import Image, ImageTk, ImageOps
import engine as E
import loading
import immich_api as I
from immich_library import LibraryPage
import review

from theme import BG, PANEL, FIELD, FG, MUTED, ACC, BLUE, GOLD


class Immich:
    """Shared connection, background work and the page switcher."""
    def __init__(self, app, nav):
        self.app = app; self.config = I.Config(app.store.base); self.ledger = I.Ledger(app.store.base); self.client = None
        self.queue = queue.Queue(); self.pool = ThreadPoolExecutor(3); self.thumbs = ThreadPoolExecutor(6); self.closed = False; self.view = 'local'; self.albums = []; self.waiting = []; self.connecting = False
        self.state = tk.StringVar(value='Immich: not set up'); self.tabs = {}
        style = ttk.Style(app)
        for name, color, weight in (('Nav.TButton', MUTED, 'normal'), ('NavOn.TButton', FG, 'bold')):
            style.layout(name, [('Button.padding', {'sticky': 'nsew', 'children': [('Button.label', {'sticky': 'nsew'})]})]); style.configure(name, background=BG, foreground=color, font=('Segoe UI', 12, weight), padding=(14, 6), borderwidth=0, relief='flat'); style.map(name, background=[('active', BG)], foreground=[('active', FG)])
        style.configure('Horizontal.TScale', background=FIELD, troughcolor=PANEL, borderwidth=0)
        style.configure('Side.Treeview', background=PANEL, fieldbackground=PANEL, foreground=FG, rowheight=26, borderwidth=0, font=('Segoe UI', 10)); style.map('Side.Treeview', background=[('selected', BLUE)])
        ttk.Frame(nav, width=24).pack(side='left')
        for key, text in (('import', 'Import'), ('local', 'Cull'), ('library', 'Library')):
            b = ttk.Button(nav, text=text, style='Nav.TButton', command=lambda k=key: self.show(k), takefocus=False); b.pack(side='left'); self.tabs[key] = b
        # The banner sits in a holder that grows from nothing, so it slides in instead of popping up.
        self.banner_box = tk.Frame(app, bg=BG, height=0); self.banner_box.pack_propagate(False); self.banner_height = 0; self.slide_job = None
        self.banner = tk.Frame(self.banner_box, bg=review.BANNER, cursor='hand2'); self.banner.pack(fill='both', expand=True, padx=18, pady=(4, 10)); self.banner_text = tk.StringVar(); self.reviews = None; self.review_job = None; self.review_future = None; self.review_window = None
        tk.Label(self.banner, textvariable=self.banner_text, bg=review.BANNER, fg='white', font=('Segoe UI', 11, 'bold'), padx=20, pady=12).pack(side='left')
        tk.Button(self.banner, text='Review now', command=self.open_reviews, bg='white', fg=review.BANNER, activebackground='#ece8ff', relief='flat', font=('Segoe UI', 10, 'bold'), padx=16, pady=4, cursor='hand2').pack(side='right', padx=16, pady=10)
        for w in (self.banner, *self.banner.winfo_children()[:1]): w.bind('<Button-1>', lambda e: self.open_reviews())
        self.nav_frame = nav
        app.button(nav, 'Settings', self.settings, side='right'); ttk.Label(nav, textvariable=self.state, style='Muted.TLabel').pack(side='right', padx=10)
        self.activity = loading.Activity(nav)
        self.import_page = ImportPage(self); self.library = LibraryPage(self); self.pages = {'import': self.import_page, 'library': self.library}; self.hidden = []
        self.mark_tab(); app.after(40, self.pump); app.after(300, lambda: self.connect(quiet=True)); app.after(15000, self.import_page.auto_tick)

    # Background work ---------------------------------------------------------
    def run(self, fn, done=None, failed=None, pool=None):
        def work():
            try: res = fn()
            except Exception as exc:
                message = str(exc) if isinstance(exc, I.ImmichError) else E.friendly_error(exc) if isinstance(exc, OSError) else f'{type(exc).__name__}: {exc}'
                self.queue.put((failed or self.error, message))
            else:
                if done: self.queue.put((done, res))
        (pool or self.pool).submit(work)

    def pump(self):
        end = time.monotonic() + .03
        try:
            while time.monotonic() < end:
                fn, arg = self.queue.get_nowait()
                try: fn(arg)
                except tk.TclError: pass  # The window that asked has been closed.
        except queue.Empty: pass
        if not self.closed: self.app.after(40, self.pump)

    def error(self, message): self.app.status.set(message); messagebox.showerror('Immich', message, parent=self.app)

    # Navigation --------------------------------------------------------------
    def mark_tab(self):
        for key, b in self.tabs.items(): b.configure(style='NavOn.TButton' if key == self.view else 'Nav.TButton')

    def show(self, view):
        if view == self.view: return
        if self.view == 'local':
            self.hidden = [(w, w.pack_info()) for w in self.app.local_widgets if w.winfo_manager() == 'pack']
            for w, _ in self.hidden: w.pack_forget()
        else: self.pages[self.view].frame.pack_forget()
        self.view = view
        if view == 'local':
            for w, info in self.hidden: w.pack(**info)
        else: self.pages[view].frame.pack(fill='both', expand=True, padx=18, pady=(4, 8)); self.pages[view].shown()
        self.mark_tab()

    # Connection --------------------------------------------------------------
    def need(self, then=None):
        """True when connected; otherwise connect first and call `then`."""
        if self.client: return True
        if self.config['url'] and self.config.api_key: self.connect(then=then)
        else: self.settings()
        return False

    def connect(self, quiet=False, then=None):
        url, key = self.config['url'], self.config.api_key
        if not url or not key: return
        if then: self.waiting.append(then)
        if self.connecting: return
        self.connecting = True; self.state.set('Immich: connecting…')
        def failed(message):
            self.connecting = False; self.waiting.clear(); self.state.set('Immich: offline')
            if quiet: self.app.status.set('Immich: ' + message)
            else: self.error(message)
        def ready(client): self.connecting = False; self.connected(client)
        self.run(lambda: I.Client(url, key).connect(), ready, failed)

    def connected(self, client):
        self.client = client; self.state.set(f"Immich {client.version}  •  {client.user.get('name') or client.user.get('email', '')}")
        self.refresh_albums(); self.library.reset(); self.library.load_sidebar(); self.check_reviews()
        if self.view == 'library': self.library.reload()
        calls, self.waiting = self.waiting, []
        for fn in calls: fn()

    # Reviews -----------------------------------------------------------------
    def check_reviews(self):
        """Look for duplicates in the background now and every 30 minutes; show the banner when there are some."""
        if self.review_job: self.app.after_cancel(self.review_job)
        self.review_job = self.app.after(30 * 60 * 1000, self.check_reviews)
        client = self.client
        if not client or self.closed or (self.review_future and not self.review_future.done()): return
        # The check is heavy (reading and comparing the whole library), so it runs in its own process
        # after the library has had a few seconds to load; the window stays responsive throughout.
        def start():
            if self.closed: return
            from concurrent.futures import ProcessPoolExecutor
            import multiprocessing
            ctx = multiprocessing.get_context('spawn')
            if not getattr(self, 'processes', None): self.progress_q = ctx.Queue(); self.processes = ProcessPoolExecutor(1, mp_context=ctx, initializer=review.init_progress, initargs=(self.progress_q,))
            self.review_task = self.activity.begin('Looking for duplicates'); self.review_task.update('starting')
            self.review_future = self.processes.submit(review.scan_in_process, client.url, client.key, str(self.app.store.base)); self.watch_reviews()
        self.app.after(3000, start)

    def watch_reviews(self):
        f = self.review_future
        if self.closed or not f: return
        last = None
        while True:
            try: last = self.progress_q.get_nowait()
            except Exception: break
        if last: self.review_task.update(*last)
        if not f.done(): self.app.after(250, self.watch_reviews); return
        self.review_task.end()
        try: items = f.result()
        except Exception as exc: self.app.status.set(f'Duplicate check: {exc}'); return
        self.app.status.set(f'Duplicate check finished: {len(items):,} to review.' if items else 'Duplicate check finished: no duplicates found.')
        self.reviews = items; self.reviews_changed(len(items))
        if self.review_window and self.review_window.winfo_exists(): self.review_window.fill(items)

    def reviews_changed(self, count):
        before = getattr(self, 'review_count', None); self.review_count = count
        if count and before is not None and count > before and getattr(self, 'tray', None): self.tray.notify('New possible duplicates', f'{count - before:,} new, {count:,} waiting for review. Open PhotoSync Studio to review them.')
        elif count and before is None and getattr(self, 'tray', None): self.tray.notify('Duplicates to review', f'{count:,} possible duplicates are waiting for review.')
        if count: self.banner_text.set(f'🔔  {count:,} possible duplicate{"s" if count != 1 else ""} to review: keep the best copy, stack them, or skip for now.')
        self.slide(62 if count else 0)

    def slide(self, target):
        """Ease the banner open or closed over about a quarter of a second."""
        if self.slide_job: self.app.after_cancel(self.slide_job); self.slide_job = None
        if not self.banner_box.winfo_ismapped() and target: self.banner_box.pack(fill='x', after=self.nav_frame)
        step = target - self.banner_height
        if abs(step) <= 1:
            self.banner_height = target; self.banner_box.configure(height=max(1, target))
            if not target: self.banner_box.pack_forget()
            return
        self.banner_height += max(1, abs(step) // 3) * (1 if step > 0 else -1); self.banner_box.configure(height=self.banner_height); self.slide_job = self.app.after(16, lambda: self.slide(target))

    def open_reviews(self):
        if not self.need(self.open_reviews): return
        if self.review_window and self.review_window.winfo_exists(): self.review_window.lift(); return
        self.review_window = review.ReviewCenter(self, self.reviews)
        if self.reviews is None and not (self.review_future and not self.review_future.done()): self.check_reviews()

    def refresh_albums(self):
        def done(albums):
            self.albums = albums; names = [a['albumName'] for a in albums]; self.import_page.album_box.configure(values=names); self.library.fill_sidebar(albums, *self.library.extras())
        client = self.client
        if client: self.run(client.albums, done, lambda m: self.app.status.set('Immich albums: ' + m))

    def settings(self):
        app = self.app; win = tk.Toplevel(app); win.title('Immich settings'); win.transient(app); win.configure(bg=BG); win.resizable(False, False); f = ttk.Frame(win, padding=20); f.pack(fill='both')
        url = tk.StringVar(value=self.config['url']); key = tk.StringVar(value=self.config.api_key); note = tk.StringVar()
        ttk.Label(f, text='Connect to your Immich server', style='Heading.TLabel').pack(anchor='w', pady=(0, 10))
        ttk.Label(f, text='Server address (for example http://192.168.1.20:2283)').pack(anchor='w'); first = ttk.Entry(f, textvariable=url, width=62); first.pack(fill='x', pady=(2, 10))
        ttk.Label(f, text='API key').pack(anchor='w'); ttk.Entry(f, textvariable=key, show='•').pack(fill='x', pady=(2, 4))
        ttk.Label(f, text='Create a key in Immich under Account Settings > API Keys. It needs asset, album, stack and user read access; choosing all permissions is simplest. The key is stored encrypted for your Windows account.', style='Muted.TLabel', wraplength=440).pack(anchor='w')
        ttk.Label(f, textvariable=note, wraplength=440, foreground=ACC).pack(anchor='w', pady=8)
        updates = tk.StringVar(value=__import__('updater').MODES.get(self.config.values.get('updates', 'prompt')))
        up = ttk.Frame(f); up.pack(fill='x', pady=(0, 10)); ttk.Label(up, text='Software updates').pack(side='left'); box = ttk.Combobox(up, textvariable=updates, values=list(__import__('updater').MODES.values()), state='readonly', width=34); box.pack(side='left', padx=8)
        def set_updates(e=None):
            modes = __import__('updater').MODES; self.config['updates'] = next(k for k, v in modes.items() if v == updates.get()); self.config.save()
        box.bind('<<ComboboxSelected>>', set_updates); app.button(up, 'Check now', lambda: app.updater.check())
        import tray as T
        closing = tk.StringVar(value=T.CLOSE.get(self.config.values.get('on_close', 'ask'))); notes = tk.BooleanVar(value=self.config.values.get('notifications', True))
        cl = ttk.Frame(f); cl.pack(fill='x', pady=(0, 6)); ttk.Label(cl, text='Closing the window').pack(side='left'); cb = ttk.Combobox(cl, textvariable=closing, values=list(T.CLOSE.values()), state='readonly', width=34); cb.pack(side='left', padx=8)
        def set_close(e=None): self.config['on_close'] = next(k for k, v in T.CLOSE.items() if v == closing.get()); self.config.save()
        cb.bind('<<ComboboxSelected>>', set_close)
        def set_notes(): self.config['notifications'] = notes.get(); self.config.save()
        ttk.Checkbutton(f, text='Show notifications (new duplicates, finished imports and syncs, updates)', variable=notes, command=set_notes).pack(anchor='w', pady=(0, 10))
        row = ttk.Frame(f); row.pack(fill='x')
        def keys_page():
            try: webbrowser.open(I.normalize_url(url.get()) + '/user-settings?isOpen=api-keys')
            except I.ImmichError as exc: note.set(str(exc))
        def from_cli():
            found = I.cli_login()
            if found: url.set(found[0]); key.set(found[1]); note.set('Loaded. Choose Connect to use it.')
            else: note.set('No saved Immich CLI login was found on this PC.')
        def save():
            if not key.get().strip(): note.set('Enter an API key.'); return
            note.set('Connecting…'); button.state(['disabled'])
            def ok(client):
                self.config['url'] = client.url; self.config.api_key = client.key; self.config.save(); self.connected(client); win.destroy()
            def bad(message): note.set(message); button.state(['!disabled'])
            address, secret = url.get(), key.get(); self.run(lambda: I.Client(address, secret).connect(), ok, bad)
        def forget():
            if self.import_page.active: note.set('Wait for the current import to finish first.'); return
            self.config['url'] = ''; self.config.api_key = ''; self.config.save(); self.client = None; self.albums = []; self.state.set('Immich: not set up'); self.library.reset(); win.destroy()
        app.button(row, 'Get an API key…', keys_page); app.button(row, 'Use Immich CLI login', from_cli)
        if self.config['url']: app.button(row, 'Disconnect', forget)
        button = app.button(row, 'Connect', save, 'Accent.TButton', side='right'); win.bind('<Return>', lambda e: save()); win.bind('<Escape>', lambda e: win.destroy()); first.focus_set(); return win

    # From the local browser --------------------------------------------------
    def upload_selected(self, rows=None):
        rows = rows or self.app.targets()
        if not rows: messagebox.showinfo('Upload to Immich', 'Check or select photos first.', parent=self.app); return
        if not self.need(lambda: self.upload_selected(rows)): return
        files = [p for r in rows for p in r.paths()]; marks = {E.norm(p): (r.rating, bool(r.favorite)) for r in rows for p in r.paths()}
        self.show('import'); self.import_page.set_selection(files, marks, len(rows))

    def close(self):
        """Return False if the user wants to keep the app open."""
        if self.import_page.active and not messagebox.askyesno('Import running', 'An import or upload is still running. Stop it and exit?\n\nFinished files are kept; the rest can be continued later.', parent=self.app): return False
        if getattr(self, 'processes', None): self.processes.shutdown(wait=False, cancel_futures=True)
        if getattr(self, 'tray', None): self.tray.stop()
        self.import_page.stop.set(); self.library.stop.set(); self.closed = True; self.import_page.remember(); self.pool.shutdown(wait=False, cancel_futures=True); self.thumbs.shutdown(wait=False, cancel_futures=True)
        if not self.import_page.active: self.ledger.close()
        return True


class ImportPage:
    def __init__(self, hub):
        self.hub = hub; app = self.app = hub.app; c = hub.config; self.frame = f = ttk.Frame(app); self.active = False; self.stop = threading.Event(); self.selection = None; self.last_local = None; self.tick = (0, None); self.auto_error = None
        self.source = tk.StringVar(value=c['source']); self.dest = tk.StringVar(value=c['dest']); self.album = tk.StringVar(value=c['album']); self.recursive = tk.BooleanVar(value=c['recursive']); self.copy = tk.BooleanVar(value=c['copy']); self.upload = tk.BooleanVar(value=c['upload']); self.stack = tk.BooleanVar(value=c['stack']); self.marks = tk.BooleanVar(value=c['marks']); self.auto = tk.BooleanVar(value=c['auto_sync']); self.status = tk.StringVar(value='Choose a card or folder, then start.')
        body = ttk.Frame(f); body.pack(fill='both', expand=True); body.columnconfigure(0, weight=3, uniform='x'); body.columnconfigure(1, weight=2, uniform='x'); body.rowconfigure(0, weight=1)
        left = ttk.Frame(body, style='Panel.TFrame', padding=16); left.grid(row=0, column=0, sticky='nsew', padx=(0, 8)); right = ttk.Frame(body, style='Panel.TFrame', padding=16); right.grid(row=0, column=1, sticky='nsew')
        def heading(p, t): ttk.Label(p, text=t, style='Panel.TLabel', font=('Segoe UI', 12, 'bold'), foreground=ACC).pack(anchor='w', pady=(10, 4))
        def check(p, t, v): b = tk.Checkbutton(p, text=t, variable=v, bg=PANEL, fg=FG, selectcolor=FIELD, activebackground=PANEL, activeforeground=FG, highlightthickness=0, bd=0, anchor='w'); b.pack(anchor='w', pady=2); return b
        def folder(p, var):
            row = ttk.Frame(p, style='Panel.TFrame'); row.pack(fill='x', pady=2); e = ttk.Entry(row, textvariable=var); e.pack(side='left', fill='x', expand=True); app.button(row, 'Browse…', lambda: app.browse(var)); return row
        heading(left, '1   Where are the photos?'); self.selected_row = ttk.Frame(left, style='Panel.TFrame'); self.selected_text = tk.StringVar(); ttk.Label(self.selected_row, textvariable=self.selected_text, style='Panel.TLabel').pack(side='left'); app.button(self.selected_row, 'Choose a folder instead', self.clear_selection)
        self.folder_box = ttk.Frame(left, style='Panel.TFrame'); self.folder_box.pack(fill='x'); app.button(folder(self.folder_box, self.source), 'Find card', self.find_card); check(self.folder_box, 'Include subfolders', self.recursive)
        heading(left, '2   What should happen?'); check(left, 'Copy to this folder, sorted by capture date (originals stay on the card)', self.copy); folder(left, self.dest); check(left, 'Upload to Immich', self.upload)
        row = ttk.Frame(left, style='Panel.TFrame'); row.pack(fill='x', pady=4); ttk.Label(row, text='Album (optional)', style='Panel.TLabel').pack(side='left', padx=(0, 8)); self.album_box = ttk.Combobox(row, textvariable=self.album); self.album_box.pack(side='left', fill='x', expand=True)
        check(left, 'Stack RAW, JPEG and edited versions (also with matching photos already in Immich)', self.stack); check(left, 'Send star ratings and favorites', self.marks)
        row = ttk.Frame(left, style='Panel.TFrame'); row.pack(fill='x', pady=(12, 4)); self.go = app.button(row, 'Start', self.start, 'Accent.TButton'); self.cancel = app.button(row, 'Cancel', self.stop.set); self.review = app.button(row, 'Review copied photos', self.open_local); self.cancel.state(['disabled']); self.review.state(['disabled'])
        self.bar = ttk.Progressbar(left, mode='determinate'); self.bar.pack(fill='x', pady=6); label = ttk.Label(left, textvariable=self.status, style='Panel.TLabel', wraplength=600); label.pack(anchor='w', fill='x'); left.bind('<Configure>', lambda e: label.configure(wraplength=max(200, e.width - 40)))
        heading(right, 'Folders kept in sync'); note = ttk.Label(right, text='New photos and videos in these folders upload to Immich while the app is open. Nothing is ever deleted from your PC or from Immich.', style='Panel.TLabel', foreground=MUTED); note.pack(anchor='w', fill='x'); right.bind('<Configure>', lambda e: note.configure(wraplength=max(150, e.width - 40)))
        check(right, 'Sync automatically', self.auto).configure(command=self.auto_changed); self.folders = tk.Listbox(right, bg=FIELD, fg=FG, selectbackground=BLUE, relief='flat', height=5, highlightthickness=0, activestyle='none'); self.folders.pack(fill='x', pady=4)
        for p in c['watch']: self.folders.insert('end', p)
        row = ttk.Frame(right, style='Panel.TFrame'); row.pack(fill='x'); app.button(row, 'Add folder…', self.add_folder); app.button(row, 'Remove', self.remove_folder); app.button(row, 'Sync now', lambda: self.sync(manual=True))
        heading(right, 'Activity'); self.log = tk.Text(right, bg=FIELD, fg=FG, relief='flat', wrap='word', height=8, state='disabled', highlightthickness=0, padx=8, pady=6, font=('Segoe UI', 9)); self.log.pack(fill='both', expand=True)

    def shown(self): self.go.focus_set()

    def write(self, text):
        self.log.configure(state='normal'); self.log.insert('1.0', f'{datetime.now():%H:%M}  {text}\n'); self.log.delete('500.0', 'end'); self.log.configure(state='disabled')

    def remember(self):
        c = self.hub.config
        for k in ('source', 'dest', 'album', 'recursive', 'copy', 'upload', 'stack', 'marks'): c[k] = getattr(self, k).get()
        c['auto_sync'] = self.auto.get(); c['watch'] = list(self.folders.get(0, 'end')); c.save()

    def find_card(self):
        cards = I.removable_drives()
        if cards: self.source.set(str(Path(cards[0]) / 'DCIM')); self.status.set(f'Found a camera card in {cards[0]}' + (f' ({len(cards)} cards connected)' if len(cards) > 1 else ''))
        else: self.status.set('No camera card found. Insert a card with a DCIM folder, or browse to it.')

    def set_selection(self, files, marks, count):
        if self.active: messagebox.showinfo('Import running', 'Wait for the current import to finish, then choose Upload to Immich again.', parent=self.app); return
        self.selection = (files, marks); self.selected_text.set(f'{count:,} selected photo{"s" if count != 1 else ""} ({len(files):,} files)'); self.folder_box.pack_forget(); self.selected_row.pack(fill='x', after=self.frame.winfo_children()[0].winfo_children()[0].winfo_children()[0]); self.copy.set(False); self.upload.set(True); self.status.set('Pick an album if you like, then choose Start.')

    def clear_selection(self):
        if self.selection and not self.active: self.folder_box.pack(fill='x', after=self.selected_row); self.selected_row.pack_forget(); self.selection = None

    def start(self):
        if self.active: return
        copy, upload = self.copy.get(), self.upload.get(); source, dest = self.source.get().strip(), self.dest.get().strip()
        if not copy and not upload: messagebox.showinfo('Import', 'Choose Copy, Upload, or both.', parent=self.app); return
        if not self.selection and not Path(source or '?').is_dir(): messagebox.showinfo('Import', 'Choose a folder or card that is connected.', parent=self.app); return
        if copy:
            if not dest: messagebox.showinfo('Import', 'Choose where to copy the photos.', parent=self.app); return
            if not self.selection and (E.norm(dest) + os.sep).startswith(E.norm(source).rstrip(os.sep) + os.sep): messagebox.showinfo('Import', 'The copy folder cannot be inside the source folder.', parent=self.app); return
        if upload and not self.hub.need(self.start): return
        self.remember(); recursive = self.recursive.get(); selection = self.selection
        def files():
            if selection: return selection
            return I.find_media(source, recursive), {}
        self.launch(files, dest if copy else None, upload, self.album.get() if upload else '')

    def launch(self, files, dest, upload, album, auto=False):
        client = self.hub.client if upload else None; stack, use_marks = self.stack.get(), self.marks.get()
        self.active = True; self.stop.clear(); self.go.state(['disabled']); self.cancel.state(['!disabled']); self.status.set('Looking for photos and videos…'); last = [0]
        def progress(stage, n, total, name):
            now = time.monotonic()
            if now - last[0] > .1 or n == total: last[0] = now; self.hub.queue.put((self.progress, (stage, n, total, name)))
        def work():
            paths, marks = files()
            if not auto and not paths: raise I.ImmichError('No photos or videos were found there.')
            return I.ingest(paths, client, self.hub.ledger, dest, album, stack, marks if use_marks else {}, progress, self.stop.is_set, embedded=use_marks)
        def done(res):
            self.finish(); text = res.summary(); self.status.set(text); self.app.status.set('Immich: ' + text); self.write(('Sync: ' if auto else 'Import: ') + text)
            for e in res.errors[:50]: self.write('    ' + e)
            if len(res.errors) > 50: self.write(f'    and {len(res.errors) - 50} more')
            if dest and res.local: self.last_local = dest; self.review.state(['!disabled'])
            if not auto and not res.canceled and not res.errors: self.clear_selection()
            if res.uploaded: self.hub.library.stale = True; self.hub.refresh_albums(); self.hub.check_reviews()
            if getattr(self.hub, 'tray', None) and (res.uploaded or res.errors or not auto): self.hub.tray.notify(('Sync' if auto else 'Import') + (' finished with problems' if res.errors else ' complete'), text)
        def failed(message):
            self.finish(); self.status.set(message); self.write(message)
            if getattr(self.hub, 'tray', None): self.hub.tray.notify('Import stopped', message)
            if not auto: messagebox.showerror('Import', message, parent=self.app)
        self.hub.run(work, done, failed)

    def progress(self, info):
        stage, n, total, name = info; self.bar.configure(maximum=max(1, total), value=n); amount = f'{n / 1e6:,.0f} of {total / 1e6:,.0f} MB' if stage == 'Uploading' else f'{n:,} of {total:,}' if total else ''
        self.status.set(f'{stage}  {amount}  •  {name}')

    def finish(self): self.active = False; self.bar.configure(value=0); self.go.state(['!disabled']); self.cancel.state(['disabled'])

    def open_local(self):
        if self.last_local: self.hub.show('local'); self.app.r.set(''); self.app.j.set(self.last_local); self.app.scan()

    # Folder sync -------------------------------------------------------------
    def add_folder(self):
        p = filedialog.askdirectory(parent=self.app)
        if p and E.norm(p) not in map(E.norm, self.folders.get(0, 'end')): self.folders.insert('end', str(Path(p))); self.remember()

    def remove_folder(self):
        for i in reversed(self.folders.curselection()): self.folders.delete(i)
        self.remember()

    def auto_changed(self): self.remember(); self.auto.get() and self.sync()

    def auto_tick(self):
        if self.hub.closed: return
        if self.auto.get() and not self.active:
            if self.hub.client: self.sync()
            else: self.hub.connect(quiet=True)
        self.app.after(60000, self.auto_tick)

    def sync(self, manual=False):
        folders = list(self.folders.get(0, 'end'))
        if self.active or not folders:
            if manual: messagebox.showinfo('Sync', 'An import is already running.' if self.active else 'Add a folder first.', parent=self.app)
            return
        if not self.hub.client:
            if manual: self.hub.need(lambda: self.sync(True))
            return
        account = self.hub.client.account; ledger = self.hub.ledger
        def look():
            found = []; missing = []
            for f in folders:
                try: found += I.find_media(f)
                except I.ImmichError as exc: missing.append(str(exc))
            quiet = time.time() - 10; ready = []
            for p in ledger.pending(account, dict.fromkeys(found)):
                try:
                    if p.stat().st_mtime < quiet: ready.append(p)
                except OSError: pass
            return ready, missing
        def go(res):
            ready, missing = res; problem = '; '.join(missing)
            if problem and (manual or problem != self.auto_error): self.write('Sync: ' + problem)
            self.auto_error = problem
            if ready and not self.active: self.launch(lambda: (ready, {}), None, True, '', auto=True)
            elif manual and not ready: self.write('Sync: everything is up to date.')
        self.hub.run(look, go, lambda m: self.write('Sync: ' + m))
