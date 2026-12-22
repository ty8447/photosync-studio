"""Rules for which photos belong together, shared by the uploader and the library tools.

Files of one capture share a base name: DSC01234.ARW, DSC01234.JPG, DSC01234-Edit.tif,
DSC01234_HDR-2.jpg, "DSC01234 (1).jpg", and iPhone edits such as IMG_E1234.JPG for IMG_1234.
They are grouped when they also share a capture day. The cover is the edited version
when there is one, then a JPEG or HEIC, then the RAW.
"""
from __future__ import annotations
import re
from collections import defaultdict
from pathlib import PurePath, PurePosixPath
import engine as E

EDIT_WORDS = r'edit(?:ed)?|hdr|pano(?:rama)?|enhanced(?:[-_ ]?(?:nr|sr))?|nr|sr|denoise[d]?|dxo|final|export(?:ed)?|copy|retouch(?:ed)?|bw|crop(?:ped)?|lr|ps|v\d{1,2}'
_SUFFIX = re.compile(rf'(?:[ _.-]+(?:{EDIT_WORDS})(?:[-_ ]?\d{{1,2}})?|\s*\(\d{{1,3}}\))+$', re.I)
_IPHONE_EDIT = re.compile(r'^(img)_e(\d{4,})$', re.I)
EDITED_EXT = {'.tif', '.tiff', '.psd', '.psb', '.png', '.afphoto', '.webp', '.avif', '.jxl'}
VIDEO_EXT = {'.mp4', '.mov', '.m4v', '.avi', '.mts', '.m2ts', '.mkv', '.webm', '.3gp', '.mpg', '.mpeg', '.insv', '.wmv'}
MAX_GROUP = 25  # A bigger group almost always means a reused generic name, not one capture.


def base_name(name):
    stem = PurePath(name).stem.strip()
    for _ in range(3):
        trimmed = _SUFFIX.sub('', stem)
        if not trimmed or trimmed == stem: break
        stem = trimmed
    stem = _IPHONE_EDIT.sub(r'\1_\2', stem)
    return stem.casefold()


_EDITED = re.compile(rf'[ _.-]+(?:{EDIT_WORDS})(?:[-_ ]?\d{{1,2}})?$', re.I)


def is_edit(name):
    """Edited or exported versions; a plain copy such as "DSC1 (1).jpg" is not one."""
    p = PurePath(name); stem = re.sub(r'\s*\(\d{1,3}\)$', '', p.stem.strip())
    return p.suffix.casefold() in EDITED_EXT or bool(_EDITED.search(stem)) or bool(_IPHONE_EDIT.match(stem))


def rank(name):
    """Lower is a better cover."""
    ext = PurePath(name).suffix.casefold()
    if ext in VIDEO_EXT: return 9
    if ext in E.RAW: return 3
    if is_edit(name): return 0
    return 1 if ext in E.JPEG or ext in {'.heic', '.heif', '.hif'} else 2


def key(asset):
    """Grouping key for an Immich asset dict, or None when it should never be stacked."""
    name = asset.get('originalFileName') or ''
    if asset.get('type', 'IMAGE') != 'IMAGE' or rank(name) == 9: return None
    stem = base_name(name)
    if len(stem) < 2 or stem.isdigit() and len(stem) < 4: return None
    return stem, (asset.get('localDateTime') or '')[:10]


def plan(assets, stack_of=None):
    """Return lists of asset ids to stack, cover first.

    `stack_of` maps asset id to its current stack id. Groups already stacked together are skipped.
    """
    stack_of = stack_of or {}; groups = defaultdict(dict)
    for a in assets:
        k = key(a)
        if k: groups[k][a['id']] = a
    out = []
    for members in groups.values():
        if not 2 <= len(members) <= MAX_GROUP: continue
        # Same-type siblings (two JPEGs called DSC1 and DSC1_2) are usually different shots that
        # reused a name; exact copies belong to duplicate review. Stack only RAW / JPEG / edit sets.
        if len({rank(a['originalFileName']) for a in members.values()}) < 2: continue
        ids = sorted(members, key=lambda i: (rank(members[i]['originalFileName']), members[i]['originalFileName'].casefold()))
        current = {stack_of.get(i) for i in ids}
        if len(current) == 1 and None not in current: continue
        out.append(ids)
    return out


def folder_albums(assets, levels=1, separator=' / ', skip=()):
    """Album name -> asset ids from each asset's folder, like folder-album creators do.

    `levels` is how many trailing folder names form the album name; 0 uses the whole path
    below the library root. Folders named in `skip` (case-insensitive) are ignored.
    """
    skip = {s.casefold() for s in skip}; albums = defaultdict(list)
    for a in assets:
        parts = [p for p in PurePosixPath((a.get('originalPath') or '').replace('\\', '/')).parent.parts if p not in ('/', '')]
        parts = [p for p in parts if p.casefold() not in skip]
        if len(parts) < 2: continue  # Files at a library root have no folder of their own.
        chosen = parts[1:] if levels == 0 else parts[-levels:]
        albums[separator.join(chosen)].append(a['id'])
    return dict(albums)


# ------------------------------------------------------------ helpers
def taken(a):
    from datetime import datetime
    s = (a.get('exifInfo') or {}).get('dateTimeOriginal') or a.get('localDateTime') or ''
    try: return datetime.fromisoformat(s.replace('Z', '+00:00')).timestamp()
    except ValueError: return None


def cover_key(a):
    """Best cover first: an edit, then the highest rated, a favorite, a JPEG over RAW, the bigger file."""
    ex = a.get('exifInfo') or {}; r = rank(a.get('originalFileName') or '')
    return (r != 0, -(ex.get('rating') or 0), not a.get('isFavorite'), r, -(ex.get('fileSizeInByte') or 0), (a.get('originalFileName') or '').casefold())


# ---------------------------------------------------- picture fingerprints
# Thresholds are bits out of 63, measured on a real library: RAW + JPEG of one frame are
# usually within 10, rarely 20; frames a second apart within 0-10; unrelated photos 26 or more.
SAME_NAME_MAX = 12        # same base name, any capture time
SAME_TIME_NAME_MAX = 20   # same base name and capture second (RAW previews can differ in tone)
SAME_TIME_MAX = 3         # different names but the same capture second: copies of one frame
SIMILAR = {'Strict': 10, 'Normal': 14, 'Loose': 18}


def fingerprint(data):
    """Perceptual hashes of an image: (DCT hash, gradient hash) as hex strings."""
    import io
    import numpy as np
    from PIL import Image, ImageOps
    im = ImageOps.exif_transpose(Image.open(io.BytesIO(data))).convert('L')
    a = np.asarray(im.resize((32, 32), Image.LANCZOS), dtype=np.float32); n = np.arange(32); dct = np.cos(np.pi / 32 * (n[None, :] + .5) * n[:, None])
    low = (dct @ a @ dct.T)[:8, :8].flatten()[1:]; p = np.packbits(low > np.median(low))
    d = np.asarray(im.resize((9, 8), Image.LANCZOS), dtype=np.int16); g = np.packbits((d[:, 1:] > d[:, :-1]).flatten())
    return p.tobytes().hex(), g.tobytes().hex()


def bits(a, b): return bin(int(a, 16) ^ int(b, 16)).count('1')


def same_second(a, b):
    """Captured in the same second, allowing a whole-hour time-zone offset between files."""
    ta, tb = taken(a), taken(b)
    if ta is None or tb is None: return False
    d = abs(ta - tb) % 3600; return min(d, 3600 - d) <= 1


_COPY_MARK = re.compile(r'(?:[ _-]\d{1,2}|\s*\(\d{1,3}\))$')


def frame_number(asset):
    """(name pattern, numbers) with copy markers such as _1 or (2) removed, e.g. ('dsc#', '01804')."""
    stem = _COPY_MARK.sub('', base_name(asset.get('originalFileName') or ''))
    parts = re.findall(r'\d+|\D+', stem)
    return ''.join('#' if x.isdigit() else x for x in parts), '-'.join(x for x in parts if x.isdigit())


def sequential(a, b):
    """True for two frames numbered in one sequence, such as DSC01804 and DSC01805 or 20190518_222932_056 and _057."""
    (pa, na), (pb, nb) = frame_number(a), frame_number(b)
    return pa == pb and '#' in pa and na != nb


def candidates(assets, gap=2.0):
    """Ids worth fingerprinting: same-name groups and photos with a same-camera neighbour within `gap` seconds."""
    want = set()
    for ids in plan(assets): want.update(ids)
    by_camera = defaultdict(list)
    for a in assets:
        if a.get('type', 'IMAGE') == 'IMAGE':
            t = taken(a); ex = a.get('exifInfo') or {}
            if t is not None: by_camera[(ex.get('make'), ex.get('model'))].append((t, a['id']))
    for shots in by_camera.values():
        shots.sort()
        for (t1, i1), (t2, i2) in zip(shots, shots[1:]):
            if t2 - t1 <= gap: want.update((i1, i2))
    return want


def visual_plan(assets, prints, stack_of=None, gap=2.0, similar=10, find_similar=True):
    """Group photos by what they show.

    Returns [(kind, ids cover first, parts)]: kind 'Same picture' for one frame saved several ways
    (RAW + JPEG, edits, copies), or 'Similar shots' for different frames taken moments apart that
    look alike; `parts` lists the same-picture groups inside a similar group.
    """
    stack_of = stack_of or {}; by_id = {a['id']: a for a in assets if a['id'] in prints}; parent = {}
    def find(x):
        while parent.get(x, x) != x: parent[x] = parent.get(parent[x], parent[x]); x = parent[x]
        return x
    def join(x, y): parent[find(x)] = find(y)
    p = lambda i: prints[i][0]
    # Collect every pair that could be one frame, then join the closest pairs first. A group may
    # hold only one number from each camera sequence, so a renamed copy cannot chain DSC01804 to DSC01805.
    pairs = []
    for ids in plan(list(by_id.values())):
        for i in ids[1:]:
            d = bits(p(ids[0]), p(i))
            if d <= SAME_NAME_MAX or (d <= SAME_TIME_NAME_MAX and same_second(by_id[ids[0]], by_id[i])): pairs.append((d, i, ids[0]))
    by_camera = defaultdict(list)
    for a in by_id.values():
        t = taken(a); ex = a.get('exifInfo') or {}
        if t is not None: by_camera[(ex.get('make'), ex.get('model'))].append((t, a['id']))
    for shots in by_camera.values():
        shots.sort()
        for n, (t, i) in enumerate(shots):
            for t2, j in shots[n + 1:]:
                if t2 - t >= 1: break
                if by_id[i].get('checksum') and by_id[i].get('checksum') == by_id[j].get('checksum'): pairs.append((-1, i, j)); continue
                d = bits(p(i), p(j))
                if d <= SAME_TIME_MAX and bits(prints[i][1], prints[j][1]) <= SAME_TIME_MAX and not sequential(by_id[i], by_id[j]): pairs.append((d, i, j))
    numbers = {}
    def signature(i):
        pattern, number = frame_number(by_id[i]); return {pattern: {number}} if '#' in pattern else {}
    for d, i, j in sorted(pairs, key=lambda x: x[0]):
        ri, rj = find(i), find(j)
        if ri == rj: continue
        si, sj = numbers.get(ri) or signature(i), numbers.get(rj) or signature(j)
        if any(k in sj and sj[k] != v for k, v in si.items()): continue
        merged = {k: set(v) for k, v in si.items()}
        for k, v in sj.items(): merged.setdefault(k, set()).update(v)
        parent[ri] = rj; numbers[rj] = merged
    exact = defaultdict(list)
    for i in by_id: exact[find(i)].append(i)
    units = list(exact.values()); unit_of = {i: n for n, u in enumerate(units) for i in u}; out = []
    clusters = []
    if find_similar:
        # Chain units from one camera taken within `gap` seconds that look alike, checked against
        # both the previous frame and the first, so a slow pan does not drift into a new scene.
        for shots in by_camera.values():
            seq = []; seen = set()
            for t, i in shots:
                u = unit_of[i]
                if u not in seen: seen.add(u); seq.append((t, u, min(units[u], key=lambda i: cover_key(by_id[i]))))
            top = {}; first = {}; size = {}
            def root(u):
                while top.get(u, u) != u: u = top[u]
                return u
            for n, (t, u, cover) in enumerate(seq):
                first[u] = (t, cover); size[u] = 1; best = None
                for t2, v, other in reversed(seq[max(0, n - 60):n]):
                    if t - t2 > gap: break
                    d = bits(p(cover), p(other))
                    if d <= similar and (best is None or d < best[0]): best = (d, v)
                if best:
                    r = root(best[1]); t0, c0 = first[r]
                    if t - t0 <= 30 and size[r] < MAX_GROUP and bits(p(cover), p(c0)) <= similar + 4: top[u] = r; size[r] += 1
            groups = defaultdict(list)
            for t, u, cover in seq: groups[root(u)].append(u)
            clusters += [g for g in groups.values() if len(g) > 1]
    in_cluster = set()
    def stacked(ids):
        current = {stack_of.get(i) for i in ids}; return len(current) == 1 and None not in current
    for c in clusters:
        ids = sorted((i for u in c for i in units[u]), key=lambda i: cover_key(by_id[i]))
        if stacked(ids): continue
        in_cluster.update(c); parts = [sorted(units[u], key=lambda i: cover_key(by_id[i])) for u in c if len(units[u]) > 1]
        out.append(('Similar shots', ids, parts))
    for n, u in enumerate(units):
        if len(u) > 1 and not stacked(u):
            out.append(('Same picture', sorted(u, key=lambda i: cover_key(by_id[i])), []))
    out.sort(key=lambda g: (g[0] != 'Same picture', by_id[g[1][0]].get('localDateTime') or ''), reverse=False)
    return out
