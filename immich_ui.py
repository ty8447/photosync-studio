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
import immich_api as I

BG = '#151a23'; PANEL = '#202734'; FIELD = '#293344'; FG = '#edf2fa'; MUTED = '#9eacc0'; ACC = '#63d6c4'; BLUE = '#3b637b'
SHOW = {'All photos & videos': {}, 'Photos': {'type': 'IMAGE'}, 'Videos': {'type': 'VIDEO'}, 'Favorites': {'isFavorite': True}, 'Not in an album': {'isNotInAlbum': True},
        'Archive': {'visibility': 'archive'}, 'Trash': {'withDeleted': True, 'trashedAfter': '1970-01-01T00:00:00.000Z'}}
CELL = 176


class Immich:
    """Shared connection, background work and the page switcher."""
    def __init__(self, app, nav):
        self.app = app; self.config = I.Config(app.store.base); self.ledger = I.Ledger(app.store.base); self.client = None
        self.queue = queue.Queue(); self.pool = ThreadPoolExecutor(3); self.thumbs = ThreadPoolExecutor(6); self.closed = False; self.view = 'local'; self.albums = []; self.waiting = []; self.connecting = False
        self.state = tk.StringVar(value='Immich: not set up'); self.tabs = {}
        for key, text in (('local', 'Local photos'), ('import', 'Import & upload'), ('library', 'Immich library')):
            self.tabs[key] = app.button(nav, text, lambda k=key: self.show(k))
        app.button(nav, 'Settings', self.settings, side='right'); ttk.Label(nav, textvariable=self.state, style='Muted.TLabel').pack(side='right', padx=10)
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
        for key, b in self.tabs.items(): b.configure(style='Accent.TButton' if key == self.view else 'TButton')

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
        self.refresh_albums(); self.library.reset()
        if self.view == 'library': self.library.reload()
        calls, self.waiting = self.waiting, []
        for fn in calls: fn()

    def refresh_albums(self):
        def done(albums):
            self.albums = albums; names = [a['albumName'] for a in albums]; self.import_page.album_box.configure(values=names); self.library.album_box.configure(values=['All albums'] + names)
        client = self.client
        if client: self.run(client.albums, done, lambda m: self.app.status.set('Immich albums: ' + m))

    def settings(self):
        app = self.app; win = tk.Toplevel(app); win.title('Immich settings'); win.transient(app); win.configure(bg=BG); win.resizable(False, False); f = ttk.Frame(win, padding=20); f.pack(fill='both')
        url = tk.StringVar(value=self.config['url']); key = tk.StringVar(value=self.config.api_key); note = tk.StringVar()
        ttk.Label(f, text='Connect to your Immich server', style='Heading.TLabel').pack(anchor='w', pady=(0, 10))
        ttk.Label(f, text='Server address (for example http://192.168.1.20:2283)').pack(anchor='w'); first = ttk.Entry(f, textvariable=url, width=62); first.pack(fill='x', pady=(2, 10))
        ttk.Label(f, text='API key').pack(anchor='w'); ttk.Entry(f, textvariable=key, show='•').pack(fill='x', pady=(2, 4))
        ttk.Label(f, text='Create a key in Immich under Account Settings > API Keys. It needs asset, album, stack and user read access; choosing all permissions is simplest. The key is stored encrypted for your Windows account.', style='Muted.TLabel', wraplength=440).pack(anchor='w')
        ttk.Label(f, textvariable=note, wraplength=440, foreground=ACC).pack(anchor='w', pady=8); row = ttk.Frame(f); row.pack(fill='x')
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
        check(left, 'Stack JPEG + RAW pairs', self.stack); check(left, 'Send star ratings and favorites', self.marks)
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
            if res.uploaded: self.hub.library.stale = True; self.hub.refresh_albums()
        def failed(message):
            self.finish(); self.status.set(message); self.write(message)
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


class LibraryPage:
    def __init__(self, hub):
        self.hub = hub; app = self.app = hub.app; self.frame = f = ttk.Frame(app); self.show_what = tk.StringVar(value='All photos & videos'); self.album = tk.StringVar(value='All albums'); self.query = tk.StringVar(); self.info = tk.StringVar(); self.stop = threading.Event()
        self.items = []; self.selected = set(); self.anchor = None; self.cursor = None; self.loading = False; self.token = 0; self.images = OrderedDict(); self.requested = set(); self.stale = True; self.cols = 1; self.job = None; self.busy = False
        bar = ttk.Frame(f); bar.pack(fill='x', pady=(0, 4))
        for var, vals, w in ((self.show_what, list(SHOW), 18), (self.album, ['All albums'], 24)):
            box = ttk.Combobox(bar, textvariable=var, values=vals, state='readonly', width=w); box.pack(side='left', padx=3); box.bind('<<ComboboxSelected>>', lambda e: self.reload())
        self.album_box = box; ttk.Label(bar, text='Search', style='Muted.TLabel').pack(side='left', padx=(8, 2)); entry = ttk.Entry(bar, textvariable=self.query); entry.pack(side='left', fill='x', expand=True, padx=3); entry.bind('<Return>', lambda e: self.reload())
        app.button(bar, 'Search', self.reload); app.button(bar, 'Clear', lambda: (self.query.set(''), self.reload())); app.button(bar, 'Refresh', lambda: (hub.refresh_albums(), self.reload()))
        self.actions = ttk.Frame(f); self.actions.pack(fill='x', pady=(0, 4)); self.build_actions(); ttk.Label(f, textvariable=self.info, style='Muted.TLabel').pack(anchor='w', padx=3)
        box = ttk.Frame(f); box.pack(fill='both', expand=True); self.canvas = c = tk.Canvas(box, bg=BG, highlightthickness=0, takefocus=True); sb = ttk.Scrollbar(box, orient='vertical', command=self.scroll); c.configure(yscrollcommand=sb.set, yscrollincrement=1); sb.pack(side='right', fill='y'); c.pack(fill='both', expand=True)
        c.bind('<Configure>', lambda e: self.layout()); c.bind('<MouseWheel>', lambda e: self.scroll('scroll', -int(e.delta * .8), 'units')); c.bind('<Button-1>', self.click); c.bind('<Double-1>', self.open); c.bind('<Button-3>', self.menu)
        for key, fn in (('<Control-a>', self.select_all), ('<Escape>', self.select_none), ('<Delete>', self.trash), ('f', lambda: self.favorite(True)), ('<Return>', self.open)):
            c.bind(key, lambda e, fn=fn: (fn(), 'break')[1])

    def commands(self):
        if self.show_what.get() == 'Trash': return [('Restore', self.restore), ('Download…', self.download)]
        archived = self.show_what.get() == 'Archive'; out = [('♥ Favorite', lambda: self.favorite(True)), ('Unfavorite', lambda: self.favorite(False)), ('Rate…', self.rate), ('Add to album…', self.add_album)]
        if self.album_id(): out.append(('Remove from album', self.remove_album))
        return out + [('Move to timeline' if archived else 'Archive', lambda: self.archive(not archived)), ('Download…', self.download), ('Open in browser', self.browser), ('Move to trash', self.trash)]

    def build_actions(self):
        for w in self.actions.winfo_children(): w.destroy()
        for text, fn in self.commands(): self.app.button(self.actions, text, fn, 'Danger.TButton' if text == 'Move to trash' else None)
        self.app.button(self.actions, 'Clear selection', self.select_none, side='right'); self.app.button(self.actions, 'Select all loaded', self.select_all, side='right')

    def album_id(self): return next((a['id'] for a in self.hub.albums if a['albumName'] == self.album.get()), None)

    def shown(self):
        self.canvas.focus_set()
        if not self.hub.need(): self.info.set('Connect to your Immich server to see your library.'); return
        if self.stale: self.reload()

    def reset(self):
        self.token += 1; self.items = []; self.selected.clear(); self.anchor = None; self.cursor = None; self.images.clear(); self.requested.clear(); self.loading = False; self.stale = True; self.info.set(''); self.draw()

    def reload(self):
        if not self.hub.need(self.reload): return
        self.reset(); self.stale = False; self.build_actions(); self.canvas.yview_moveto(0); self.more()

    def more(self):
        if self.loading or not self.hub.client: return
        self.loading = True; token = self.token; client = self.hub.client; query = self.query.get().strip(); what = self.show_what.get(); filters = dict(SHOW[what]); album = self.album_id()
        if album: filters['albumIds'] = [album]
        if what not in ('Archive', 'Trash') and not album: filters['visibility'] = 'timeline'
        if not query: filters['order'] = 'desc'
        cursor = self.cursor; self.info.set('Loading…')
        def done(res):
            if token != self.token: return
            self.loading = False; have = {a['id'] for a in self.items}; self.items += [a for a in res[0] if a['id'] not in have]; self.cursor = res[1]; self.layout()
        def failed(message):
            if token == self.token: self.loading = False; self.cursor = None; self.info.set(message)
        self.hub.run(lambda: client.search(filters, query, cursor), done, failed)

    # Drawing -----------------------------------------------------------------
    def scroll(self, *args): self.canvas.yview(*args); self.schedule()

    def schedule(self):
        if not self.job: self.job = self.app.after(15, self.draw)

    def layout(self):
        self.cols = max(1, self.canvas.winfo_width() // CELL); rows = -(-len(self.items) // self.cols); self.canvas.configure(scrollregion=(0, 0, self.cols * CELL, max(rows * CELL, self.canvas.winfo_height()))); self.draw()

    def draw(self):
        if self.job: self.app.after_cancel(self.job); self.job = None
        c = self.canvas; c.delete('all'); h = c.winfo_height(); top = c.canvasy(0)
        if not self.items:
            if not self.loading and self.hub.client and not self.stale: c.create_text(c.winfo_width() // 2, 90, text='Nothing here yet', fill=MUTED, font=('Segoe UI', 13))
            self.count(); return
        first = max(0, int(top // CELL)) * self.cols; last = min(len(self.items), (int((top + h) // CELL) + 1) * self.cols)
        for i in range(first, last):
            a = self.items[i]; x, y = i % self.cols * CELL, i // self.cols * CELL; on = a['id'] in self.selected; image = self.images.get(a['id'])
            c.create_rectangle(x + 3, y + 3, x + CELL - 3, y + CELL - 3, fill=BLUE if on else PANEL, outline=ACC if on else PANEL, width=2)
            if image: self.images.move_to_end(a['id']); c.create_image(x + CELL // 2, y + CELL // 2, image=image)
            else: c.create_text(x + CELL // 2, y + CELL // 2, text='…' if image is None else a.get('originalFileName', ''), fill=MUTED, width=CELL - 20); image is None and self.fetch(a['id'])
            badge = ('▶ ' if a.get('type') == 'VIDEO' else '') + ('♥ ' if a.get('isFavorite') else '') + '★' * ((a.get('exifInfo') or {}).get('rating') or 0)
            if badge: t = c.create_text(x + 12, y + CELL - 12, text=badge.strip(), fill='#ffd38b', anchor='sw', font=('Segoe UI', 10, 'bold')); c.tag_lower(c.create_rectangle(c.bbox(t), fill='#10141c', outline=''), t)
        while len(self.images) > max(600, 3 * (last - first)): self.requested.discard(self.images.popitem(last=False)[0])
        self.count()
        if self.cursor and not self.loading and last >= len(self.items) - 3 * self.cols: self.more()

    def count(self):
        if self.items or not self.loading:
            if self.items or not self.info.get() or self.info.get() == 'Loading…': self.info.set(f'{len(self.items):,}{"+" if self.cursor else ""} shown' + (f'  •  {len(self.selected):,} selected' if self.selected else '') + ('  •  Loading…' if self.loading else ''))

    def fetch(self, asset):
        if asset in self.requested: return
        self.requested.add(asset); token = self.token; client = self.hub.client; app = self.app
        def work():
            if token != self.token or self.stop.is_set(): return None
            image = Image.open(io.BytesIO(client.thumbnail(asset))); image.thumbnail((CELL - 14, CELL - 14)); return image.convert('RGB')
        def done(image):
            if image and token == self.token: self.images[asset] = ImageTk.PhotoImage(image, master=app); self.schedule()
        def failed(message):
            if token == self.token: self.images[asset] = False; self.schedule()
        self.hub.run(work, done, failed, self.hub.thumbs)

    # Selection ---------------------------------------------------------------
    def hit(self, e):
        col = int(self.canvas.canvasx(e.x) // CELL); i = int(self.canvas.canvasy(e.y) // CELL) * self.cols + col
        return i if col < self.cols and 0 <= i < len(self.items) else None

    def click(self, e):
        self.canvas.focus_set(); i = self.hit(e)
        if i is None: self.select_none(); return
        asset = self.items[i]['id']
        if e.state & 1 and self.anchor is not None: self.selected |= {a['id'] for a in self.items[min(i, self.anchor):max(i, self.anchor) + 1]}
        elif e.state & 4: self.selected ^= {asset}; self.anchor = i
        else: self.selected = {asset}; self.anchor = i
        self.draw()

    def select_all(self): self.selected = {a['id'] for a in self.items}; self.draw()
    def select_none(self): self.selected.clear(); self.draw()

    def menu(self, e):
        i = self.hit(e)
        if i is None: return
        if self.items[i]['id'] not in self.selected: self.selected = {self.items[i]['id']}; self.anchor = i; self.draw()
        m = tk.Menu(self.app, tearoff=False); m.add_command(label='Open preview', command=self.open)
        for text, fn in self.commands(): m.add_command(label=text, command=fn)
        try: m.tk_popup(e.x_root, e.y_root)
        finally: m.grab_release()

    # Actions -----------------------------------------------------------------
    def act(self, label, fn, change=None, remove=False):
        """Run fn(client, ids) for the selection, then update what is on screen."""
        ids = [a['id'] for a in self.items if a['id'] in self.selected]
        if not ids: messagebox.showinfo('Immich library', 'Select photos first.', parent=self.app); return
        if self.busy: messagebox.showinfo('Immich library', 'Wait for the current action to finish.', parent=self.app); return
        client = self.hub.client; token = self.token; self.busy = True; self.app.status.set(label + '…')
        def done(_):
            self.busy = False; self.app.status.set(f'{label}: {len(ids):,} done.')
            if token != self.token: return
            chosen = set(ids)
            if remove: self.items = [a for a in self.items if a['id'] not in chosen]; self.selected -= chosen; self.anchor = None
            elif change:
                for a in self.items:
                    if a['id'] in chosen: change(a)
            self.layout()
        def failed(message): self.busy = False; self.hub.error(message)
        self.hub.run(lambda: fn(client, ids), done, failed)

    def favorite(self, on): self.act('Favorite' if on else 'Unfavorite', lambda c, ids: c.update(ids, isFavorite=on), lambda a: a.update(isFavorite=on), remove=not on and self.show_what.get() == 'Favorites')
    def archive(self, on): self.act('Archive' if on else 'Move to timeline', lambda c, ids: c.update(ids, visibility='archive' if on else 'timeline'), remove=not self.album_id())
    def restore(self): self.act('Restore', lambda c, ids: c.restore(ids), remove=True)

    def trash(self):
        if self.show_what.get() == 'Trash' or not self.selected: return
        if messagebox.askyesno('Move to trash', f'Move {len(self.selected):,} item{"s" if len(self.selected) != 1 else ""} to the Immich trash?\n\nYou can restore them from the Trash view until Immich empties it. Files on this PC are not affected.', parent=self.app): self.act('Move to trash', lambda c, ids: c.trash(ids), remove=True)

    def rate(self):
        if not self.selected: self.act('', None); return
        n = simpledialog.askinteger('Rate', 'Stars, 1 to 5:', minvalue=1, maxvalue=5, parent=self.app)
        if n: self.act('Rate', lambda c, ids: c.update(ids, rating=n), lambda a: a.update(exifInfo={**(a.get('exifInfo') or {}), 'rating': n}))

    def add_album(self):
        if not self.selected: self.act('', None); return
        win = tk.Toplevel(self.app); win.title('Add to album'); win.transient(self.app); win.configure(bg=BG); f = ttk.Frame(win, padding=18); f.pack(); name = tk.StringVar(); ttk.Label(f, text='Choose an album or type a new name').pack(anchor='w'); box = ttk.Combobox(f, textvariable=name, values=[a['albumName'] for a in self.hub.albums], width=42); box.pack(pady=10); box.focus_set()
        def go(e=None):
            text = name.get().strip()
            if text: win.destroy(); self.act(f'Add to "{text}"', lambda c, ids: (c.add_to_album(c.album_id(text), ids), self.hub.queue.put((lambda _: self.hub.refresh_albums(), None))))
        self.app.button(f, 'Add', go, 'Accent.TButton', side='right'); win.bind('<Return>', go); win.bind('<Escape>', lambda e: win.destroy())

    def remove_album(self):
        album = self.album_id()
        if album: self.act('Remove from album', lambda c, ids: c.remove_from_album(album, ids), remove=True)

    def browser(self):
        if len(self.selected) != 1: messagebox.showinfo('Immich library', 'Select one photo to open it in the browser.', parent=self.app); return
        webbrowser.open(f'{self.hub.client.url}/photos/{next(iter(self.selected))}')

    def download(self):
        if not self.selected: self.act('', None); return
        folder = filedialog.askdirectory(parent=self.app, title='Download originals to')
        if not folder: return
        names = {a['id']: a.get('originalFileName') or a['id'] for a in self.items}
        def work(client, ids):
            for n, asset in enumerate(ids, 1):
                safe = ''.join('_' if ch in '<>:"/\\|?*' or ord(ch) < 32 else ch for ch in names[asset]).rstrip('. ') or asset; target = Path(folder) / safe; k = 2
                while target.exists(): target = Path(folder) / f'{Path(safe).stem}_{k}{Path(safe).suffix}'; k += 1
                self.hub.queue.put((self.app.status.set, f'Downloading {n:,} of {len(ids):,}: {safe}')); client.download(asset, target, self.stop.is_set)
        self.act('Download', work)

    def open(self, e=None):
        i = self.hit(e) if e is not None else next((n for n, a in enumerate(self.items) if a['id'] in self.selected), None)
        if i is not None: Preview(self, i)


class Preview(tk.Toplevel):
    def __init__(self, page, index):
        super().__init__(page.app); self.page = page; self.items = page.items; self.index = index; self.image = None; self.token = 0; self.configure(bg='#10141c'); self.geometry('1200x820'); self.canvas = tk.Canvas(self, bg='#10141c', highlightthickness=0); self.canvas.pack(fill='both', expand=True)
        self.bind('<Escape>', lambda e: self.destroy()); self.bind('<Left>', lambda e: self.move(-1)); self.bind('<Right>', lambda e: self.move(1)); self.canvas.bind('<Configure>', lambda e: self.draw()); self.focus_set(); self.move(0)

    def move(self, d):
        self.index = max(0, min(len(self.items) - 1, self.index + d)); a = self.items[self.index]; self.title(f"{a.get('originalFileName', '')}  •  {(a.get('localDateTime') or '')[:16].replace('T', ' ')}" + ('  •  video still, open in browser to play' if a.get('type') == 'VIDEO' else '')); self.token += 1; token = self.token; client = self.page.hub.client; self.image = None; self.draw('Loading…')
        def done(im):
            if token == self.token and self.winfo_exists(): self.image = im; self.draw()
        self.page.hub.run(lambda: ImageOps.exif_transpose(Image.open(io.BytesIO(client.thumbnail(a['id'], 'preview')))).convert('RGB'), done, lambda m: token == self.token and self.winfo_exists() and self.draw(m), self.page.hub.thumbs)

    def draw(self, text=''):
        c = self.canvas; c.delete('all'); w, h = max(1, c.winfo_width()), max(1, c.winfo_height())
        if self.image: im = self.image.copy(); im.thumbnail((w, h), Image.LANCZOS); self.photo = ImageTk.PhotoImage(im, master=self); c.create_image(w // 2, h // 2, image=self.photo)
        elif text: c.create_text(w // 2, h // 2, text=text, fill=MUTED, width=w - 40)
