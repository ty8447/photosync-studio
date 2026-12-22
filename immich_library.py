"""The Immich library page: sidebar, lazy photo grid, inspector, and library-wide tools."""
from __future__ import annotations
import glob, io, os, subprocess, threading, time, webbrowser
import tkinter as tk
from collections import OrderedDict
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from tkinter import ttk, filedialog, messagebox, simpledialog
from PIL import Image, ImageTk, ImageOps
import immich_api as I
import stacking as S
from theme import BG, PANEL, FIELD, FG, MUTED, ACC, BLUE, GOLD, FONT

LIBRARY = [('all', 'All photos'), ('favorites', 'Favorites'), ('videos', 'Videos'), ('noalbum', 'Not in an album'), ('archive', 'Archive'), ('trash', 'Trash')]
SEARCH_MODES = {'Smart search': None, 'File name': 'originalFileName', 'Text in photo': 'ocr', 'Description': 'description'}
RATINGS = ['Any rating'] + [f'{n} star{"s" if n > 1 else ""}' for n in range(1, 6)]


# --------------------------------------------------------------------- feeds
class TimelineFeed:
    """Immich's own timeline: exact totals, stacks collapsed, months fetched as they scroll into view."""
    def __init__(self, client, params):
        self.client = client; self.params = {'withStacked': True, **params}; self.lock = threading.Lock()
        self.buckets = client.buckets(**self.params); self.starts = []; total = 0
        for b in self.buckets: self.starts.append(total); total += b['count']
        self.items = [None] * total; self.loaded = set(); self.loading = set(); self.done = True; self.total = total

    def need(self, index):
        """Return the bucket to fetch for index, or None."""
        if not self.buckets: return None
        lo, hi = 0, len(self.starts) - 1
        while lo < hi:
            mid = (lo + hi + 1) // 2
            if self.starts[mid] <= index: lo = mid
            else: hi = mid - 1
        with self.lock:
            if lo in self.loaded or lo in self.loading: return None
            self.loading.add(lo); return lo

    def fetch(self, b):
        try:
            d = self.client.bucket(self.buckets[b]['timeBucket'], **self.params); start = self.starts[b]; ids = d.get('id', [])
            col = lambda k, i, default=None: (d.get(k) or [default] * len(ids))[i]
            for i, asset in enumerate(ids[:self.buckets[b]['count']]):
                stack = col('stack', i)
                self.items[start + i] = {'id': asset, 'isFavorite': col('isFavorite', i, False), 'type': 'IMAGE' if col('isImage', i, True) else 'VIDEO', 'stackCount': stack[1] if stack else 0, 'stackId': stack[0] if stack else None, 'date': (col('fileCreatedAt', i, '') or '')[:10], 'isTrashed': col('isTrashed', i, False)}
            with self.lock: self.loaded.add(b)
        finally:
            with self.lock: self.loading.discard(b)

    def all_loaded(self): return len(self.loaded) == len(self.buckets)


class SearchFeed:
    def __init__(self, client, filters, query):
        self.client = client; self.filters = filters; self.query = query; self.items = []; self.cursor = None; self.done = False; self.busy = False; self.lock = threading.Lock()
        self.total = None if query else client.count(filters)

    def need(self, index):
        with self.lock:
            if self.done or self.busy or index < len(self.items) - 60: return None
            self.busy = True; return 0

    def fetch(self, _):
        try:
            found, self.cursor = self.client.search(self.filters, self.query, self.cursor, size=250); have = {a['id'] for a in self.items if a}
            for a in found:
                if a['id'] in have: continue
                ex = a.get('exifInfo') or {}; a['date'] = (a.get('localDateTime') or '')[:10]; a['rating'] = ex.get('rating'); self.items.append(a)
            self.done = not self.cursor or not found
        finally: self.busy = False

    def all_loaded(self): return self.done


# ------------------------------------------------------------------ editors
EDITORS = [('Adobe Lightroom Classic', r'Adobe\Adobe Lightroom Classic\Lightroom.exe'), ('Adobe Photoshop', r'Adobe\Adobe Photoshop *\Photoshop.exe'), ('Capture One', r'Capture One*\CaptureOne.exe'),
           ('DxO PhotoLab', r'DxO\DxO PhotoLab *\DxO.PhotoLab.exe'), ('Affinity Photo', r'Affinity\Photo*\Photo.exe'), ('Affinity', r'Affinity\Affinity\Affinity.exe'), ('ON1 Photo RAW', r'ON1\ON1 Photo RAW *\ON1 Photo RAW *.exe'),
           ('Luminar Neo', r'Skylum\Luminar Neo\Luminar Neo.exe'), ('darktable', r'darktable\bin\darktable.exe'), ('RawTherapee', r'RawTherapee\*\rawtherapee.exe'), ('GIMP', r'GIMP *\bin\gimp-*.exe'), ('Paint.NET', r'paint.net\paintdotnet.exe')]


def find_editors(saved=()):
    found = OrderedDict()
    roots = [os.environ.get(v) for v in ('ProgramFiles', 'ProgramFiles(x86)', 'LOCALAPPDATA')] + [os.path.join(os.environ.get('LOCALAPPDATA', ''), 'Programs')]
    for name, pattern in EDITORS:
        for root in filter(None, roots):
            hits = sorted(glob.glob(os.path.join(root, pattern)))
            if hits: found[name] = hits[-1]; break
    for item in saved:
        if os.path.isfile(item.get('path', '')): found[item['name']] = item['path']
    return found


# --------------------------------------------------------------------- page
class LibraryPage:
    def __init__(self, hub):
        self.hub = hub; app = self.app = hub.app; self.frame = f = ttk.Frame(app); self.stop = threading.Event(); self.feed = None; self.token = 0; self.selected = set(); self.anchor = None; self.focus = None
        self.images = OrderedDict(); self.requested = set(); self.stale = True; self.cols = 1; self.job = None; self.busy = False; self.source = 'all'; self.info = tk.StringVar(); self.cell = tk.IntVar(value=hub.config.values.get('cell', 190))
        self.query = tk.StringVar(); self.mode = tk.StringVar(value='Smart search'); self.kind = tk.StringVar(value='Photos & videos'); self.rating = tk.StringVar(value='Any rating'); self.order = tk.StringVar(value='Newest first'); self.inspected = None
        body = ttk.Panedwindow(f, orient='horizontal'); body.pack(fill='both', expand=True)
        side = ttk.Frame(body, style='Panel.TFrame', padding=(6, 8)); center = ttk.Frame(body); self.inspector = ttk.Frame(body, style='Panel.TFrame', padding=12); body.add(side, weight=0); body.add(center, weight=5); body.add(self.inspector, weight=0)
        ttk.Label(side, text='LIBRARY', style='Panel.TLabel', foreground=MUTED, font=(FONT, 8, 'bold')).pack(anchor='w', padx=6)
        self.tree = ttk.Treeview(side, show='tree', selectmode='browse', style='Side.Treeview'); sb = ttk.Scrollbar(side, orient='vertical', command=self.tree.yview); self.tree.configure(yscrollcommand=sb.set); sb.pack(side='right', fill='y'); self.tree.pack(fill='both', expand=True)
        self.tree.column('#0', width=230); self.tree.bind('<<TreeviewSelect>>', lambda e: self.pick()); self.fill_sidebar()
        # Search and filters.
        bar = ttk.Frame(center); bar.pack(fill='x', pady=(0, 6))
        ttk.Combobox(bar, textvariable=self.mode, values=list(SEARCH_MODES), state='readonly', width=13).pack(side='left', padx=(0, 3)); entry = ttk.Entry(bar, textvariable=self.query); entry.pack(side='left', fill='x', expand=True, padx=3); entry.bind('<Return>', lambda e: self.reload())
        for var, values, w in ((self.kind, ['Photos & videos', 'Photos', 'Videos'], 14), (self.rating, RATINGS, 10), (self.order, ['Newest first', 'Oldest first'], 12)):
            box = ttk.Combobox(bar, textvariable=var, values=values, state='readonly', width=w); box.pack(side='left', padx=3); box.bind('<<ComboboxSelected>>', lambda e: self.reload())
        app.button(bar, 'Clear', self.clear_filters); app.button(bar, 'Tools ▾', self.tools_menu)
        acts = ttk.Frame(center); acts.pack(fill='x', pady=(0, 4)); self.actions = acts
        for text, fn in (('♥', self.toggle_favorite), ('★', self.rate_menu), ('Album', self.add_album), ('Tag', self.add_tag), ('Stack', self.stack_selected), ('Edit in…', self.edit_menu), ('More ▾', self.more_menu), ('Trash', self.trash)):
            self.app.button(acts, text, fn, 'Danger.TButton' if text == 'Trash' else None, padx=2)
        zoom = ttk.Scale(acts, from_=120, to=300, variable=self.cell, command=lambda v: self.resized(), length=110); zoom.pack(side='right', padx=4); self.zoom_label = ttk.Label(acts, text='Size', style='Muted.TLabel'); self.zoom_label.pack(side='right'); self.bar = ttk.Progressbar(acts, length=140)
        ttk.Label(center, textvariable=self.info, style='Muted.TLabel').pack(anchor='w', padx=2)
        box = ttk.Frame(center); box.pack(fill='both', expand=True); self.canvas = c = tk.Canvas(box, bg=BG, highlightthickness=0, takefocus=True); sb = ttk.Scrollbar(box, orient='vertical', command=self.scroll); c.configure(yscrollcommand=sb.set, yscrollincrement=1); sb.pack(side='right', fill='y'); c.pack(fill='both', expand=True)
        c.bind('<Configure>', lambda e: self.layout()); c.bind('<MouseWheel>', lambda e: self.scroll('scroll', -int(e.delta * .9), 'units')); c.bind('<Button-1>', self.click); c.bind('<Double-1>', lambda e: self.open()); c.bind('<Button-3>', self.menu)
        keys = [('<Control-a>', self.select_all), ('<Escape>', self.select_none), ('<Delete>', self.trash), ('f', self.toggle_favorite), ('<Return>', self.open), ('<space>', self.open), ('<Left>', lambda: self.step(-1)), ('<Right>', lambda: self.step(1)), ('<Up>', lambda: self.step(-self.cols)), ('<Down>', lambda: self.step(self.cols))]
        keys += [(str(n), lambda n=n: self.rate(n)) for n in range(6)]
        for key, fn in keys: c.bind(key, lambda e, fn=fn: (fn(), 'break')[1])
        self.build_inspector()

    # Sidebar ------------------------------------------------------------------
    def extras(self): return getattr(self, 'people', []), getattr(self, 'tag_list', [])

    def fill_sidebar(self, albums=(), people=(), tags=()):
        self.people, self.tag_list = list(people), list(tags); t = self.tree; keep = t.selection()[0] if t.selection() else 'lib:all'; t.delete(*t.get_children())
        for key, text in LIBRARY: t.insert('', 'end', 'lib:' + key, text='   ' + text)
        for title, prefix, rows in (('ALBUMS', 'album', [(a['id'], f"{a['albumName']}   {a.get('assetCount', '')}") for a in albums]), ('PEOPLE', 'person', [(p['id'], p['name']) for p in people if p.get('name')]), ('TAGS', 'tag', [(x['id'], x['value']) for x in tags])):
            if not rows: continue
            t.insert('', 'end', 'head:' + prefix, text=f'{title}  ({len(rows):,})', open=prefix != 'person' or len(rows) < 30, tags=('head',))
            for i, text in rows: t.insert('head:' + prefix, 'end', f'{prefix}:{i}', text='   ' + text)
        t.tag_configure('head', foreground=MUTED, font=(FONT, 8, 'bold'))
        if t.exists(keep): t.selection_set(keep)

    def load_sidebar(self):
        client = self.hub.client
        if not client: return
        def work():
            try: people = client.people()
            except I.ImmichError: people = []
            try: tags = client.tags()
            except I.ImmichError: tags = []
            return people, tags
        self.hub.run(work, lambda r: self.fill_sidebar(self.hub.albums, *r), lambda m: self.fill_sidebar(self.hub.albums))

    def pick(self):
        sel = self.tree.selection()
        if not sel or sel[0].startswith('head:') or sel[0] == self.source: return
        self.source = sel[0]; self.reload()

    def clear_filters(self): self.query.set(''); self.kind.set('Photos & videos'); self.rating.set('Any rating'); self.reload()

    # Loading ------------------------------------------------------------------
    def shown(self):
        self.canvas.focus_set()
        if not self.hub.need(): self.info.set('Connect to your Immich server to see your library.'); return
        if self.stale: self.reload()

    def reset(self):
        self.token += 1; self.feed = None; self.selected.clear(); self.anchor = self.focus = None; self.images.clear(); self.requested.clear(); self.stale = True; self.info.set(''); self.inspect(); self.draw()

    def choices(self):
        """Read the filter widgets; this must happen on the main thread."""
        return dict(source=self.source, query=self.query.get().strip(), field=SEARCH_MODES[self.mode.get()], asc=self.order.get() == 'Oldest first', rating=RATINGS.index(self.rating.get()), typ={'Photos': 'IMAGE', 'Videos': 'VIDEO'}.get(self.kind.get()))

    @staticmethod
    def make_feed(client, source, query, field, asc, rating, typ):
        kind, value = (source.split(':', 1) + [''])[:2]; lib = value if kind == 'lib' else ''
        if not query and not rating and not typ and lib not in ('videos', 'noalbum'):
            params = {'order': 'asc' if asc else 'desc'}
            if lib == 'trash': params['isTrashed'] = True
            elif lib == 'archive': params['visibility'] = 'archive'
            elif lib == 'favorites': params.update(isFavorite=True, visibility='timeline')
            elif kind == 'album': params['albumId'] = value
            elif kind == 'person': params.update(personId=value, visibility='timeline')
            elif kind == 'tag': params.update(tagId=value, visibility='timeline')
            else: params['visibility'] = 'timeline'
            return TimelineFeed(client, params)
        filters = {'withExif': True}
        if lib == 'trash': filters.update(withDeleted=True, trashedAfter='1970-01-01T00:00:00.000Z')
        elif lib == 'archive': filters['visibility'] = 'archive'
        elif kind != 'album': filters['visibility'] = 'timeline'
        if lib == 'favorites': filters['isFavorite'] = True
        if lib == 'videos': typ = 'VIDEO'
        if lib == 'noalbum': filters['isNotInAlbum'] = True
        if kind == 'album': filters['albumIds'] = [value]
        if kind == 'person': filters['personIds'] = [value]
        if kind == 'tag': filters['tagIds'] = [value]
        if typ: filters['type'] = typ
        if rating: filters['rating'] = rating
        if field and query: filters[field] = query; query = ''
        if not query: filters['order'] = 'asc' if asc else 'desc'
        return SearchFeed(client, filters, query)

    def reload(self):
        if not self.hub.need(self.reload): return
        self.reset(); self.stale = False; token = self.token; client = self.hub.client; opts = self.choices(); self.info.set('Loading…'); self.canvas.yview_moveto(0)
        def ready(feed):
            if token != self.token: return
            self.feed = feed; self.layout()
        def failed(message):
            if token == self.token: self.info.set(message)
        self.hub.run(lambda: self.make_feed(client, **opts), ready, failed)

    def ensure(self, index):
        feed = self.feed; part = feed.need(index) if feed else None
        if part is None: return
        token = self.token
        def done(_):
            if token == self.token: self.layout()
        def failed(message):
            if token == self.token: self.info.set(message)
        self.hub.run(lambda: feed.fetch(part), done, failed)

    # Grid -----------------------------------------------------------------------
    @property
    def size(self): return int(self.cell.get())

    def resized(self):
        self.images.clear(); self.requested.clear(); self.layout()

    def scroll(self, *args): self.canvas.yview(*args); self.schedule()

    def schedule(self):
        if not self.job: self.job = self.app.after(15, self.draw)

    def count(self): return len(self.feed.items) if self.feed else 0

    def layout(self):
        cell = self.size; self.cols = max(1, self.canvas.winfo_width() // cell); rows = -(-self.count() // self.cols)
        self.canvas.configure(scrollregion=(0, 0, self.cols * cell, max(rows * cell, self.canvas.winfo_height()))); self.draw()

    def draw(self):
        if self.job: self.app.after_cancel(self.job); self.job = None
        c = self.canvas; c.delete('all'); h = c.winfo_height(); top = c.canvasy(0); cell = self.size; items = self.feed.items if self.feed else []
        if not items:
            if self.feed and self.feed.all_loaded(): c.create_text(c.winfo_width() // 2, 90, text='Nothing here', fill=MUTED, font=(FONT, 13))
            elif self.feed: self.ensure(0)
            self.status(); return
        first = max(0, int(top // cell)) * self.cols; last = min(len(items), (int((top + h) // cell) + 1) * self.cols); pad = 3
        for i in range(first, last):
            a = items[i]; x, y = i % self.cols * cell, i // self.cols * cell
            if a is None: c.create_rectangle(x + pad, y + pad, x + cell - pad, y + cell - pad, fill=PANEL, outline=''); self.ensure(i); continue
            on = a['id'] in self.selected; image = self.images.get(a['id'])
            c.create_rectangle(x + pad, y + pad, x + cell - pad, y + cell - pad, fill=BLUE if on else PANEL, outline=ACC if on else (MUTED if a['id'] == self.focus else PANEL), width=2)
            if image: self.images.move_to_end(a['id']); c.create_image(x + cell // 2, y + cell // 2, image=image)
            else:
                if image is False: c.create_text(x + cell // 2, y + cell // 2, text=a.get('originalFileName', 'No preview'), fill=MUTED, width=cell - 20)
                else: self.fetch(a['id'])
            badges = []
            if a.get('type') == 'VIDEO': badges.append('▶')
            if a.get('stackCount'): badges.append(f"❐ {a['stackCount']}")
            if a.get('isFavorite'): badges.append('♥')
            if a.get('rating'): badges.append('★' * a['rating'])
            if badges:
                t = c.create_text(x + 10, y + cell - 10, text='  '.join(badges), fill=GOLD, anchor='sw', font=(FONT, 9, 'bold')); bx = c.bbox(t); c.tag_lower(c.create_rectangle(bx[0] - 4, bx[1] - 1, bx[2] + 4, bx[3] + 1, fill='#0b0c0e', outline=''), t)
        while len(self.images) > max(500, 3 * (last - first)): self.requested.discard(self.images.popitem(last=False)[0])
        if last >= len(items) - 3 * self.cols: self.ensure(len(items) - 1)
        self.status(first)

    def status(self, first=None):
        feed = self.feed
        if not feed: return
        total = feed.total if feed.total is not None else len(feed.items)
        bits = [f'{total:,} item{"s" if total != 1 else ""}' + ('' if feed.total is not None or feed.all_loaded() else '+')]
        if first is not None and feed.items and first < len(feed.items) and feed.items[first] and feed.items[first].get('date'):
            try: bits.append(time.strftime('%B %Y', time.strptime(feed.items[first]['date'], '%Y-%m-%d')))
            except ValueError: pass
        if self.selected: bits.append(f'{len(self.selected):,} selected')
        self.info.set('   •   '.join(bits))

    def fetch(self, asset):
        if asset in self.requested: return
        self.requested.add(asset); token = self.token; client = self.hub.client; app = self.app; size = self.size - 12
        def work():
            if token != self.token or self.stop.is_set(): return None
            image = ImageOps.exif_transpose(Image.open(io.BytesIO(client.thumbnail(asset)))); image.thumbnail((size, size)); return image.convert('RGB')
        def done(image):
            if image and token == self.token: self.images[asset] = ImageTk.PhotoImage(image, master=app); self.schedule()
        def failed(message):
            if token == self.token: self.images[asset] = False; self.schedule()
        self.hub.run(work, done, failed, self.hub.thumbs)

    # Selection ------------------------------------------------------------------
    def hit(self, e):
        cell = self.size; col = int(self.canvas.canvasx(e.x) // cell); i = int(self.canvas.canvasy(e.y) // cell) * self.cols + col
        return i if col < self.cols and 0 <= i < self.count() and self.feed.items[i] else None

    def click(self, e):
        self.canvas.focus_set(); i = self.hit(e)
        if i is None: self.select_none(); return
        asset = self.feed.items[i]['id']
        if e.state & 1 and self.anchor is not None: self.selected |= {a['id'] for a in self.feed.items[min(i, self.anchor):max(i, self.anchor) + 1] if a}
        elif e.state & 4: self.selected ^= {asset}; self.anchor = i
        else: self.selected = {asset}; self.anchor = i
        self.focus = asset; self.draw(); self.inspect()

    def step(self, d):
        if not self.feed: return
        i = max(0, min(self.count() - 1, (self.anchor or 0) + d))
        if self.feed.items[i] is None: return
        self.anchor = i; self.focus = self.feed.items[i]['id']; self.selected = {self.focus}; cell = self.size; y = i // self.cols * cell; top = self.canvas.canvasy(0); h = self.canvas.winfo_height()
        total = max(1, (-(-self.count() // self.cols)) * cell)
        if y < top or y + cell > top + h: self.canvas.yview_moveto(max(0, y - (h - cell) / 2) / total)
        self.draw(); self.inspect()

    def select_all(self):
        feed = self.feed
        if not feed: return
        if feed.all_loaded(): self.selected = {a['id'] for a in feed.items if a}; self.draw(); self.inspect(); return
        token = self.token; self.info.set('Selecting everything…')
        def work():
            if isinstance(feed, TimelineFeed):
                with ThreadPoolExecutor(4) as pool: list(pool.map(feed.fetch, [b for b in range(len(feed.buckets)) if b not in feed.loaded]))
            else:
                while not feed.done:
                    if self.stop.is_set(): return
                    feed.fetch(0)
        def done(_):
            if token == self.token: self.selected = {a['id'] for a in feed.items if a}; self.layout(); self.inspect()
        self.hub.run(work, done)

    def select_none(self): self.selected.clear(); self.draw(); self.inspect()

    def chosen(self):
        if not self.selected: messagebox.showinfo('Immich library', 'Select photos first. Click a photo, Ctrl+click to add, Shift+click for a range.', parent=self.app); return []
        return [a for a in (self.feed.items if self.feed else []) if a and a['id'] in self.selected]

    def menu(self, e):
        i = self.hit(e)
        if i is None: return
        a = self.feed.items[i]
        if a['id'] not in self.selected: self.selected = {a['id']}; self.anchor = i; self.focus = a['id']; self.draw(); self.inspect()
        m = tk.Menu(self.app, tearoff=False)
        for label, fn in (('Open preview', self.open), ('Open in browser', self.browser), None, ('Favorite / unfavorite', self.toggle_favorite), ('Rate…', self.rate_menu), ('Add to album…', self.add_album), ('Remove from this album', self.remove_album), ('Tag…', self.add_tag), None, ('Stack selected', self.stack_selected), ('Unstack', self.unstack), ('Archive / unarchive', self.archive), None, ('Edit in…', self.edit_menu), ('Download originals…', self.download), ('Create share link', self.share), None, ('Restore from trash', self.restore) if self.source == 'lib:trash' else ('Move to trash', self.trash)):
            if label is None: m.add_separator()
            else: m.add_command(label=label[0], command=label[1])
        try: m.tk_popup(e.x_root, e.y_root)
        finally: m.grab_release()

    # Actions --------------------------------------------------------------------
    def act(self, label, fn, change=None, remove=False, items=None, reload=False, chunked=False):
        """Run fn(client, ids) in the background for the selection, then update the grid.

        With `chunked`, large selections are split into parts that run side by side.
        """
        items = items if items is not None else self.chosen()
        if not items: return
        if self.busy: messagebox.showinfo('Immich library', 'Wait for the current action to finish.', parent=self.app); return
        ids = [a['id'] for a in items]; client = self.hub.client; token = self.token; self.busy = True; self.app.status.set(f'{label}…')
        def done(res):
            self.busy = False; self.app.status.set(res if isinstance(res, str) else f'{label}: {len(ids):,} done.')
            if token != self.token: return
            if reload: self.reload(); return
            chosen = set(ids)
            if remove and self.feed:
                self.feed.items = [a for a in self.feed.items if not a or a['id'] not in chosen]; self.selected -= chosen; self.anchor = None
                if self.feed.total is not None: self.feed.total = max(0, self.feed.total - len(chosen))
            elif change:
                for a in items: change(a)
            self.layout(); self.inspect(force=True)
        def failed(message): self.busy = False; self.hub.error(message)
        parts = [ids[i:i + 250] for i in range(0, len(ids), 250)] if chunked and len(ids) > 250 else [ids]
        def work():
            if len(parts) == 1: return fn(client, ids)
            finished = [0]; lock = threading.Lock()
            def one(part):
                fn(client, part)
                with lock: finished[0] += len(part); self.hub.queue.put((self.progress, (label, finished[0], len(ids))))
            with ThreadPoolExecutor(4) as pool: list(pool.map(one, parts))
        def finish(res): self.progress(None); done(res)
        def fail(message): self.progress(None); failed(message)
        if len(parts) > 1: self.progress((label, 0, len(ids)))
        self.hub.run(work, finish, fail)

    def progress(self, info):
        if info is None: self.bar.pack_forget(); return
        label, n, total = info; self.bar.configure(maximum=max(1, total), value=n)
        if not self.bar.winfo_ismapped(): self.bar.pack(side='right', padx=6, before=self.zoom_label)
        self.app.status.set(f'{label}: {n:,} of {total:,}')

    def toggle_favorite(self):
        items = self.chosen()
        if not items: return
        on = not all(a.get('isFavorite') for a in items)
        self.act('Favorite' if on else 'Unfavorite', lambda c, ids: c.update(ids, isFavorite=on), lambda a: a.update(isFavorite=on), remove=not on and self.source == 'lib:favorites', items=items, chunked=True)

    def rate(self, n): self.act('Rate', lambda c, ids: c.update(ids, rating=n or None), lambda a: a.update(rating=n), chunked=True)

    def rate_menu(self):
        if not self.chosen(): return
        m = tk.Menu(self.app, tearoff=False)
        for n in range(5, -1, -1): m.add_command(label='★' * n if n else 'Clear rating', command=lambda n=n: self.rate(n))
        self.popup(m)

    def more_menu(self):
        if not self.chosen(): return
        m = tk.Menu(self.app, tearoff=False)
        for label, fn in (('Unstack', self.unstack), ('Archive / unarchive', self.archive), ('Remove from this album', self.remove_album), ('Download originals…', self.download), ('Create share link', self.share), ('Open in browser', self.browser), ('Restore from trash', self.restore)):
            m.add_command(label=label, command=fn)
        self.popup(m)

    def popup(self, m):
        x, y = self.app.winfo_pointerxy()
        try: m.tk_popup(x, y)
        finally: m.grab_release()

    def archive(self):
        items = self.chosen()
        if not items: return
        back = self.source == 'lib:archive'
        self.act('Move to timeline' if back else 'Archive', lambda c, ids: c.update(ids, visibility='timeline' if back else 'archive'), remove=self.source in ('lib:all', 'lib:archive', 'lib:favorites'), items=items, chunked=True)

    def restore(self): self.act('Restore', lambda c, ids: c.restore(ids), remove=True, chunked=True)

    def trash(self):
        if self.source == 'lib:trash': return
        items = self.chosen()
        if items and messagebox.askyesno('Move to trash', f'Move {len(items):,} item{"s" if len(items) != 1 else ""} to the Immich trash?\n\nStacks move as a whole. You can restore them from Trash until Immich empties it. Files on this PC are not affected.', parent=self.app):
            self.act('Move to trash', lambda c, ids: c.trash(ids), remove=True, items=items, chunked=True)

    def album_dialog(self, title, names, then):
        win = tk.Toplevel(self.app); win.title(title); win.transient(self.app); win.configure(bg=BG); f = ttk.Frame(win, padding=18); f.pack(); name = tk.StringVar()
        ttk.Label(f, text='Choose one or type a new name').pack(anchor='w'); box = ttk.Combobox(f, textvariable=name, values=names, width=44); box.pack(pady=10); box.focus_set()
        def go(e=None):
            text = name.get().strip()
            if text: win.destroy(); then(text)
        self.app.button(f, 'OK', go, 'Accent.TButton', side='right'); win.bind('<Return>', go); win.bind('<Escape>', lambda e: win.destroy())

    def add_album(self):
        items = self.chosen()
        if not items: return
        def then(text):
            def work(c, ids): c.add_to_album(c.album_id(text), ids); self.hub.queue.put((lambda _: self.hub.refresh_albums(), None))
            self.act(f'Add to "{text}"', work, items=items)
        self.album_dialog('Add to album', [a['albumName'] for a in self.hub.albums], then)

    def remove_album(self):
        if not self.source.startswith('album:'): messagebox.showinfo('Remove from album', 'Open the album in the sidebar first.', parent=self.app); return
        album = self.source[6:]; self.act('Remove from album', lambda c, ids: c.remove_from_album(album, ids), remove=True, chunked=True)

    def add_tag(self):
        items = self.chosen()
        if not items: return
        def then(text):
            names = [t.strip() for t in text.split(',') if t.strip()]
            self.act('Tag', lambda c, ids: (c.tag(names, ids), self.hub.queue.put((lambda _: self.load_sidebar(), None)))[0], items=items)
        names = [self.tree.item(i, 'text').strip() for i in self.tree.get_children('head:tag')] if self.tree.exists('head:tag') else []
        self.album_dialog('Tag photos (separate several with commas; use / for nested tags)', names, then)

    def infos(self, client, ids):
        with ThreadPoolExecutor(6) as pool: return list(pool.map(client.asset, ids))

    def stack_selected(self):
        items = self.chosen()
        if len(items) < 2: messagebox.showinfo('Stack', 'Select two or more photos to stack. The edited version, or else the JPEG, becomes the cover.', parent=self.app); return
        def work(c, ids):
            info = self.infos(c, ids); order = sorted(info, key=lambda a: (S.rank(a['originalFileName']), a['originalFileName'].casefold())); c.stack([a['id'] for a in order]); return f'Stacked {len(ids)} photos.'
        self.act('Stack', work, items=items, reload=True)

    def unstack(self):
        items = self.chosen()
        if not items: return
        def work(c, ids):
            stacks = {a['stackId'] for a in items if a.get('stackId')} or {(x.get('stack') or {}).get('id') for x in self.infos(c, ids)} - {None}
            if not stacks: return 'None of the selected photos are stacked.'
            c.unstack(list(stacks)); return f'Unstacked {len(stacks)} stack{"s" if len(stacks) != 1 else ""}.'
        self.act('Unstack', work, items=items, reload=True)

    def share(self):
        items = self.chosen()
        if not items: return
        def done(url): self.app.clipboard_clear(); self.app.clipboard_append(url); messagebox.showinfo('Share link', f'The link is copied to the clipboard:\n\n{url}\n\nAnyone with it can view and download these photos. Remove it in Immich under Sharing.', parent=self.app)
        client = self.hub.client; ids = [a['id'] for a in items]; self.hub.run(lambda: client.share(ids), done)

    def browser(self):
        if self.focus and self.hub.client: webbrowser.open(f'{self.hub.client.url}/photos/{self.focus}')

    def save_originals(self, items, folder, then=None):
        client = self.hub.client; ids = [a['id'] for a in items]; folder = Path(folder)
        def work():
            saved = []
            for n, info in enumerate(self.infos(client, ids), 1):
                name = info.get('originalFileName') or info['id']; safe = ''.join('_' if ch in '<>:"/\\|?*' or ord(ch) < 32 else ch for ch in name).rstrip('. ') or info['id']
                where = folder / (info.get('localDateTime') or '')[:10] if then else folder; where.mkdir(parents=True, exist_ok=True); target = where / safe; k = 2
                if then and target.exists() and target.stat().st_size == ((info.get('exifInfo') or {}).get('fileSizeInByte') or -1): saved.append(target); continue
                while target.exists(): target = where / f'{Path(safe).stem}_{k}{Path(safe).suffix}'; k += 1
                self.hub.queue.put((self.app.status.set, f'Downloading {n:,} of {len(ids):,}: {safe}')); client.download(info['id'], target, self.stop.is_set); saved.append(target)
            return saved
        self.hub.run(work, then or (lambda saved: self.app.status.set(f'Downloaded {len(saved):,} originals to {folder}.')))

    def download(self):
        items = self.chosen()
        if not items: return
        folder = filedialog.askdirectory(parent=self.app, title='Download originals to')
        if folder: self.save_originals(items, folder)

    def edit_menu(self):
        items = self.chosen()
        if not items: return
        if len(items) > 30 and not messagebox.askyesno('Edit', f'Download {len(items)} originals for editing?', parent=self.app): return
        editors = find_editors(self.hub.config.values.get('editors', [])); m = tk.Menu(self.app, tearoff=False)
        for name, path in editors.items(): m.add_command(label=name, command=lambda p=path: self.edit(items, p))
        if editors: m.add_separator()
        m.add_command(label='Default app for the file type', command=lambda: self.edit(items, None)); m.add_command(label='Choose a program…', command=lambda: self.add_editor(items)); self.popup(m)

    def add_editor(self, items):
        path = filedialog.askopenfilename(parent=self.app, title='Choose your photo editor', filetypes=[('Programs', '*.exe')])
        if not path: return
        saved = [e for e in self.hub.config.values.get('editors', []) if e['path'] != path] + [{'name': Path(path).stem, 'path': path}]; self.hub.config['editors'] = saved; self.hub.config.save(); self.edit(items, path)

    def edit(self, items, program):
        folder = Path(self.hub.config.values.get('edits') or Path.home() / 'Pictures' / 'PhotoSync Edits'); page = self.hub.import_page
        if E_norm(folder) not in map(E_norm, page.folders.get(0, 'end')): page.folders.insert('end', str(folder))
        page.auto.set(True); page.remember()
        def opened(paths):
            for p in paths:
                try:
                    if program: subprocess.Popen([program, str(p)])
                    else: os.startfile(str(p))
                except OSError as exc: self.hub.error(f'Could not open {p.name}: {exc}'); return
            self.app.status.set(f'Opened {len(paths)} original{"s" if len(paths) != 1 else ""} from {folder}. Save your edits in that folder; they upload and stack with the original automatically.')
        self.save_originals(items, folder, opened)

    def open(self):
        if self.focus and self.feed: Preview(self, next((i for i, a in enumerate(self.feed.items) if a and a['id'] == self.focus), 0))

    # Inspector ------------------------------------------------------------------
    def build_inspector(self):
        p = self.inspector; self.thumb = tk.Canvas(p, bg='#0b0c0e', highlightthickness=0, width=300, height=220); self.thumb.pack(fill='x')
        self.title_var = tk.StringVar(value='No photo selected'); ttk.Label(p, textvariable=self.title_var, style='Panel.TLabel', font=(FONT, 11, 'bold'), wraplength=300).pack(anchor='w', pady=(8, 2))
        row = ttk.Frame(p, style='Panel.TFrame'); row.pack(anchor='w', pady=4); self.stars = []
        for n in range(1, 6):
            s = tk.Label(row, text='★', bg=PANEL, fg=MUTED, font=(FONT, 16), cursor='hand2'); s.pack(side='left'); s.bind('<Button-1>', lambda e, n=n: self.inspector_rate(n)); self.stars.append(s)
        self.heart = tk.Label(row, text='♡', bg=PANEL, fg=MUTED, font=(FONT, 16), cursor='hand2'); self.heart.pack(side='left', padx=(12, 0)); self.heart.bind('<Button-1>', lambda e: self.toggle_favorite())
        self.meta = tk.StringVar(); ttk.Label(p, textvariable=self.meta, style='Panel.TLabel', foreground=MUTED, justify='left', wraplength=300, font=(FONT, 9)).pack(anchor='w', fill='x')
        ttk.Label(p, text='DESCRIPTION', style='Panel.TLabel', foreground=MUTED, font=(FONT, 8, 'bold')).pack(anchor='w', pady=(10, 2))
        self.desc = tk.Text(p, height=4, bg=FIELD, fg=FG, insertbackground=FG, relief='flat', wrap='word', font=(FONT, 9), padx=6, pady=4, width=36); self.desc.pack(fill='x'); self.desc.bind('<FocusOut>', lambda e: self.save_description())

    def inspect(self, force=False):
        one = self.focus if len(self.selected) == 1 and self.focus in self.selected else None
        if not force and one == self.inspected: return
        self.inspected = one; self.current_rating = 0; self.thumb.delete('all'); self.desc.delete('1.0', 'end'); self.meta.set('')
        for s in self.stars: s.configure(fg=MUTED)
        if not one:
            self.title_var.set(f'{len(self.selected):,} selected' if self.selected else 'No photo selected'); return
        client = self.hub.client; token = self.inspected
        def work():
            info = client.asset(one)
            try: info['albums'] = [a['albumName'] for a in client.asset_albums(one)]
            except I.ImmichError: info['albums'] = []
            im = ImageOps.exif_transpose(Image.open(io.BytesIO(client.thumbnail(one, 'preview')))).convert('RGB'); im.thumbnail((300, 220)); return info, im
        def done(res):
            if self.inspected != token: return
            info, im = res; ex = info.get('exifInfo') or {}; self.title_var.set(info.get('originalFileName', '')); self.photo = ImageTk.PhotoImage(im, master=self.app); self.thumb.create_image(150, 110, image=self.photo)
            rating = self.current_rating = ex.get('rating') or 0
            for n, s in enumerate(self.stars, 1): s.configure(fg=GOLD if n <= rating else MUTED)
            self.heart.configure(text='♥' if info.get('isFavorite') else '♡', fg=GOLD if info.get('isFavorite') else MUTED)
            lines = [(info.get('localDateTime') or '')[:16].replace('T', '  ')]
            if ex.get('exifImageWidth'): lines.append(f"{ex['exifImageWidth']} × {ex['exifImageHeight']}" + (f"   •   {ex['fileSizeInByte'] / 1e6:.1f} MB" if ex.get('fileSizeInByte') else ''))
            camera = ' '.join(x for x in (ex.get('make'), ex.get('model')) if x)
            if camera: lines.append(camera)
            if ex.get('lensModel'): lines.append(ex['lensModel'])
            shot = [f"f/{ex['fNumber']:g}" if ex.get('fNumber') else '', f"{ex['exposureTime']} s" if ex.get('exposureTime') else '', f"ISO {ex['iso']}" if ex.get('iso') else '', f"{ex['focalLength']:g} mm" if ex.get('focalLength') else '']
            if any(shot): lines.append('   '.join(x for x in shot if x))
            place = ', '.join(x for x in (ex.get('city'), ex.get('state'), ex.get('country')) if x)
            if place: lines.append('📍 ' + place)
            people = [x['name'] for x in info.get('people') or [] if x.get('name')]
            if people: lines.append('People: ' + ', '.join(people))
            if info.get('tags'): lines.append('Tags: ' + ', '.join(t['value'] for t in info['tags']))
            if info['albums']: lines.append('Albums: ' + ', '.join(info['albums']))
            if info.get('stack'): lines.append(f"Stack of {info['stack']['assetCount']}")
            lines.append(info.get('originalPath', '')); self.meta.set('\n'.join(x for x in lines if x)); self.desc.insert('1.0', ex.get('description') or ''); self.desc_saved = ex.get('description') or ''
        self.hub.run(work, done, lambda m: self.meta.set(m), self.hub.thumbs)

    def inspector_rate(self, n):
        if self.inspected: self.rate(0 if n == self.current_rating else n); self.current_rating = 0 if n == self.current_rating else n
        for i, s in enumerate(self.stars, 1): s.configure(fg=GOLD if i <= self.current_rating else MUTED)

    def save_description(self):
        asset = self.inspected; text = self.desc.get('1.0', 'end').strip()
        if not asset or text == getattr(self, 'desc_saved', ''): return
        self.desc_saved = text; client = self.hub.client; self.hub.run(lambda: client.edit(asset, description=text or None), lambda _: self.app.status.set('Description saved.'))

    # Tools ----------------------------------------------------------------------
    def tools_menu(self):
        if not self.hub.need(self.tools_menu): return
        m = tk.Menu(self.app, tearoff=False)
        m.add_command(label='Clean up the library (smart stacking)…', command=lambda: Cleanup(self)); m.add_command(label='Albums from folders…', command=lambda: FolderAlbums(self)); m.add_command(label='Review duplicates…', command=lambda: Duplicates(self))
        m.add_separator(); m.add_command(label='Refresh albums, people and tags', command=lambda: (self.hub.refresh_albums(), self.load_sidebar())); m.add_command(label='Server storage', command=self.storage); self.popup(m)

    def storage(self):
        client = self.hub.client
        def done(s):
            if not s: messagebox.showinfo('Server storage', 'The API key does not allow reading server storage.', parent=self.app); return
            messagebox.showinfo('Server storage', f"Used {s['diskUse']} of {s['diskSize']} ({s['diskUsagePercentage']:.0f}%)\nFree: {s['diskAvailable']}", parent=self.app)
        self.hub.run(client.storage, done)


def E_norm(p): return os.path.normcase(os.path.abspath(str(p))).casefold()


# ------------------------------------------------------------------- dialogs
class ToolWindow(tk.Toplevel):
    """A window that reads the whole library in the background, then shows a plan to apply."""
    def __init__(self, page, title, intro):
        super().__init__(page.app); self.page = page; self.hub = page.hub; self.client = page.hub.client; self.cancel = threading.Event(); self.title(title); self.geometry('900x620'); self.configure(bg=BG); self.transient(page.app)
        f = ttk.Frame(self, padding=16); f.pack(fill='both', expand=True); self.body = f
        ttk.Label(f, text=title, style='Heading.TLabel').pack(anchor='w'); note = ttk.Label(f, text=intro, style='Muted.TLabel', wraplength=860, justify='left'); note.pack(anchor='w', pady=(4, 8))
        self.options = ttk.Frame(f); self.options.pack(fill='x')
        ttk.Style(self).configure('Plan.Treeview', rowheight=24); self.table = ttk.Treeview(f, show='headings', style='Plan.Treeview'); sb = ttk.Scrollbar(f, orient='vertical', command=self.table.yview); self.table.configure(yscrollcommand=sb.set)
        bottom = ttk.Frame(f); bottom.pack(side='bottom', fill='x', pady=(8, 0)); self.state = tk.StringVar(); ttk.Label(bottom, textvariable=self.state, style='Muted.TLabel').pack(side='left', fill='x', expand=True); self.bar = ttk.Progressbar(bottom, length=200); self.bar.pack(side='left', padx=8)
        self.apply = page.app.button(bottom, 'Apply', self.run_apply, 'Accent.TButton', side='right'); self.apply.state(['disabled']); page.app.button(bottom, 'Close', self.destroy, side='right').configure(width=8)
        sb.pack(side='right', fill='y'); self.table.pack(fill='both', expand=True); self.protocol('WM_DELETE_WINDOW', self.destroy); self.assets = None

    def destroy(self): self.cancel.set(); super().destroy()

    def note(self, text, n=0, total=0):
        if self.winfo_exists(): self.state.set(text); self.bar.configure(maximum=max(1, total), value=n)

    def read_library(self, then, filters=None, extra=None):
        def progress(n, total): self.hub.queue.put((lambda a: self.note(f'Reading your library: {a[0]:,} of {a[1]:,}', *a), (n, total)))
        def work():
            assets = self.client.everything(filters, progress, self.cancel.is_set); return assets, (extra() if extra else None)
        self.note('Reading your library…'); self.hub.run(work, lambda r: self.winfo_exists() and then(*r), lambda m: self.winfo_exists() and self.note(m))

    def columns(self, spec):
        self.table.configure(columns=[c for c, _, _ in spec])
        for c, text, w in spec: self.table.heading(c, text=text); self.table.column(c, width=w, stretch=c == spec[0][0])

    def run_apply(self): pass

    def run_jobs(self, label, jobs, done_text, workers=6):
        """Run callables side by side with a progress bar, speed and time left. Closing the window stops it."""
        self.apply.state(['disabled']); total = len(jobs); began = time.monotonic()
        def work():
            errors = []; finished = 0; last = 0
            with ThreadPoolExecutor(workers) as pool:
                futures = [pool.submit(lambda job=job: None if self.cancel.is_set() else job()) for job in jobs]
                for f in futures:
                    try: f.result()
                    except I.ImmichError as exc: errors.append(str(exc))
                    finished += 1; now = time.monotonic()
                    if now - last > .2 or finished == total:
                        last = now; rate = finished / max(.001, now - began); left = (total - finished) / max(rate, .001)
                        self.hub.queue.put((lambda a: self.note(f'{label} {a[0]:,} of {a[1]:,}  •  {a[2]:.0f} per second  •  about {a[3]:.0f} s left', a[0], a[1]), (finished, total, rate, left)))
            return errors
        def done(errors):
            stopped = self.cancel.is_set(); msg = ('Stopped. ' if stopped else '') + done_text + (f' {len(errors)} failed: {errors[0]}' if errors else '')
            if self.winfo_exists(): self.note(msg, total, total)
            self.page.app.status.set(msg); self.page.stale = True; self.hub.refresh_albums()
        self.hub.run(work, done)


class Cleanup(ToolWindow):
    """Scan the library, compare the pictures themselves, review the groups, and stack the chosen ones."""
    def __init__(self, page):
        super().__init__(page, 'Clean up the library', 'Compares what the photos actually show, using a fingerprint of each picture, and finds two kinds of groups. '
                         'Same picture: one frame saved several ways, such as RAW + JPEG, an edited export, or a copy. File names and capture times only suggest candidates; the pictures must match. '
                         'Similar shots: different frames from one camera, taken moments apart, that look alike, such as a burst. These are separate photos, so they are not ticked until you choose. '
                         'The cover is an edit, then the highest rated, a favorite, then the largest JPEG. Nothing is deleted, and Unstack undoes any stack.')
        self.geometry('1180x800'); self.find_similar = tk.BooleanVar(value=True); self.gap = tk.DoubleVar(value=2); self.sim = tk.StringVar(value='Strict'); self.plan = []; self.on = set(); self.stack_of = {}; self.thumbs = []; self.prints = None
        o = self.options; app = page.app
        ttk.Checkbutton(o, text='Also find similar shots taken within', variable=self.find_similar, command=self.scan).pack(side='left'); ttk.Spinbox(o, from_=.5, to=10, increment=.5, textvariable=self.gap, width=4, command=self.rescan).pack(side='left', padx=4); ttk.Label(o, text='seconds, match').pack(side='left')
        box = ttk.Combobox(o, textvariable=self.sim, values=list(S.SIMILAR), state='readonly', width=8); box.pack(side='left', padx=4); box.bind('<<ComboboxSelected>>', lambda e: self.scan())
        app.button(o, 'Untick all', lambda: self.tick(None), side='right'); app.button(o, 'Tick similar too', lambda: self.tick('all'), side='right'); app.button(o, 'Tick same pictures', lambda: self.tick('Same picture'), side='right')
        self.strip = tk.Canvas(self.body, bg=PANEL, height=158, highlightthickness=0); self.strip.pack(side='bottom', fill='x', pady=(8, 0), before=self.table)
        self.columns([('use', '✓', 36), ('kind', 'Group', 120), ('cover', 'Cover', 230), ('count', 'Photos', 60), ('taken', 'Taken', 130), ('files', 'Files', 520)]); self.table.column('use', stretch=False, anchor='center'); self.table.column('files', stretch=True)
        self.table.tag_configure('similar', foreground=MUTED)
        self.table.bind('<Button-1>', self.toggle); self.table.bind('<<TreeviewSelect>>', lambda e: self.preview()); self.table.bind('<space>', lambda e: self.toggle(None))
        self.read_library(self.loaded, {'withExif': True}, self.client.stacks)

    def loaded(self, assets, stacks):
        self.stack_of = {a['id']: s['id'] for s in stacks for a in s['assets']}; known = {a['id'] for a in assets}
        assets += [a for s in stacks for a in s['assets'] if a['id'] not in known]; self.assets = assets; self.by_id = {a['id']: a for a in assets}; self.fingerprint()

    def gap_value(self):
        try: return max(.1, float(self.gap.get()))
        except (tk.TclError, ValueError): return 2.0

    def rescan(self):
        # A longer window can bring in photos that have no fingerprint yet.
        if self.assets is not None and not S.candidates(self.assets, self.gap_value()) <= set(self.prints or {}): self.fingerprint()
        else: self.scan()

    def fingerprint(self):
        """Fingerprint every candidate photo, reusing the cache for files that have not changed."""
        ledger = self.hub.ledger; client = self.client; want = [self.by_id[i] for i in S.candidates(self.assets, max(self.gap_value(), 2.0))]; began = time.monotonic()
        def work():
            prints = ledger.prints(want); todo = [a for a in want if a['id'] not in prints]; total = len(todo); done = [0]; lock = threading.Lock(); rows = []
            def one(a):
                if self.cancel.is_set(): return
                try: p = S.fingerprint(client.thumbnail(a['id']))
                except (I.ImmichError, OSError, ValueError): p = None  # Offline or missing preview.
                with lock:
                    done[0] += 1
                    if p: prints[a['id']] = p; rows.append((a['id'], a.get('checksum'), *p))
                    if len(rows) >= 500: ledger.save_prints(rows); rows.clear()
                    n = done[0]
                if n % 25 == 0 or n == total:
                    rate = n / max(.001, time.monotonic() - began); self.hub.queue.put((lambda a: self.note(f'Comparing pictures: {a[0]:,} of {a[1]:,}  •  {a[2]:.0f} per second  •  about {a[3] / 60:.0f} min left  (saved, so the next scan is quick)', a[0], a[1]), (n, total, rate, (total - n) / max(rate, .1))))
            with ThreadPoolExecutor(16) as pool: list(pool.map(one, todo))
            ledger.save_prints(rows); return prints
        self.note(f'Comparing {len(want):,} candidate photos…')
        self.hub.run(work, lambda prints: self.winfo_exists() and self.got(prints), lambda m: self.winfo_exists() and self.note(m))

    def got(self, prints):
        if self.cancel.is_set(): return
        self.prints = prints; self.scan()

    def scan(self):
        if self.prints is None: return
        self.plan = S.visual_plan(self.assets, self.prints, self.stack_of, self.gap_value(), S.SIMILAR[self.sim.get()], self.find_similar.get())
        self.on = {n for n, g in enumerate(self.plan) if g[0] == 'Same picture'}; self.table.delete(*self.table.get_children())
        for n, (kind, ids, parts) in enumerate(self.plan[:25000]):
            a = self.by_id[ids[0]]; files = ', '.join(self.by_id[i]['originalFileName'] for i in ids[:12]) + (' …' if len(ids) > 12 else '')
            self.table.insert('', 'end', iid=str(n), values=('✓' if n in self.on else '', kind, a['originalFileName'], len(ids), (a.get('localDateTime') or '')[:16].replace('T', ' '), files), tags=('similar',) if kind != 'Same picture' else ())
        self.count()

    def stacks_to_make(self):
        """Ticked similar groups stack as a whole; same-picture groups inside unticked ones stack alone."""
        out = []; covered = set()
        for n, (kind, ids, parts) in enumerate(self.plan):
            if kind == 'Similar shots' and n in self.on: out.append(ids); covered.update(ids)
        for n, (kind, ids, parts) in enumerate(self.plan):
            if kind == 'Same picture' and n in self.on and not covered & set(ids): out.append(ids)
        return out

    def count(self):
        same = sum(1 for g in self.plan if g[0] == 'Same picture'); todo = self.stacks_to_make()
        self.note(f'{same:,} same-picture groups and {len(self.plan) - same:,} similar-shot groups. {len(todo):,} stacks ticked, covering {sum(map(len, todo)):,} photos.' + (' The list shows the first 25,000.' if len(self.plan) > 25000 else ''))
        self.apply.configure(text=f'Stack {len(todo):,} groups'); self.apply.state(['!disabled'] if todo else ['disabled'])

    def tick(self, which):
        self.on = set() if which is None else {n for n, g in enumerate(self.plan) if which == 'all' or g[0] == which}
        for iid in self.table.get_children(): self.table.set(iid, 'use', '✓' if int(iid) in self.on else '')
        self.count()

    def toggle(self, e):
        if e is not None and self.table.identify_column(e.x) != '#1': return
        rows = [self.table.identify_row(e.y)] if e is not None else self.table.selection()
        for iid in filter(None, rows):
            n = int(iid); self.on ^= {n}; self.table.set(iid, 'use', '✓' if n in self.on else '')
        self.count()

    def preview(self):
        sel = self.table.selection()
        if not sel: return
        ids = self.plan[int(sel[0])][1][:8]; self.thumbs = [None] * len(ids); token = sel[0]; self.draw_strip(ids)
        for n, asset in enumerate(ids):
            def load(asset=asset): im = ImageOps.exif_transpose(Image.open(io.BytesIO(self.client.thumbnail(asset)))).convert('RGB'); im.thumbnail((130, 130)); return im
            def done(im, n=n):
                if self.winfo_exists() and self.table.selection() and self.table.selection()[0] == token: self.thumbs[n] = ImageTk.PhotoImage(im, master=self); self.draw_strip(ids)
            self.hub.run(load, done, lambda m: None, self.hub.thumbs)

    def draw_strip(self, ids):
        c = self.strip; c.delete('all'); first = self.prints.get(ids[0]) if self.prints else None
        for n, asset in enumerate(ids):
            x = 8 + n * 142; a = self.by_id[asset]
            if self.thumbs[n]: c.create_image(x + 67, 70, image=self.thumbs[n])
            match = '' if n == 0 or not first or asset not in self.prints else f'   {100 - S.bits(first[0], self.prints[asset][0]) * 100 // 63}% match'
            c.create_text(x + 67, 148, text=('COVER  ' if n == 0 else '') + a['originalFileName'] + match, fill=ACC if n == 0 else MUTED, font=(FONT, 8), width=136)

    def run_apply(self):
        todo = self.stacks_to_make()
        if todo and messagebox.askyesno('Stack', f'Stack {len(todo):,} groups ({sum(map(len, todo)):,} photos) in Immich?\n\nThis runs several at a time. You can unstack any of them later.', parent=self):
            self.run_jobs('Stacking', [lambda ids=ids: self.client.stack(ids) for ids in todo], f'Stacked {len(todo):,} groups.')


class FolderAlbums(ToolWindow):
    def __init__(self, page):
        super().__init__(page, 'Albums from folders', 'Creates an album for each folder in your library, named after the folder, and adds its photos. Existing albums with the same name are reused, '
                         'so running this again only adds new photos. Use it for external libraries or uploads that kept their folder structure.')
        self.levels = tk.StringVar(value='Last folder'); self.skip = tk.StringVar(value='DCIM, 100MSDCF, Camera, Pictures, Photos, JPG, JPEG, RAW, ARW, CR2, CR3, NEF, DNG, Edited, Edits, Export, Exports'); self.sep = tk.StringVar(value=' / '); self.min = tk.IntVar(value=2); self.albums = {}
        o = self.options; ttk.Label(o, text='Album name').pack(side='left'); box = ttk.Combobox(o, textvariable=self.levels, values=['Last folder', 'Last 2 folders', 'Last 3 folders', 'Whole path'], state='readonly', width=14); box.pack(side='left', padx=6); box.bind('<<ComboboxSelected>>', lambda e: self.refresh())
        ttk.Label(o, text='Ignore folders').pack(side='left', padx=(10, 0)); e = ttk.Entry(o, textvariable=self.skip, width=32); e.pack(side='left', padx=6); e.bind('<Return>', lambda e: self.refresh())
        ttk.Label(o, text='At least').pack(side='left', padx=(10, 0)); s = ttk.Spinbox(o, from_=1, to=50, textvariable=self.min, width=4, command=self.refresh); s.pack(side='left', padx=4); ttk.Label(o, text='photos').pack(side='left')
        self.columns([('album', 'Album', 380), ('count', 'Photos', 80), ('state', '', 140)]); self.read_library(self.loaded, {'withDeleted': False})

    def loaded(self, assets, _): self.assets = assets; self.refresh()

    def refresh(self):
        if self.assets is None: return
        levels = {'Last folder': 1, 'Last 2 folders': 2, 'Last 3 folders': 3}.get(self.levels.get(), 0)
        self.albums = {k: v for k, v in S.folder_albums(self.assets, levels, self.sep.get(), [s.strip() for s in self.skip.get().split(',') if s.strip()]).items() if len(v) >= max(1, int(self.min.get() or 1))}
        have = {a['albumName'].casefold() for a in self.hub.albums}; self.table.delete(*self.table.get_children())
        for name in sorted(self.albums, key=str.casefold): self.table.insert('', 'end', values=(name, len(self.albums[name]), 'add to existing' if name.casefold() in have else 'new album'))
        new = sum(1 for n in self.albums if n.casefold() not in have); self.note(f'{len(self.albums):,} albums: {new:,} new, {len(self.albums) - new:,} existing.')
        self.apply.configure(text='Create and fill albums'); self.apply.state(['!disabled'] if self.albums else ['disabled'])

    def run_apply(self):
        if not messagebox.askyesno('Albums from folders', f'Create or update {len(self.albums):,} albums in Immich?', parent=self): return
        existing = {a['albumName'].casefold(): a['id'] for a in self.hub.albums}
        def job(name, ids):
            album = existing.get(name.casefold()) or self.client.create_album(name)['id']; self.client.add_to_album(album, ids)
        self.run_jobs('Album', [lambda n=n, ids=ids: job(n, ids) for n, ids in self.albums.items()], f'Updated {len(self.albums):,} albums.')


class Duplicates(tk.Toplevel):
    """Step through Immich's duplicate groups and keep, stack or dismiss each."""
    def __init__(self, page):
        super().__init__(page.app); self.page = page; self.hub = page.hub; self.client = page.hub.client; self.groups = []; self.index = 0; self.keep = set(); self.images = []; self.title('Review duplicates'); self.geometry('1180x700'); self.configure(bg=BG)
        f = ttk.Frame(self, padding=14); f.pack(fill='both', expand=True); self.head = tk.StringVar(value='Loading duplicates…'); ttk.Label(f, textvariable=self.head, style='Heading.TLabel').pack(anchor='w')
        ttk.Label(f, text='Immich found these as visually identical. Click photos to choose what to keep (highlighted). Trashed photos can be restored from Trash.', style='Muted.TLabel').pack(anchor='w', pady=(2, 8))
        self.canvas = tk.Canvas(f, bg=BG, highlightthickness=0); self.canvas.pack(fill='both', expand=True); self.canvas.bind('<Button-1>', self.click); self.canvas.bind('<Configure>', lambda e: self.draw())
        bar = ttk.Frame(f); bar.pack(fill='x', pady=(8, 0)); b = page.app.button
        b(bar, '‹ Previous', lambda: self.go(-1)); b(bar, 'Next ›', lambda: self.go(1)); b(bar, 'Keep selected, trash the rest', self.resolve, 'Accent.TButton'); b(bar, 'Stack them', self.stack); b(bar, 'Not duplicates', self.dismiss)
        b(bar, "Apply Immich's suggestion to all…", self.resolve_all, 'Danger.TButton', side='right')
        for k, fn in (('<Left>', lambda: self.go(-1)), ('<Right>', lambda: self.go(1)), ('<Return>', self.resolve), ('s', self.stack), ('n', self.dismiss)): self.bind(k, lambda e, fn=fn: fn())
        self.hub.run(self.client.duplicates, self.loaded, lambda m: self.winfo_exists() and self.head.set(m))

    def loaded(self, groups):
        if not self.winfo_exists(): return
        self.groups = [g for g in groups if len(g['assets']) > 1]; self.index = 0; self.show()

    def show(self):
        if not self.groups: self.head.set('No duplicates left. 🎉'); self.canvas.delete('all'); return
        self.index = max(0, min(self.index, len(self.groups) - 1)); g = self.groups[self.index]; self.keep = set(g.get('suggestedKeepAssetIds') or [g['assets'][0]['id']]); self.images = [None] * len(g['assets'])
        self.head.set(f'Duplicate group {self.index + 1:,} of {len(self.groups):,}'); self.draw(); token = id(g)
        for n, a in enumerate(g['assets']):
            def load(a=a): im = ImageOps.exif_transpose(Image.open(io.BytesIO(self.client.thumbnail(a['id'], 'preview')))).convert('RGB'); im.thumbnail((360, 300)); return im
            def done(im, n=n):
                if self.winfo_exists() and self.groups and id(self.groups[self.index]) == token: self.images[n] = ImageTk.PhotoImage(im, master=self); self.draw()
            self.hub.run(load, done, lambda m: None, self.hub.thumbs)

    def draw(self):
        c = self.canvas; c.delete('all')
        if not self.groups: return
        g = self.groups[self.index]; n = len(g['assets']); w = max(200, min(380, c.winfo_width() // max(1, n)))
        for i, a in enumerate(g['assets']):
            x = i * w; ex = a.get('exifInfo') or {}; on = a['id'] in self.keep
            c.create_rectangle(x + 4, 4, x + w - 4, 470, fill=BLUE if on else PANEL, outline=ACC if on else PANEL, width=3)
            if self.images[i]: c.create_image(x + w // 2, 160, image=self.images[i])
            info = [a.get('originalFileName', ''), f"{ex.get('exifImageWidth') or '?'} × {ex.get('exifImageHeight') or '?'}   {(ex.get('fileSizeInByte') or 0) / 1e6:.1f} MB", (a.get('localDateTime') or '')[:16].replace('T', ' '), a.get('originalPath', ''), 'KEEP' if on else 'trash']
            c.create_text(x + 14, 330, text='\n'.join(info), anchor='nw', fill=FG if on else MUTED, width=w - 28, font=(FONT, 9))

    def click(self, e):
        if not self.groups: return
        g = self.groups[self.index]; w = max(200, min(380, self.canvas.winfo_width() // len(g['assets']))); i = int(e.x // w)
        if i < len(g['assets']): self.keep ^= {g['assets'][i]['id']}; self.draw()

    def go(self, d): self.index += d; self.show()

    def finish(self, fn, label):
        g = self.groups[self.index]
        def done(_):
            if self.winfo_exists(): self.groups.pop(self.index); self.show(); self.page.stale = True
            self.page.app.status.set(label)
        self.hub.run(lambda: fn(g), done)

    def resolve(self):
        if not self.groups or not self.keep: return
        keep = list(self.keep); self.finish(lambda g: self.client.resolve_duplicates([{'duplicateId': g['duplicateId'], 'keepAssetIds': keep, 'trashAssetIds': [a['id'] for a in g['assets'] if a['id'] not in self.keep]}]), 'Duplicate resolved.')

    def dismiss(self):
        if self.groups: self.finish(lambda g: self.client.resolve_duplicates([{'duplicateId': g['duplicateId'], 'keepAssetIds': [a['id'] for a in g['assets']], 'trashAssetIds': []}]), 'Marked as not duplicates.')

    def stack(self):
        if not self.groups: return
        def fn(g):
            order = sorted(g['assets'], key=lambda a: (a['id'] not in self.keep, S.rank(a['originalFileName']))); self.client.stack([a['id'] for a in order])
            self.client.resolve_duplicates([{'duplicateId': g['duplicateId'], 'keepAssetIds': [a['id'] for a in g['assets']], 'trashAssetIds': []}])
        self.finish(fn, 'Stacked.')

    def resolve_all(self):
        groups = [g for g in self.groups if g.get('suggestedKeepAssetIds')]
        if not groups: return
        trash = sum(len(g['assets']) - len(g['suggestedKeepAssetIds']) for g in groups)
        if not messagebox.askyesno('Resolve all duplicates', f"Keep Immich's suggested photo in all {len(groups):,} groups and move {trash:,} others to the trash?\n\nImmich suggests the largest, most detailed file. You can restore from Trash until it is emptied.", parent=self): return
        body = [{'duplicateId': g['duplicateId'], 'keepAssetIds': g['suggestedKeepAssetIds'], 'trashAssetIds': [a['id'] for a in g['assets'] if a['id'] not in g['suggestedKeepAssetIds']]} for g in groups]
        def done(_):
            if self.winfo_exists(): self.groups = [g for g in self.groups if not g.get('suggestedKeepAssetIds')]; self.show()
            self.page.app.status.set(f'Resolved {len(groups):,} duplicate groups.'); self.page.stale = True
        self.hub.run(lambda: self.client.resolve_duplicates(body), done)


class Preview(tk.Toplevel):
    def __init__(self, page, index):
        super().__init__(page.app); self.page = page; self.index = index; self.image = None; self.token = 0; self.configure(bg='#0b0c0e'); self.geometry('1280x860'); self.canvas = tk.Canvas(self, bg='#0b0c0e', highlightthickness=0); self.canvas.pack(fill='both', expand=True)
        for k, fn in (('<Escape>', self.destroy), ('<Left>', lambda: self.move(-1)), ('<Right>', lambda: self.move(1)), ('f', page.toggle_favorite)): self.bind(k, lambda e, fn=fn: fn())
        for n in range(6): self.bind(str(n), lambda e, n=n: page.rate(n))
        self.canvas.bind('<Configure>', lambda e: self.draw()); self.focus_set(); self.move(0)

    def move(self, d):
        items = self.page.feed.items if self.page.feed else []
        j = self.index + d
        while 0 <= j < len(items) and items[j] is None: j += d
        if not 0 <= j < len(items): return
        self.index = j; a = items[j]; self.page.selected = {a['id']}; self.page.focus = a['id']; self.page.anchor = j; self.page.draw(); self.page.inspect()
        self.title('Preview' + ('   •   video: open in browser to play' if a.get('type') == 'VIDEO' else '')); self.token += 1; token = self.token; client = self.page.hub.client; self.image = None; self.draw('Loading…')
        def done(im):
            if token == self.token and self.winfo_exists(): self.image = im; self.draw()
        self.page.hub.run(lambda: ImageOps.exif_transpose(Image.open(io.BytesIO(client.thumbnail(a['id'], 'preview')))).convert('RGB'), done, lambda m: token == self.token and self.winfo_exists() and self.draw(m), self.page.hub.thumbs)

    def draw(self, text=''):
        c = self.canvas; c.delete('all'); w, h = max(1, c.winfo_width()), max(1, c.winfo_height())
        if self.image: im = self.image.copy(); im.thumbnail((w, h), Image.LANCZOS); self.photo = ImageTk.PhotoImage(im, master=self); c.create_image(w // 2, h // 2, image=self.photo)
        elif text: c.create_text(w // 2, h // 2, text=text, fill=MUTED, width=w - 40)
