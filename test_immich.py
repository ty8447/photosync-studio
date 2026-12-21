import email, hashlib, json, os, tempfile, threading, time, unittest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from io import BytesIO
from pathlib import Path
from unittest.mock import patch
from PIL import Image
import engine as E, immich_api as I


class FakeImmich(ThreadingHTTPServer):
    """In-memory stand-in for the Immich endpoints the app uses."""
    daemon_threads = True
    def __init__(self, major=4):
        self.major = major; self.assets = {}; self.albums = {}; self.stacks = []; self.updates = []; self.fail_next = 0; self.lock = threading.Lock(); super().__init__(('127.0.0.1', 0), Handler); self.url = f'http://127.0.0.1:{self.server_port}'; threading.Thread(target=self.serve_forever, daemon=True).start()
    def handle_error(self, request, address): pass


class Handler(BaseHTTPRequestHandler):
    protocol_version = 'HTTP/1.1'
    def log_message(self, *a): pass
    def reply(self, body, status=200, kind='application/json'):
        raw = body if isinstance(body, bytes) else json.dumps(body).encode(); self.send_response(status); self.send_header('Content-Type', kind); self.send_header('Content-Length', str(len(raw))); self.end_headers(); self.wfile.write(raw)
    def handle_any(self):
        s = self.server; raw = self.rfile.read(int(self.headers.get('Content-Length') or 0)); path = self.path.split('?')[0].removeprefix('/api'); key = (self.command, path)
        if self.headers.get('x-api-key') != 'secret': return self.reply({'message': 'Invalid API key'}, 401)
        if key == ('GET', '/server/version'): return self.reply({'major': s.major, 'minor': 0, 'patch': 0})
        if key == ('GET', '/users/me'): return self.reply({'id': 'u1', 'name': 'Tester'})
        if key == ('POST', '/assets'):
            with s.lock:
                if s.fail_next: s.fail_next -= 1; return self.reply({'message': 'busy'}, 503)
            msg = email.message_from_bytes(b'Content-Type: ' + self.headers['Content-Type'].encode() + b'\r\n\r\n' + raw); parts = {p.get_param('name', header='content-disposition'): p for p in msg.get_payload()}; data = parts['assetData'].get_payload(decode=True); sha = hashlib.sha1(data).hexdigest()
            if sha != self.headers['x-immich-checksum']: return self.reply({'message': 'checksum'}, 400)
            with s.lock:
                aid = f'a{len(s.assets) + 1}'; s.assets[aid] = dict(id=aid, sha=sha, data=data, originalFileName=parts['assetData'].get_filename(), type='IMAGE', isFavorite=parts['isFavorite'].get_payload() == 'true', fields=set(parts), trashed=False)
            return self.reply({'id': aid, 'status': 'created'}, 201)
        if path.endswith('/thumbnail'):
            out = BytesIO(); Image.new('RGB', (250, 180), '#3f7f9f').save(out, 'WEBP'); return self.reply(out.getvalue(), kind='image/webp')
        if path.endswith('/original'): return self.reply(s.assets[path.split('/')[2]]['data'], kind='application/octet-stream')
        body = json.loads(raw) if raw else {}
        if path == '/assets/bulk-upload-check':
            have = {a['sha']: a for a in s.assets.values()}
            return self.reply({'results': [dict(id=x['id'], action='reject', reason='duplicate', assetId=have[x['checksum']]['id'], isTrashed=have[x['checksum']]['trashed']) if x['checksum'] in have else dict(id=x['id'], action='accept') for x in body['assets']]})
        if key == ('GET', '/albums'): return self.reply(list(s.albums.values()))
        if key == ('POST', '/albums'): a = dict(id=f'al{len(s.albums) + 1}', albumName=body['albumName'], ids=[]); s.albums[a['id']] = a; return self.reply(a, 201)
        if path.startswith('/albums/'): s.albums[path.split('/')[2]]['ids'] += body['ids']; return self.reply([])
        if path == '/stacks': s.stacks.append(body['assetIds']); return self.reply({'id': 's'}, 201)
        if key == ('PUT', '/assets'):
            s.updates.append(body); [s.assets[i].update({k: v for k, v in body.items() if k != 'ids'}) for i in body['ids']]; return self.reply(b'', 204) if False else self.reply({})
        if key == ('DELETE', '/assets'): assert body['force'] is False; [s.assets[i].update(trashed=True) for i in body['ids']]; return self.reply({})
        if path.startswith('/search/'):
            found = [{k: v for k, v in a.items() if k in ('id', 'originalFileName', 'type', 'isFavorite')} for a in s.assets.values() if a['trashed'] == ('trashedAfter' in body)]; start = int(body.get('cursor') or 0) if s.major >= 4 else (body.get('page', 1) - 1) * body['size']; end = start + body['size']; more = end < len(found)
            return self.reply({'assets': {'items': found[start:end], ('nextCursor' if s.major >= 4 else 'nextPage'): (str(end) if s.major >= 4 else str(end // body['size'] + 1)) if more else None}})
        self.reply({'message': 'unknown ' + path}, 404)
    do_GET = do_POST = do_PUT = do_DELETE = handle_any


class Base(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(); self.addCleanup(self.tmp.cleanup); self.root = Path(self.tmp.name); self.card = self.root / 'card'; self.card.mkdir(); (self.root / 'data').mkdir(); self.server = FakeImmich(); self.addCleanup(self.server.server_close); self.addCleanup(self.server.shutdown)
    def photo(self, name, color='red', day='2026:03:04 05:06:07', rating=None):
        ex = Image.Exif(); ex[36867] = day
        if rating: ex[18246] = rating
        Image.new('RGB', (90, 60), color).save(self.card / name, exif=ex); return self.card / name


class ApiTests(Base):
    def setUp(self): super().setUp(); self.ledger = I.Ledger(self.root / 'data'); self.addCleanup(self.ledger.close); self.client = I.Client(self.server.url + '/api/', 'secret').connect()
    def test_copy_upload_stack_rate_album_and_repeat(self):
        self.photo('A.jpg', rating=4); (self.card / 'A.arw').write_bytes(b'raw' * 700000); (self.card / 'A.xmp').write_text('<x/>'); self.photo('B.jpg', 'blue'); (self.card / 'clip.mp4').write_bytes(b'v' * 10); (self.card / 'notes.txt').write_text('no')
        files = I.find_media(self.card); self.assertEqual(len(files), 4); self.server.fail_next = 1; dest = self.root / 'out'; marks = {E.norm(self.card / 'B.jpg'): (2, True)}
        r = I.ingest(files, self.client, self.ledger, dest, 'Trip', marks=marks, embedded=True); self.assertEqual((r.errors, r.copied, r.uploaded, r.stacked), ([], 4, 4, 1)); day = dest / '2026/2026-03-04'; self.assertTrue((day / 'A.xmp').exists()); self.assertEqual((day / 'A.arw').read_bytes(), (self.card / 'A.arw').read_bytes()); self.assertFalse(list(dest.rglob('*.part')))
        by = {a['originalFileName']: a for a in self.server.assets.values()}; self.assertEqual((by['A.jpg']['rating'], by['B.jpg']['rating'], by['B.jpg']['isFavorite']), (4, 2, True)); self.assertIn('sidecarData', by['A.arw']['fields']); self.assertNotIn('deviceId', by['A.jpg']['fields']); self.assertEqual(self.server.stacks, [[by['A.jpg']['id'], by['A.arw']['id']]]); self.assertEqual(len(self.server.albums['al1']['ids']), 4)
        r = I.ingest(files, self.client, self.ledger, dest); self.assertEqual((r.copied, r.already_copied, r.uploaded, r.duplicates), (0, 4, 0, 4)); self.assertEqual(self.ledger.pending(self.client.account, files), [])
    def test_name_collision_keeps_pair_together_and_originals(self):
        self.photo('A.jpg'); (self.card / 'A.arw').write_bytes(b'one'); dest = self.root / 'out'; I.ingest(I.find_media(self.card), ledger=self.ledger, dest=dest); self.photo('A.jpg', 'green'); (self.card / 'A.arw').write_bytes(b'two'); I.ingest(I.find_media(self.card), ledger=self.ledger, dest=dest); day = dest / '2026/2026-03-04'; self.assertEqual(sorted(p.name for p in day.iterdir()), ['A.arw', 'A.jpg', 'A_2.arw', 'A_2.jpg']); self.assertEqual((day / 'A.arw').read_bytes(), b'one'); self.assertEqual(len(I.find_media(self.card)), 2)
    def test_errors_cancel_and_versions(self):
        with self.assertRaisesRegex(I.ImmichError, 'API key'): I.Client(self.server.url, 'wrong').connect()
        with self.assertRaises(I.ImmichError): I.Client('http://127.0.0.1:1', 'x').connect()
        self.photo('A.jpg'); self.assertTrue(I.ingest(I.find_media(self.card), self.client, self.ledger, cancel=lambda: True).canceled); self.assertFalse(self.server.assets)
        self.server.major = 2; old = I.Client(self.server.url, 'secret').connect(); I.ingest(I.find_media(self.card), old, self.ledger); self.assertIn('deviceId', self.server.assets['a1']['fields'])
    def test_paging_trash_and_download(self):
        for i in range(5): self.photo(f'{i}.jpg', (i * 40, 0, 0))
        I.ingest(I.find_media(self.card), self.client, self.ledger)
        for major in (3, 4):
            self.server.major = major; c = I.Client(self.server.url, 'secret').connect(); seen = []; cursor = None
            while True:
                items, cursor = c.search({}, cursor=cursor, size=2); seen += [a['id'] for a in items]
                if not cursor: break
            self.assertEqual(len(set(seen)), 5); self.assertEqual(len(seen), 5)
        self.client.download('a1', self.root / 'x.jpg'); self.assertEqual((self.root / 'x.jpg').read_bytes(), self.server.assets['a1']['data']); self.client.trash(['a1']); r = I.ingest(I.find_media(self.card), self.client, self.ledger); self.assertEqual((r.in_trash, r.duplicates), (1, 4))
    @unittest.skipUnless(os.name == 'nt', 'Windows only')
    def test_key_is_encrypted_on_disk(self):
        c = I.Config(self.root / 'data'); c.api_key = 'secret'; c.save(); self.assertNotIn('secret', c.path.read_text()); self.assertEqual(I.Config(self.root / 'data').api_key, 'secret')


@unittest.skipUnless(os.environ.get('PHOTOSYNC_GUI_TEST') == '1', 'Requires display')
class GuiTests(Base):
    def test_import_library_and_shortcuts(self):
        import app
        for i in range(3): self.photo(f'{i}.jpg', (0, i * 60, 90)); (self.card / f'{i}.arw').write_bytes(bytes([i]) * 50)
        data = self.root / 'data'; c = I.Config(data); c['url'] = self.server.url; c.api_key = 'secret'; c.save(); original = E.Store
        with patch.object(E, 'Store', lambda base=data: original(base)): a = app.Studio()
        errors = []; a.report_callback_exception = lambda *x: errors.append(x); hub = a.immich
        def until(fn):
            end = time.monotonic() + 10
            while not fn():
                if time.monotonic() > end: self.fail('Timed out: ' + a.status.get())
                a.update(); time.sleep(.01)
        shots = os.environ.get('PHOTOSYNC_SHOTS')
        def shot(name):
            if shots:
                from PIL import ImageGrab
                a.attributes('-topmost', True); a.lift(); end = time.monotonic() + .6
                while time.monotonic() < end: a.update(); time.sleep(.01)
                x, y = a.winfo_rootx(), a.winfo_rooty(); ImageGrab.grab((x, y, x + a.winfo_width(), y + a.winfo_height())).save(Path(shots) / name)
        try:
            until(lambda: hub.client); a.j.set(str(self.card)); until(lambda: a.scan_valid and len(a.rows) == 3); shot('local.png'); before = a.pack_slaves()
            a.toggle_all(); hub.upload_selected(); a.update(); page = hub.import_page; self.assertEqual(hub.view, 'import'); self.assertEqual(len(page.selection[0]), 6); page.album.set('Trip'); shot('import.png'); page.start(); until(lambda: not page.active); self.assertEqual(len(self.server.assets), 6); self.assertEqual(len(self.server.stacks), 3); self.assertIsNone(page.selection)
            lib = hub.library; hub.show('library'); until(lambda: len(lib.items) == 6 and len(lib.images) == 6); lib.select_all(); lib.favorite(True); until(lambda: not lib.busy); self.assertTrue(all(x['isFavorite'] for x in self.server.assets.values())); shot('library.png')
            with patch.object(a, 'delete_dialog') as local, patch('immich_ui.messagebox.askyesno', return_value=True): lib.canvas.focus_force(); a.update(); lib.selected = {'a1'}; lib.canvas.event_generate('<Delete>'); until(lambda: not lib.busy and len(lib.items) == 5); local.assert_not_called()
            self.assertTrue(self.server.assets['a1']['trashed']); lib.selected = {'a2'}; lib.open(); a.update(); win = [w for w in a.winfo_children() if w.winfo_class() == 'Toplevel'][-1]; until(lambda: win.image); win.destroy()
            hub.show('local'); a.update(); self.assertEqual(set(map(str, a.pack_slaves())), set(map(str, before))); w = hub.settings(); a.update(); shot('settings.png'); w.destroy()
            self.photo('new.jpg', 'white'); os.utime(self.card / 'new.jpg', (time.time() - 60,) * 2); page.folders.insert('end', str(self.card)); hub.show('import'); page.sync(); until(lambda: len(self.server.assets) == 7 and not page.active); self.assertFalse(errors, errors)
        finally: a.close()


if __name__ == '__main__': unittest.main()
