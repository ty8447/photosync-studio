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
