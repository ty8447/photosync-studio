"""Immich server client, ingest pipeline and upload ledger. No UI code lives here."""
from __future__ import annotations
import base64, ctypes, hashlib, http.client, json, mimetypes, os, re, shutil, sqlite3, ssl, threading, time, uuid
from collections import defaultdict
from concurrent.futures import ThreadPoolExecutor, as_completed
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from pathlib import Path
from urllib.parse import urlsplit, quote
import engine as E
import stacking as S

VIDEO = {'.mp4', '.mov', '.m4v', '.avi', '.mts', '.m2ts', '.mkv', '.webm', '.3gp', '.mpg', '.mpeg', '.insv', '.wmv'}
IMAGE = E.JPEG | {'.heic', '.heif', '.hif', '.png', '.webp', '.gif', '.avif', '.tif', '.tiff', '.jxl', '.psd', '.bmp', '.insp'}
MEDIA = IMAGE | E.RAW | VIDEO
CHUNK = 1024 * 1024


class ImmichError(Exception):
    def __init__(self, message, status=None):
        super().__init__(message); self.status = status


class Canceled(Exception):
    pass


# ---------------------------------------------------------------- key storage
def _dpapi(data, protect):
    """Encrypt or decrypt with the signed-in Windows account."""
    class Blob(ctypes.Structure):
        _fields_ = [('size', ctypes.c_uint32), ('data', ctypes.POINTER(ctypes.c_char))]
    buf = ctypes.create_string_buffer(data, len(data)); src = Blob(len(data), ctypes.cast(buf, ctypes.POINTER(ctypes.c_char))); out = Blob()
    crypt = ctypes.WinDLL('crypt32', use_last_error=True); fn = crypt.CryptProtectData if protect else crypt.CryptUnprotectData
    if not fn(ctypes.byref(src), None, None, None, None, 1, ctypes.byref(out)): raise OSError('Windows could not protect the saved API key.')
    try: return ctypes.string_at(out.data, out.size)
    finally:
        free = ctypes.WinDLL('kernel32').LocalFree; free.argtypes = [ctypes.c_void_p]; free(ctypes.cast(out.data, ctypes.c_void_p))


class Config:
    DEFAULTS = dict(url='', key='', watch=[], auto_sync=False, album='', dest='', stack=True, marks=True, copy=False, upload=True, recursive=True, source='')

    def __init__(self, base=None):
        self.path = Path(base or E.DATA) / 'immich.json'; self.values = dict(self.DEFAULTS)
        try: self.values.update(json.loads(self.path.read_text(encoding='utf-8')))
        except (OSError, ValueError): pass

    def __getitem__(self, k): return self.values[k]
    def __setitem__(self, k, v): self.values[k] = v

    def save(self):
        tmp = self.path.with_suffix('.tmp'); tmp.write_text(json.dumps(self.values, indent=1), encoding='utf-8'); os.replace(tmp, self.path)

    @property
    def api_key(self):
        try: return _dpapi(base64.b64decode(self['key']), False).decode() if self['key'] else ''
        except (OSError, ValueError, AttributeError): return ''

    @api_key.setter
    def api_key(self, value): self['key'] = base64.b64encode(_dpapi(value.encode(), True)).decode() if value else ''


def cli_login():
    """Address and key saved by `immich login`, or None."""
    try: text = (Path.home() / '.config/immich/auth.yml').read_text(encoding='utf-8')
    except OSError: return None
    found = {k: v.strip().strip('"\'') for k, v in re.findall(r'^(url|key):\s*(.+)$', text, re.M)}
    return (found['url'], found['key']) if len(found) == 2 else None


def normalize_url(url):
    url = url.strip().rstrip('/')
    if not url: raise ImmichError('Enter the address of your Immich server.')
    if '://' not in url: url = 'http://' + url
    if url.endswith('/api'): url = url[:-4]
    parts = urlsplit(url)
    if parts.scheme not in ('http', 'https') or not parts.hostname: raise ImmichError('The server address is not valid. Example: http://192.168.1.20:2283')
    return url


# --------------------------------------------------------------------- client
class Client:
    def __init__(self, url, key):
        self.url = normalize_url(url); self.key = key.strip(); self.parts = urlsplit(self.url); self.local = threading.local()
        self.major = 3; self.version = ''; self.user = {}

    IDLE = 3.0  # Immich closes idle keep-alive sockets after about 5 seconds.

    def _connection(self, timeout, fresh=False):
        conn = getattr(self.local, 'conn', None)
        if conn is not None and time.monotonic() - getattr(self.local, 'used', 0) > self.IDLE: fresh = True
        if conn is None or fresh:
            if conn: conn.close()
            if self.parts.scheme == 'https': conn = http.client.HTTPSConnection(self.parts.hostname, self.parts.port, timeout=timeout, context=ssl.create_default_context())
            else: conn = http.client.HTTPConnection(self.parts.hostname, self.parts.port, timeout=timeout)
            self.local.conn = conn
        conn.timeout = timeout
        if conn.sock: conn.sock.settimeout(timeout)
        return conn

    def _drop(self):
        conn = getattr(self.local, 'conn', None)
        if conn: conn.close()
        self.local.conn = None

    def request(self, method, path, body=None, headers=None, timeout=60, stream=None):
        """Send one request. `body` may be a callable that writes to the connection itself."""
        head = {'x-api-key': self.key, 'Accept': '*/*' if stream or 'thumbnail' in path else 'application/json', **(headers or {})}
        data = None
        if body is not None and not callable(body): data = json.dumps(body).encode(); head['Content-Type'] = 'application/json'
        for attempt in (0, 1):
            conn = self._connection(timeout, fresh=attempt > 0 or callable(body)); reused = conn.sock is not None
            try:
                target = self.parts.path + '/api' + path
                if callable(body):
                    conn.putrequest(method, target)
                    for k, v in head.items(): conn.putheader(k, v)
                    conn.endheaders(); body(conn)
                else: conn.request(method, target, data, head)
                res = conn.getresponse()
                if stream and res.status == 200: stream(res); raw = b''
                else: raw = res.read()
                self.local.used = time.monotonic()
                break
            except Canceled: self._drop(); raise
            except ssl.SSLCertVerificationError: self._drop(); raise ImmichError('The server\'s HTTPS certificate is not trusted by Windows.')
            except (OSError, http.client.HTTPException) as exc:
                self._drop()
                # A kept-alive socket the server already closed fails before the request is read,
                # so any method can be sent again. Other failures are only retried for reads.
                stale = reused and isinstance(exc, (http.client.RemoteDisconnected, ConnectionResetError, ConnectionAbortedError, BrokenPipeError))
                if attempt or stream or not (stale or method == 'GET'): raise ImmichError(f'Could not reach {self.url} ({exc or type(exc).__name__}).') from exc
        if 300 <= res.status < 400: raise ImmichError(f'The server redirects to {res.getheader("Location")}. Use that address in Immich settings.', res.status)
        if res.status >= 400:
            try:
                info = json.loads(raw); message = info.get('message') or info.get('error'); message = '; '.join(map(str, message)) if isinstance(message, list) else str(message)
                if info.get('errors'): message += ': ' + '; '.join(str(e.get('message', e)) if isinstance(e, dict) else str(e) for e in info['errors'][:3])
            except (ValueError, AttributeError): message = res.reason
            if res.status == 401: message = 'Immich did not accept the API key.'
            elif res.status == 403: message = f'The API key does not have permission for this action ({message}).'
            elif res.status == 413: message = 'The server or its reverse proxy refused the file because it is too large.'
            raise ImmichError(message, res.status)
        if raw and 'json' in (res.getheader('Content-Type') or ''): return json.loads(raw)
        return raw

    def connect(self):
        v = self.request('GET', '/server/version', timeout=15)
        if not isinstance(v, dict) or 'major' not in v: raise ImmichError('That address did not answer like an Immich server.')
        self.major = v['major']; self.version = f"{v['major']}.{v['minor']}.{v['patch']}"
        self.user = self.request('GET', '/users/me', timeout=15); return self

    @property
    def account(self): return f"{self.url}|{self.user.get('id', '')}"

    # Library -----------------------------------------------------------------
    def albums(self): return sorted(self.request('GET', '/albums'), key=lambda a: a['albumName'].casefold())
    def create_album(self, name): return self.request('POST', '/albums', {'albumName': name})

    def album_id(self, name):
        name = name.strip()
        return next((a['id'] for a in self.albums() if a['albumName'].casefold() == name.casefold()), None) or self.create_album(name)['id']

    def add_to_album(self, album, ids):
        for part in batches(ids, 500): self.request('PUT', f'/albums/{album}/assets', {'ids': part})

    def remove_from_album(self, album, ids):
        for part in batches(ids, 500): self.request('DELETE', f'/albums/{album}/assets', {'ids': part})

    def search(self, filters, query='', cursor=None, size=200):
        """Return (assets, cursor for the next page or None)."""
        # Servers answer with either a page number or an opaque cursor; send back whichever came.
        body = {**filters, 'size': size}
        if cursor: kind, value = cursor; body[kind] = int(value) if kind == 'page' else value
        if query: body['query'] = query
        found = self.request('POST', '/search/smart' if query else '/search/metadata', body, timeout=120)['assets']
        if found.get('nextCursor'): return found['items'], ('cursor', found['nextCursor'])
        return found['items'], (('page', found['nextPage']) if found.get('nextPage') else None)

    def everything(self, filters=None, progress=lambda n, total: None, cancel=lambda: False):
        """Every asset matching filters, fetched a page at a time."""
        filters = {'withDeleted': False, **(filters or {})}; total = self.count(filters); size = 1000
        if cancel(): raise Canceled()
        out, cursor = self.search(filters, size=size); progress(len(out), max(total, len(out)))
        if cursor and cursor[0] == 'page' and total:
            # Numbered pages can be fetched side by side, which is several times faster.
            pages = range(int(cursor[1]), -(-total // size) + 2); done = [len(out)]; lock = threading.Lock()
            def page(n):
                if cancel(): raise Canceled()
                items, _ = self.search(filters, cursor=('page', n), size=size)
                with lock: done[0] += len(items); progress(done[0], max(total, done[0]))
                return items
            with ThreadPoolExecutor(6) as pool:
                for items in pool.map(page, pages): out += items
            seen = set(); return [a for a in out if not (a['id'] in seen or seen.add(a['id']))]
        while cursor:
            if cancel(): raise Canceled()
            items, cursor = self.search(filters, cursor=cursor, size=size); out += items; progress(len(out), max(total, len(out)))
            if not items: break
        return out

    def count(self, filters=None):
        try: return self.request('POST', '/search/statistics', {k: v for k, v in (filters or {}).items() if k not in ('order', 'size', 'withExif', 'withStacked')})['total']
        except ImmichError: return 0

    def buckets(self, **params): return self.request('GET', '/timeline/buckets?' + query_string(params))
    def bucket(self, key, **params): return self.request('GET', '/timeline/bucket?' + query_string({**params, 'timeBucket': key}))
    def asset(self, asset): return self.request('GET', f'/assets/{asset}')
    def edit(self, asset, **changes): return self.request('PATCH' if self.major >= 4 else 'PUT', f'/assets/{asset}', changes)
    def asset_albums(self, asset): return self.request('GET', f'/albums?assetId={asset}')
    def people(self):
        found = []; page = 1
        while True:
            res = self.request('GET', f'/people?withHidden=false&size=500&page={page}'); found += res['people']
            if not res.get('hasNextPage') or not res['people'] or page > 40: return found
            page += 1
    def person_thumbnail(self, person): return self.request('GET', f'/people/{person}/thumbnail')
    def tags(self): return sorted(self.request('GET', '/tags'), key=lambda t: t['value'].casefold())
    def tag(self, names, ids):
        tags = self.request('PUT', '/tags', {'tags': names})
        for part in batches(ids, 500): self.request('PUT', '/tags/assets', {'tagIds': [t['id'] for t in tags], 'assetIds': part})
    def untag(self, tag, ids):
        for part in batches(ids, 500): self.request('DELETE', f'/tags/{tag}/assets', {'ids': part})
    def stacks(self): return self.request('GET', '/stacks', timeout=300)
    def unstack(self, stack_ids):
        for part in batches(stack_ids, 500): self.request('DELETE', '/stacks', {'ids': part})
    def duplicates(self): return self.request('GET', '/duplicates', timeout=300)
    def resolve_duplicates(self, groups):
        for part in batches(groups, 100): self.request('POST', '/duplicates/resolve', {'groups': part})
    def share(self, ids):
        link = self.request('POST', '/shared-links', {'type': 'INDIVIDUAL', 'assetIds': ids, 'allowDownload': True, 'showMetadata': True})
        return f"{self.url}/share/{link['key']}"
    def storage(self):
        try: return self.request('GET', '/server/storage')
        except ImmichError: return None

    def update(self, ids, **changes):
        # Immich 4 moved bulk edits from PUT to PATCH.
        for part in batches(ids, 500): self.request('PATCH' if self.major >= 4 else 'PUT', '/assets', {'ids': part, **changes})

    def trash(self, ids):
        for part in batches(ids, 500): self.request('DELETE', '/assets', {'ids': part, 'force': False})

    def restore(self, ids):
        for part in batches(ids, 500): self.request('POST', '/trash/restore/assets', {'ids': part})

    def thumbnail(self, asset, size='thumbnail'): return self.request('GET', f'/assets/{asset}/thumbnail?size={size}')

    def download(self, asset, target, cancel=lambda: False):
        part = target.with_name(target.name + '.part')
        def save(res):
            with part.open('wb') as f:
                while block := res.read(CHUNK):
                    if cancel(): raise Canceled()
                    f.write(block)
            # A closed connection ends the read quietly, so compare with the announced size.
            if res.length: raise OSError('the download ended early')
        try: self.request('GET', f'/assets/{asset}/original', stream=save, timeout=120); os.replace(part, target)
        finally: part.unlink(missing_ok=True)

    # Upload ------------------------------------------------------------------
    def check(self, items):
        """items: [(id, sha1 hex)]. Returns {id: result} for files the server already has."""
        known = {}
        for part in batches(items, 1000):
            res = self.request('POST', '/assets/bulk-upload-check', {'assets': [{'id': i, 'checksum': c} for i, c in part]}, timeout=120)
            known.update({r['id']: r for r in res['results'] if r.get('action') == 'reject' and r.get('assetId')})
        return known

    def upload(self, path, sha1, favorite=False, sidecar=None, sent=lambda n: None, cancel=lambda: False):
        path = Path(path); st = path.stat(); mark = uuid.uuid4().hex
        iso = lambda t: datetime.fromtimestamp(t, timezone.utc).isoformat(timespec='milliseconds').replace('+00:00', 'Z')
        fields = {'fileCreatedAt': iso(min(st.st_ctime, st.st_mtime)), 'fileModifiedAt': iso(st.st_mtime), 'isFavorite': 'true' if favorite else 'false'}
        if self.major < 3: fields.update(deviceAssetId=f'{path.name}-{st.st_size}-{st.st_mtime_ns}', deviceId='PhotoSync Studio')
        def file_head(name, p):
            safe = p.name.replace('\\', '_').replace('"', '%22').replace('\r', '').replace('\n', '')
            return f'--{mark}\r\nContent-Disposition: form-data; name="{name}"; filename="{safe}"\r\nContent-Type: {mimetypes.guess_type(p.name)[0] or "application/octet-stream"}\r\n\r\n'.encode()
        pieces = [f'--{mark}\r\nContent-Disposition: form-data; name="{k}"\r\n\r\n{v}\r\n'.encode() for k, v in fields.items()]
        if sidecar: pieces.append(file_head('sidecarData', sidecar) + sidecar.read_bytes() + b'\r\n')
        lead = b''.join(pieces) + file_head('assetData', path); tail = f'\r\n--{mark}--\r\n'.encode()
        def send(conn):
            conn.send(lead); left = st.st_size
            with path.open('rb') as f:
                while left:
                    if cancel(): raise Canceled()
                    block = f.read(min(CHUNK, left))
                    if not block: raise OSError('the file changed while it was uploading')
                    conn.send(block); left -= len(block); sent(len(block))
            conn.send(tail)
        head = {'Content-Type': f'multipart/form-data; boundary={mark}', 'Content-Length': str(len(lead) + st.st_size + len(tail)), 'x-immich-checksum': sha1}
        return self.request('POST', '/assets', send, head, timeout=300)

    def stack(self, ids): return self.request('POST', '/stacks', {'assetIds': ids})  # Merges any stacks the assets were already in.


def query_string(params):
    return '&'.join(f'{k}={quote(str(v).lower() if isinstance(v, bool) else str(v))}' for k, v in params.items() if v is not None)


def batches(items, n):
    items = list(items)
    for i in range(0, len(items), n): yield items[i:i + n]


# --------------------------------------------------------------------- ledger
class Ledger:
    """Remembers hashes and finished uploads so repeat syncs only touch new files."""
    def __init__(self, base=None):
        self.db = sqlite3.connect(Path(base or E.DATA) / 'immich.sqlite', timeout=30, check_same_thread=False); self.lock = threading.Lock()
        with self.lock, self.db:
            self.db.execute('PRAGMA journal_mode=WAL')
            self.db.execute('create table if not exists hashes (path text primary key, size int, mtime int, sha1 text)')
            self.db.execute('create table if not exists uploads (account text, sha1 text, asset text, time text, primary key(account, sha1))')
            self.db.execute('create table if not exists prints (asset text primary key, checksum text, phash text, dhash text)')
            self.db.execute('create table if not exists dismissed (key text primary key)')

    def sha1(self, path):
        st = path.stat()
        with self.lock: row = self.db.execute('select sha1 from hashes where path=? and size=? and mtime=?', (E.norm(path), st.st_size, st.st_mtime_ns)).fetchone()
        return row[0] if row else None

    def remember(self, path, st, sha1):
        with self.lock, self.db: self.db.execute('insert or replace into hashes values (?,?,?,?)', (E.norm(path), st.st_size, st.st_mtime_ns, sha1))

    def uploaded(self, account, sha1):
        with self.lock: row = self.db.execute('select asset from uploads where account=? and sha1=?', (account, sha1)).fetchone()
        return row[0] if row else None

    def record(self, account, sha1, asset):
        with self.lock, self.db: self.db.execute('insert or replace into uploads values (?,?,?,?)', (account, sha1, asset, datetime.now().isoformat(timespec='seconds')))

    def pending(self, account, paths):
        out = []
        for p in paths:
            try: sha = self.sha1(p)
            except OSError: continue
            if not sha or not self.uploaded(account, sha): out.append(p)
        return out

    def prints(self, assets):
        """Cached picture fingerprints for assets whose file has not changed: {id: (phash, dhash)}."""
        want = {a['id']: a.get('checksum') for a in assets}; out = {}
        with self.lock:
            for part in batches(list(want), 900):
                for asset, checksum, p, d in self.db.execute(f'select * from prints where asset in ({",".join("?" * len(part))})', part):
                    if checksum == want[asset]: out[asset] = (p, d)
        return out

    def save_prints(self, rows):
        with self.lock, self.db: self.db.executemany('insert or replace into prints values (?,?,?,?)', rows)

    def dismissed(self):
        with self.lock: return {k for (k,) in self.db.execute('select key from dismissed')}

    def dismiss(self, key):
        with self.lock, self.db: self.db.execute('insert or ignore into dismissed values (?)', (key,))

    def close(self): self.db.close()


# --------------------------------------------------------------------- ingest
def find_media(root, recursive=True):
    root = Path(root)
    if not root.is_dir(): raise ImmichError(f'The folder {root} is not available.')
    found = []
    def failed(exc): raise ImmichError(f'Could not read {exc.filename}: {exc.strerror}')
    for folder, dirs, files in os.walk(root, onerror=failed):
        dirs[:] = [d for d in dirs if d.casefold() not in E.SKIP and not d.startswith('.')] if recursive else []
        found += [Path(folder) / f for f in files if Path(f).suffix.casefold() in MEDIA and not f.startswith('.')]
    return sorted(found)


def shots(paths):
    """Group files of one capture (same folder and name), e.g. JPEG + RAW."""
    out = defaultdict(list)
    for p in paths: out[(E.norm(p.parent), p.stem.casefold())].append(p)
    return list(out.values())


def capture_day(paths):
    for p in paths:
        try: return datetime.strptime(str(E.capture_metadata(str(p), E.stamp(p)).get(36867, ''))[:19], '%Y:%m:%d %H:%M:%S')
        except (ValueError, OSError): continue
    return datetime.fromtimestamp(paths[0].stat().st_mtime)


def camera_rating(p):
    if p.suffix.casefold() in VIDEO: return 0
    try: return E.embedded_rating(E.capture_metadata(str(p), E.stamp(p)))[0] or 0
    except OSError: return 0


def hash_file(path, cancel=lambda: False, copy_to=None):
    h = hashlib.sha1()
    with path.open('rb') as f:
        out = copy_to.open('xb') if copy_to else None
        try:
            while block := f.read(CHUNK):
                if cancel(): raise Canceled()
                h.update(block)
                if out: out.write(block)
            if out: out.flush(); os.fsync(out.fileno())
        finally:
            if out: out.close()
    return h.hexdigest()


@dataclass
class Result:
    files: int = 0; copied: int = 0; already_copied: int = 0; uploaded: int = 0; duplicates: int = 0; in_trash: int = 0; stacked: int = 0
    canceled: bool = False; errors: list = field(default_factory=list); local: list = field(default_factory=list)

    def summary(self):
        bits = []
        if self.copied: bits.append(f'{self.copied:,} copied')
        if self.already_copied: bits.append(f'{self.already_copied:,} already in the folder')
        if self.uploaded: bits.append(f'{self.uploaded:,} uploaded')
        if self.duplicates: bits.append(f'{self.duplicates:,} already in Immich')
        if self.in_trash: bits.append(f'{self.in_trash:,} in the Immich trash')
        if self.stacked: bits.append(f'{self.stacked:,} pairs stacked')
        if self.errors: bits.append(f'{len(self.errors):,} problems')
        return ('Canceled. ' if self.canceled else '') + (', '.join(bits) or 'Nothing new to do') + '.'


def copy_shot(files, dest, ledger, result, cancel):
    """Copy one capture into dest/YYYY/YYYY-MM-DD, verified, never overwriting."""
    day = capture_day(files); folder = Path(dest) / f'{day:%Y}' / f'{day:%Y-%m-%d}'; folder.mkdir(parents=True, exist_ok=True)
    extra = E.sidecar(files[0]); sources = files + ([extra] if extra else []); hashes = {}
    def digest(p):
        st = p.stat(); sha = ledger.sha1(p) or hash_file(p, cancel); ledger.remember(p, st, sha); return sha
    for n in range(1, 10000):
        tag = '' if n == 1 else f'_{n}'; targets = [folder / (p.stem + tag + p.suffix) for p in sources]; same = []
        for p, t in zip(sources, targets):
            if not t.exists(): same.append(None); continue
            if t.stat().st_size != p.stat().st_size: same.append(False); continue
            if p not in hashes: hashes[p] = digest(p)
            same.append(digest(t) == hashes[p])
        if False not in same: break
    done = []
    for p, t, exists in zip(sources, targets, same):
        if exists: result.already_copied += p != extra; done.append(t); continue
        part = t.with_name(f'{t.name}.{uuid.uuid4().hex[:8]}.part'); st = p.stat()
        try:
            sha = hash_file(p, cancel, part); os.utime(part, ns=(st.st_atime_ns, st.st_mtime_ns))
            if hash_file(part, cancel) != sha: raise OSError(f'{p.name}: the copy did not match the original')
            os.rename(part, t)  # Fails on Windows if the name appeared meanwhile.
        finally: part.unlink(missing_ok=True)
        ledger.remember(t, t.stat(), sha); result.copied += p != extra; done.append(t)
    return [t for t in done if t.suffix.casefold() != '.xmp']


def ingest(paths, client=None, ledger=None, dest=None, album='', stack=True, marks=None, progress=lambda *a: None, cancel=lambda: False, workers=4, embedded=False):
    """Copy and/or upload files. `marks` maps E.norm(path) to (rating, favorite).

    With `embedded`, files that have no entry use the rating stored by the camera.
    """
    result = Result(files=len(paths)); marks = dict(marks or {}); units = shots(paths)
    try:
        if dest:
            local = []; done = 0
            for unit in units:
                if cancel(): raise Canceled()
                progress('Copying', done, len(paths), unit[0].name)
                try:
                    copies = copy_shot(unit, dest, ledger, result, cancel); local.append(copies)
                    marks.update({E.norm(t): marks[E.norm(p)] for p, t in zip(unit, copies) if E.norm(p) in marks})
                except OSError as exc: result.errors.append(f'{unit[0].name}: {E.friendly_error(exc)}')
                done += len(unit)
            units = local
        result.local = [p for u in units for p in u]
        if client: _upload(units, client, ledger, album, stack, marks, progress, cancel, workers, result, embedded)
    except Canceled: result.canceled = True
    return result


def _upload(units, client, ledger, album, stack, marks, progress, cancel, workers, result, embedded):
    files = [p for u in units for p in u]; sha = {}; assets = {}; fresh = set(); account = client.account
    def digest(p):
        if cancel(): raise Canceled()
        st = p.stat(); known = ledger.sha1(p)
        if known: return known
        value = hash_file(p, cancel); after = p.stat()
        if (after.st_size, after.st_mtime_ns) != (st.st_size, st.st_mtime_ns): raise OSError('the file is still being written')
        ledger.remember(p, st, value); return value

    def each(label, fn, items, total, weight=lambda p: 1, count=True):
        """Run fn over items in parallel; collect per-file errors, stop on cancel or lost login."""
        done = 0
        with ThreadPoolExecutor(workers) as pool:
            jobs = {pool.submit(fn, p): p for p in items}
            try:
                for job in as_completed(jobs):
                    p = jobs[job]
                    try: yield p, job.result()
                    except (OSError, ImmichError) as exc:
                        if isinstance(exc, ImmichError) and exc.status in (401, 403): raise
                        result.errors.append(f'{p.name}: {exc if isinstance(exc, ImmichError) else E.friendly_error(exc)}')
                    if count: done += weight(p); progress(label, done, total, p.name)
            except BaseException:
                for job in jobs: job.cancel()
                raise

    for p, value in each('Checking', digest, files, len(files)): sha[p] = value
    by_index = [p for p in files if p in sha]; known = client.check([(str(i), sha[p]) for i, p in enumerate(by_index)]); todo = []; first = {}
    for i, p in enumerate(by_index):
        hit = known.get(str(i))
        if hit:
            if hit.get('isTrashed'): result.in_trash += 1
            else: result.duplicates += 1; assets[p] = hit['assetId']
            ledger.record(account, sha[p], hit['assetId'])
        elif sha[p] in first: result.duplicates += 1
        else: first[sha[p]] = p; todo.append(p)

    size = {p: p.stat().st_size for p in todo}; total = sum(size.values()); sent = [0]; lock = threading.Lock(); began = time.monotonic()
    def push(p):
        rating, favorite = marks.get(E.norm(p), (0, False))
        for attempt in range(4):
            mine = [0]
            def count(n):
                with lock:
                    sent[0] += n; mine[0] += n; rate = sent[0] / max(.001, time.monotonic() - began)
                    progress('Uploading', sent[0], total, f'{p.name}  •  {rate / 1e6:.1f} MB/s')
            if cancel(): raise Canceled()
            try: return client.upload(p, sha[p], favorite, E.sidecar(p), count, cancel)
            except (ImmichError, OSError) as exc:
                with lock: sent[0] -= mine[0]
                status = getattr(exc, 'status', None)
                if attempt == 3 or isinstance(exc, OSError) or (status and status < 500 and status != 429): raise
                for _ in range(10 * 2 ** attempt):
                    if cancel(): raise Canceled()
                    time.sleep(.1)
    try:
        for p, res in each('Uploading', push, todo, total, count=False):
            assets[p] = res['id']; ledger.record(account, sha[p], res['id'])
            if res.get('status') == 'duplicate': result.duplicates += 1
            else: result.uploaded += 1; fresh.add(p)
    finally:
        # Finish albums, stacks and ratings for whatever arrived, even after a cancel.
        def attempt(what, fn):
            try: fn(); return True
            except ImmichError as exc: result.errors.append(f'{what}: {exc}'); return False
        if assets and album.strip():
            progress('Organizing', 0, 0, album); attempt(f'Album "{album}"', lambda: client.add_to_album(client.album_id(album), dict.fromkeys(assets.values())))
        rated = defaultdict(list)
        for p in fresh:
            rating = marks[E.norm(p)][0] if E.norm(p) in marks else camera_rating(p) if embedded else 0
            if rating: rated[rating].append(assets[p])
        for rating, ids in rated.items(): attempt('Ratings', lambda: client.update(ids, rating=rating))
        if stack and fresh:
            progress('Stacking', 0, 0, '')
            try: result.stacked += stack_new(client, {assets[p]: p for p in fresh}, cancel)
            except ImmichError as exc: result.errors.append(f'Stacking: {exc}')


def stack_new(client, fresh, cancel=lambda: False):
    """Stack newly uploaded files with each other and with matching photos already in Immich.

    `fresh` maps new asset ids to their local paths. Their capture day is read locally,
    because Immich may not have read the file's metadata yet.
    """
    mine = {}; days = {}
    for unit in shots(fresh.values()):
        day = capture_day(sorted(unit, key=lambda p: p.suffix.casefold() in E.RAW)).isoformat(); days.update((E.norm(p), day) for p in unit)
    for asset, p in fresh.items():
        mine[asset] = {'id': asset, 'originalFileName': p.name, 'type': 'VIDEO' if p.suffix.casefold() in VIDEO else 'IMAGE', 'localDateTime': days[E.norm(p)]}
    wanted = {S.key(a) for a in mine.values()} - {None}; found = dict(mine)
    def look(k):
        if cancel(): raise Canceled()
        day = datetime.fromisoformat(k[1])
        items, _ = client.search({'originalFileName': k[0], 'takenAfter': (day - timedelta(days=1)).date().isoformat() + 'T00:00:00.000Z', 'takenBefore': (day + timedelta(days=2)).date().isoformat() + 'T00:00:00.000Z', 'type': 'IMAGE'}, size=200)
        return items
    with ThreadPoolExecutor(4) as pool:
        for items in pool.map(look, wanted):
            for a in items: found.setdefault(a['id'], a)
    done = 0
    for ids in S.plan(found.values()):
        if any(i in mine for i in ids): client.stack(ids); done += 1
    return done


def removable_drives():
    if os.name != 'nt': return []
    kernel = ctypes.windll.kernel32; mask = kernel.GetLogicalDrives()
    roots = [f'{chr(65 + i)}:\\' for i in range(26) if mask >> i & 1]
    return [r for r in roots if kernel.GetDriveTypeW(r) == 2 and Path(r, 'DCIM').is_dir()]
