"""Duplicate review: a queue of cards, each comparing two or more copies of one picture side by side."""
from __future__ import annotations
import loading
import io, threading, time
import tkinter as tk
from pathlib import PurePosixPath
from tkinter import ttk, filedialog, messagebox
from PIL import Image, ImageTk, ImageOps, ImageChops
import immich_api as I
import stacking as S
from theme import BG, PANEL, FIELD, FG, MUTED, ACC, BLUE, GOLD, FONT

BANNER = '#6d4fd8'
KINDS = ['Copies and Immich duplicates', 'Different file types (RAW + JPEG)', 'Everything']


def item_key(ids): return '|'.join(sorted(ids))


def kind_of(name):
    ext = PurePosixPath(name).suffix.casefold()
    return 'raw' if ext in S.E.RAW else 'jpeg' if ext in S.E.JPEG else ext


def find_reviews(client, ledger, cancel=lambda: False, note=lambda text, n=0, total=0: None):
    """Review items: Immich's own duplicate groups plus same-picture copies found by fingerprints.

    Returns [{'key', 'source', 'duplicateId', 'assets', 'types'}]; 'types' is 'same' when at least
    two files share a type (true copies) and 'mixed' for one frame saved as different types.
    """
    out = []; seen = set(); dismissed = ledger.dismissed(); note("reading Immich's duplicate list")
    for g in client.duplicates():
        assets = g['assets']
        if len(assets) < 2: continue
        key = item_key(a['id'] for a in assets); seen.update(a['id'] for a in assets)
        out.append({'key': key, 'source': 'Immich duplicate', 'duplicateId': g['duplicateId'], 'assets': assets, 'suggested': set(g.get('suggestedKeepAssetIds') or []), 'types': 'same'})
    if cancel(): return out
    library = client.everything({'withExif': True}, lambda n, total: note(f'reading library {n:,} of {total:,}', n, total), cancel); note('comparing pictures'); stacks = client.stacks(); stack_of = {a['id']: s['id'] for s in stacks for a in s['assets']}
    want = S.candidates(library); prints = ledger.prints([a for a in library if a['id'] in want]); by_id = {a['id']: a for a in library}
    for kind, ids, _ in S.visual_plan(library, prints, stack_of, find_similar=False):
        key = item_key(ids)
        if key in dismissed or seen & set(ids): continue
        names = [by_id[i]['originalFileName'] for i in ids]; kinds = [kind_of(n) for n in names]
        out.append({'key': key, 'source': 'Same picture', 'duplicateId': None, 'assets': [by_id[i] for i in ids], 'suggested': set(), 'types': 'same' if len(set(kinds)) < len(kinds) else 'mixed'})
    for item in out:
        if not item['suggested']: item['suggested'] = {best(item['assets'])['id']}
    return out


PROGRESS = None  # A queue the parent hands to the child process for progress messages.


def init_progress(q):
    global PROGRESS; PROGRESS = q


KEEP = ('id', 'originalFileName', 'localDateTime', 'originalMimeType', 'createdAt', 'originalPath', 'isFavorite', 'checksum')
EXIF = ('exifImageWidth', 'exifImageHeight', 'fileSizeInByte', 'make', 'model', 'rating')


def scan_in_process(url, key, base):
    """Entry point for a child process: the check is heavy Python work that would make the window stutter."""
    client = I.Client(url, key).connect(); ledger = I.Ledger(base)
    def note(text, n=0, total=0):
        if PROGRESS is not None:
            try: PROGRESS.put_nowait((text, n, total))
            except Exception: pass
    try: items = find_reviews(client, ledger, note=note)
    finally: ledger.close()
    for item in items:  # Send back only what the cards show, to keep the transfer small.
        item['assets'] = [{**{k: a.get(k) for k in KEEP}, 'exifInfo': {k: (a.get('exifInfo') or {}).get(k) for k in EXIF}} for a in item['assets']]
    return items


def best(assets):
    """The copy to keep: most pixels, then a RAW, then the biggest file, then rated or favorite."""
    def score(a):
        ex = a.get('exifInfo') or {}
        return ((ex.get('exifImageWidth') or 0) * (ex.get('exifImageHeight') or 0), kind_of(a.get('originalFileName', '')) == 'raw', ex.get('fileSizeInByte') or 0, ex.get('rating') or 0, a.get('isFavorite', False))
    return max(assets, key=score)


def describe(a):
    ex = a.get('exifInfo') or {}; w, h = ex.get('exifImageWidth'), ex.get('exifImageHeight')
    return [('Name', a.get('originalFileName', '')), ('Taken', (a.get('localDateTime') or '')[:19].replace('T', '  ')), ('Size', f"{(ex.get('fileSizeInByte') or 0) / 1e6:.2f} MB"),
            ('Pixels', f'{w} × {h}  ({w * h / 1e6:.1f} MP)' if w and h else '?'), ('Type', a.get('originalMimeType') or kind_of(a.get('originalFileName', '')).upper()),
            ('Camera', ' '.join(x for x in (ex.get('make'), ex.get('model')) if x) or '—'), ('Rating', '★' * (ex.get('rating') or 0) + ('  ♥' if a.get('isFavorite') else '') or '—'),
            ('Uploaded', (a.get('createdAt') or '')[:10]), ('Location', a.get('originalPath', ''))]


class ReviewCenter(tk.Toplevel):
    def __init__(self, hub, items):
        super().__init__(hub.app); self.hub = hub; self.client = hub.client; self.all = items; self.kind = tk.StringVar(value=KINDS[0]); self.index = 0; self.images = {}; self.marked = set()
        self.title('Review duplicates'); self.geometry('1320x860'); self.configure(bg=BG); self.state('zoomed') if hub.app.state() == 'zoomed' else None
        top = ttk.Frame(self, padding=(16, 12, 16, 4)); top.pack(fill='x'); self.head = tk.StringVar(); ttk.Label(top, textvariable=self.head, style='Heading.TLabel').pack(side='left')
        box = ttk.Combobox(top, textvariable=self.kind, values=KINDS, state='readonly', width=32); box.pack(side='right'); box.bind('<<ComboboxSelected>>', lambda e: self.filter()); ttk.Label(top, text='Show', style='Muted.TLabel').pack(side='right', padx=6)
        ttk.Label(self, text='Click a photo to view it full screen and compare. Keys: ← → move between cards, S skip, K keep all, T stack, 1-4 keep only that photo.', style='Muted.TLabel', padding=(16, 0)).pack(anchor='w')
        self.cards = ttk.Frame(self, padding=16); self.cards.pack(fill='both', expand=True)
        bar = ttk.Frame(self, padding=(16, 4, 16, 14)); bar.pack(fill='x'); b = hub.app.button
        b(bar, '‹', lambda: self.go(-1)); b(bar, '›', lambda: self.go(1)); b(bar, 'Skip for now', lambda: self.go(1)); b(bar, 'Keep all, not duplicates', self.keep_all); b(bar, 'Stack them', self.stack)
        b(bar, 'Trash marked', self.trash_marked, 'Danger.TButton'); self.note = tk.StringVar(); ttk.Label(bar, textvariable=self.note, style='Muted.TLabel').pack(side='left', padx=12)
        b(bar, "Apply suggestion to all shown…", self.apply_all, side='right')
        for k, fn in (('<Left>', lambda: self.go(-1)), ('<Right>', lambda: self.go(1)), ('s', lambda: self.go(1)), ('k', self.keep_all), ('t', self.stack), ('<Escape>', self.destroy)): self.bind(k, lambda e, fn=fn: fn())
        for n in range(4): self.bind(str(n + 1), lambda e, n=n: self.keep_only(n))
        self.loading = loading.Overlay(self.cards)
        if items is None: self.all = []; self.items = []; self.loading.show('Looking for duplicates across your library…\nThis runs in the background, so you can keep using the app.'); self.head.set('Looking for duplicates…')
        else: self.filter()
        self.focus_set()

    def fill(self, items):
        if not self.winfo_exists(): return
        self.loading.hide(); self.all = items; self.filter()

    # Queue -------------------------------------------------------------------
    def filter(self):
        k = KINDS.index(self.kind.get()); self.items = [i for i in self.all if k == 2 or (k == 0) == (i['types'] == 'same')]; self.index = 0; self.show()

    @property
    def item(self): return self.items[self.index] if self.items else None

    def go(self, d):
        if self.items: self.index = (self.index + d) % len(self.items); self.show()

    def done(self, item, message):
        """Drop a finished card and move on."""
        for lst in (self.all, self.items):
            if item in lst: lst.remove(item)
        self.index = min(self.index, max(0, len(self.items) - 1)); self.note.set(message); self.hub.reviews_changed(len(self.all)); self.hub.library.stale = True; self.show()

    def show(self):
        for w in self.cards.winfo_children():
            if w is not getattr(self.loading, 'frame', None): w.destroy()
        self.marked = set(); item = self.item
        self.head.set(f'{len(self.items):,} to review' + (f'   •   card {self.index + 1:,}' if item else '') if self.items else 'All done. Nothing left to review.')
        if not item: return
        assets = item['assets'][:4]; keep = item['suggested']
        for n, a in enumerate(assets):
            col = ttk.Frame(self.cards, style='Panel.TFrame', padding=10); col.grid(row=0, column=n, sticky='nsew', padx=6); self.cards.columnconfigure(n, weight=1, uniform='c'); self.cards.rowconfigure(0, weight=1)
            tag = f'{n + 1}  •  ' + ('SUGGESTED KEEP' if a['id'] in keep else item['source'].upper())
            ttk.Label(col, text=tag, style='Panel.TLabel', foreground=ACC if a['id'] in keep else MUTED, font=(FONT, 9, 'bold')).pack(anchor='w')
            c = tk.Canvas(col, bg='#0b0c0e', highlightthickness=0, height=360, cursor='hand2'); c.create_text(10, 10, text='Loading…', fill=MUTED, anchor='nw'); c.pack(fill='x', pady=6); c.bind('<Button-1>', lambda e, n=n: FullView(self, assets, n)); c.bind('<Configure>', lambda e, c=c, a=a: self.paint(c, a))
            rows = describe(a); others = [describe(x) for x in assets if x is not a]
            grid = ttk.Frame(col, style='Panel.TFrame'); grid.pack(fill='x')
            for r, (label, value) in enumerate(rows):
                differs = any(o[r][1] != value for o in others)
                ttk.Label(grid, text=label, style='Panel.TLabel', foreground=MUTED, font=(FONT, 9)).grid(row=r, column=0, sticky='nw', padx=(0, 8))
                ttk.Label(grid, text=value, style='Panel.TLabel', foreground=GOLD if differs else FG, font=(FONT, 9), wraplength=260, justify='left').grid(row=r, column=1, sticky='w')
            acts = ttk.Frame(col, style='Panel.TFrame'); acts.pack(fill='x', pady=(10, 0)); b = self.hub.app.button
            b(acts, 'Keep only this', lambda n=n: self.keep_only(n), 'Accent.TButton'); mark = b(acts, 'Mark for trash', lambda n=n: None, 'Danger.TButton'); mark.configure(command=lambda n=n, m=mark: self.toggle_mark(n, m))
            more = b(acts, 'More ▾', lambda: None); more.configure(command=lambda a=a, w=more: self.more(a, w))
            self.load(a, c)
        if len(item['assets']) > 4: ttk.Label(self.cards, text=f"+{len(item['assets']) - 4} more copies in this group", style='Muted.TLabel').grid(row=1, column=0, sticky='w')

    def load(self, a, canvas):
        if a['id'] in self.images: self.paint(canvas, a); return
        client = self.client
        def work(): im = ImageOps.exif_transpose(Image.open(io.BytesIO(client.thumbnail(a['id'], 'preview')))).convert('RGB'); return im
        def done(im):
            self.images[a['id']] = im
            if canvas.winfo_exists(): self.paint(canvas, a)
        self.hub.run(work, done, lambda m: canvas.winfo_exists() and canvas.create_text(10, 10, text=m, fill=MUTED, anchor='nw'), self.hub.thumbs)

    def paint(self, canvas, a):
        im = self.images.get(a['id'])
        if not im or not canvas.winfo_exists(): return
        w, h = max(50, canvas.winfo_width()), max(50, canvas.winfo_height()); copy = im.copy(); copy.thumbnail((w, h)); canvas.photo = ImageTk.PhotoImage(copy, master=self); canvas.delete('all'); canvas.create_image(w // 2, h // 2, image=canvas.photo)

    def toggle_mark(self, n, button):
        a = self.item['assets'][n]; self.marked ^= {a['id']}; button.configure(text='Marked ✓' if a['id'] in self.marked else 'Mark for trash')

    def more(self, a, widget):
        m = tk.Menu(self, tearoff=False)
        m.add_command(label='Add to album…', command=lambda: self.to_album(a)); m.add_command(label='Save original to a folder on this PC…', command=lambda: self.save(a)); m.add_command(label='Open in browser', command=lambda: __import__('webbrowser').open(f'{self.client.url}/photos/{a["id"]}'))
        m.tk_popup(widget.winfo_rootx(), widget.winfo_rooty() + widget.winfo_height())

    # Actions -----------------------------------------------------------------
    def run(self, label, fn, item, message):
        self.note.set(label + '…')
        self.hub.run(fn, lambda _: self.winfo_exists() and self.done(item, message), lambda m: self.winfo_exists() and self.note.set(m))

    def resolve(self, item, keep, trash):
        if item['duplicateId']: self.client.resolve_duplicates([{'duplicateId': item['duplicateId'], 'keepAssetIds': keep, 'trashAssetIds': trash}])
        else:
            if trash: self.client.trash(trash)
            self.hub.ledger.dismiss(item['key'])

    def keep_only(self, n):
        item = self.item
        if not item or n >= len(item['assets']): return
        keep = item['assets'][n]['id']; trash = [a['id'] for a in item['assets'] if a['id'] != keep]
        self.run('Trashing the other copies', lambda: self.resolve(item, [keep], trash), item, f'Kept {item["assets"][n]["originalFileName"]}, moved {len(trash)} to the Immich trash.')

    def trash_marked(self):
        item = self.item
        if not item or not self.marked: self.note.set('Mark one or more photos first.'); return
        if len(self.marked) == len(item['assets']): self.note.set('Keep at least one photo.'); return
        trash = list(self.marked); keep = [a['id'] for a in item['assets'] if a['id'] not in self.marked]
        self.run('Trashing', lambda: self.resolve(item, keep, trash), item, f'Moved {len(trash)} to the Immich trash.')

    def keep_all(self):
        item = self.item
        if item: self.run('Saving', lambda: self.resolve(item, [a['id'] for a in item['assets']], []), item, 'Kept all; this group will not come back.')

    def stack(self):
        item = self.item
        if not item: return
        order = sorted(item['assets'], key=lambda a: (a['id'] not in item['suggested'], S.cover_key(a)))
        def fn(): self.client.stack([a['id'] for a in order]); self.resolve(item, [a['id'] for a in order], [])
        self.run('Stacking', fn, item, 'Stacked, with the suggested copy on top.')

    def to_album(self, a):
        def then(name):
            client = self.client; self.hub.run(lambda: client.add_to_album(client.album_id(name), [a['id']]), lambda _: (self.note.set(f'Added to "{name}".'), self.hub.refresh_albums()))
        self.hub.library.album_dialog('Add to album', [x['albumName'] for x in self.hub.albums], then)

    def save(self, a):
        folder = filedialog.askdirectory(parent=self, title='Save the original to')
        if folder: self.hub.library.save_originals([a], folder)

    def apply_all(self):
        items = list(self.items)
        if not items: return
        trash = sum(len(i['assets']) - 1 for i in items)
        if not messagebox.askyesno('Apply to all', f'Keep the suggested copy in all {len(items):,} groups shown and move {trash:,} others to the Immich trash?\n\nThe suggestion is the copy with the most pixels, then a RAW, then the largest file. Trashed photos can be restored until Immich empties the trash.', parent=self): return
        def work():
            for n, item in enumerate(items, 1):
                keep = [a['id'] for a in item['assets'] if a['id'] in item['suggested']][:1] or [best(item['assets'])['id']]
                self.resolve(item, keep, [a['id'] for a in item['assets'] if a['id'] not in keep])
                if n % 10 == 0: self.hub.queue.put((self.note.set, f'Resolved {n:,} of {len(items):,}…'))
        def done(_):
            for item in items:
                if item in self.all: self.all.remove(item)
            self.hub.reviews_changed(len(self.all)); self.hub.library.stale = True
            if self.winfo_exists(): self.filter(); self.note.set(f'Resolved {len(items):,} groups.')
        self.hub.run(work, done, lambda m: self.winfo_exists() and self.note.set(m))


class FullView(tk.Toplevel):
    """Full-screen comparison: Space or arrows flip between copies, D shows where they differ."""
    def __init__(self, center, assets, index):
        super().__init__(center); self.center = center; self.assets = assets; self.index = index; self.full = {}; self.diff = False; self.configure(bg='#000'); self.attributes('-fullscreen', True)
        self.canvas = tk.Canvas(self, bg='#000', highlightthickness=0); self.canvas.pack(fill='both', expand=True); self.canvas.bind('<Configure>', lambda e: self.draw())
        for k, fn in (('<Escape>', self.destroy), ('<space>', lambda: self.flip(1)), ('<Right>', lambda: self.flip(1)), ('<Left>', lambda: self.flip(-1)), ('d', self.toggle_diff), ('<Button-1>', lambda: self.flip(1))): self.bind(k, lambda e, fn=fn: fn())
        self.focus_set(); [self.fetch(a) for a in assets]; self.draw()

    def fetch(self, a):
        client = self.center.client
        def work():
            for size in ('fullsize', 'preview'):
                try: return ImageOps.exif_transpose(Image.open(io.BytesIO(client.thumbnail(a['id'], size)))).convert('RGB')
                except (I.ImmichError, OSError): continue
            raise I.ImmichError('No full-size image is available for this photo.')
        def done(im): self.full[a['id']] = im; self.winfo_exists() and self.draw()
        self.center.hub.run(work, done, lambda m: None, self.center.hub.thumbs)

    def flip(self, d): self.index = (self.index + d) % len(self.assets); self.draw()
    def toggle_diff(self): self.diff = not self.diff; self.draw()

    def draw(self):
        c = self.canvas; c.delete('all'); w, h = max(1, c.winfo_width()), max(1, c.winfo_height()); a = self.assets[self.index]; im = self.full.get(a['id'])
        label = f"{self.index + 1} of {len(self.assets)}   •   {a.get('originalFileName', '')}   •   Space: next copy   D: show differences   Esc: close"
        if im and self.diff:
            other = self.full.get(self.assets[(self.index + 1) % len(self.assets)]['id'])
            if other:
                size = (min(im.width, other.width), min(im.height, other.height)); d = ImageChops.difference(im.resize(size), other.resize(size)).point(lambda v: min(255, v * 4))
                im = d; label = 'Differences (bright = different, black = identical)   •   D: back to photo'
        if im: show = im.copy(); show.thumbnail((w, h - 30), Image.LANCZOS); self.photo = ImageTk.PhotoImage(show, master=self); c.create_image(w // 2, (h - 30) // 2, image=self.photo)
        else: c.create_text(w // 2, h // 2, text='Loading full resolution…', fill=MUTED)
        c.create_text(w // 2, h - 14, text=label, fill=FG, font=(FONT, 10))
