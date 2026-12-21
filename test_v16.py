import tempfile, unittest, json, time
from pathlib import Path
from unittest.mock import patch
from types import SimpleNamespace
from PIL import Image, ImageDraw
import engine as E

class V16(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory(); self.root=Path(self.tmp.name); self.src=self.root/'src'; self.dest=self.root/'dest'; self.src.mkdir(); self.dest.mkdir()
        self.store=E.Store(self.root/'store')
    def tearDown(self): self.store.db.close(); self.tmp.cleanup()
    def put(self,root,name,data=b'photo'):
        p=root/name; p.parent.mkdir(parents=True,exist_ok=True); p.write_bytes(data); return p
    def test_signature_and_skip(self):
        a=self.put(self.src,'a.jpg',b'abc'); b=self.put(self.src,'b.jpg',b'abc'); self.put(self.dest,'JPEG/a.jpg',b'abc'); self.put(self.dest,'JPEG/b.jpg',b'xyz')
        ops,cs=E.inspect_transfer(E.scan(self.src),'move','Both',self.dest); self.assertEqual([c['identical'] for c in cs],[True,False]); self.assertEqual(E.resolve_transfer(ops,cs,'skip'),([],[])); self.assertTrue(a.exists() and b.exists())
    def test_rename_pair_and_sidecar_reserve_future_names(self):
        a=self.put(self.src,'a.jpg'); r=self.put(self.src,'a.nef'); self.put(self.src,'a.xmp'); self.put(self.src,'a_2.jpg'); self.put(self.dest,'JPEG/a.jpg',b'different'); self.put(self.dest,'RAW/a_3.xmp',b'old')
        ops,cs=E.inspect_transfer(E.scan(self.src),'move','Both',self.dest); _,plan=E.resolve_transfer(ops,cs,'rename'); self.assertEqual({Path(o['dst']).name for o in plan},{'a_4.jpg','a_4.nef','a_4.xmp','a_2.jpg'}); self.store.execute(plan,'Move'); self.store.undo(); self.assertTrue(a.exists() and r.exists())
    def test_replace_destination_two_undo_batches(self):
        a=self.put(self.src,'a.jpg',b'new'); old=self.put(self.dest,'JPEG/a.jpg',b'old'); r=self.put(self.src,'a.arw',b'new raw'); oldraw=self.put(self.dest,'RAW/a.arw',b'old raw'); x=self.put(self.dest,'RAW/a.xmp',b'old metadata'); ops,cs=E.inspect_transfer(E.scan(self.src),'move','Both',self.dest); backups,plan=E.resolve_transfer(ops,cs,'replace'); self.assertEqual(len(backups),3); self.store.execute(backups,'Backup'); self.store.execute(plan,'Move'); self.assertEqual(old.read_bytes(),b'new'); self.assertFalse(x.exists()); self.assertEqual(len(self.store.purge_targets([self.src])),3); self.store.undo(); self.store.undo(); self.assertEqual(old.read_bytes(),b'old'); self.assertEqual(oldraw.read_bytes(),b'old raw'); self.assertTrue(a.exists() and r.exists() and x.exists())
    def test_keep_existing_guard(self):
        a=self.put(self.src,'a.jpg',b'new'); r=self.put(self.src,'a.arw'); old=self.put(self.dest,'JPEG/a.jpg',b'old'); ops,cs=E.inspect_transfer(E.scan(self.src),'move','Both',self.dest); _,plan=E.resolve_transfer(ops,cs,'keep_existing'); self.assertEqual(len(plan),1); old.write_bytes(b'changed'); self.assertRaises(ValueError,self.store.execute,plan,'Move'); self.assertTrue(a.exists()); old.write_bytes(b'old'); ops,cs=E.inspect_transfer(E.scan(self.src),'move','Both',self.dest); _,plan=E.resolve_transfer(ops,cs,'keep_existing'); self.store.execute(plan,'Move'); self.assertFalse(a.exists()); self.assertTrue(r.exists()); self.store.undo(); self.assertTrue(a.exists())
    def test_selected_name_collision(self):
        self.put(self.src,'1/a.jpg'); self.put(self.src,'2/a.jpg'); ops,cs=E.inspect_transfer(E.scan(self.src),'copy','Both',self.dest); self.assertTrue(cs[0]['queued']); self.assertRaises(ValueError,E.resolve_transfer,ops,cs,'replace'); _,plan=E.resolve_transfer(ops,cs,'rename'); self.assertEqual(len({o['dst'] for o in plan}),2)
    def test_external_batch_and_max_rating(self):
        j=self.put(self.src,'a.jpg'); r=self.put(self.src,'a.cr3'); E.clear_metadata_cache()
        data=[{'SourceFile':str(j),'IFD0:Make':'Canon','IFD0:Rating':2,'XMP-xmp:Rating':4,'ExifIFD:DateTimeOriginal':'2026:11:30 12:00:00'},{'SourceFile':str(r),'Canon:Rating':5,'ExifIFD:DateTimeOriginal':'2026:11:30 12:00:00','IFD0:Orientation':1}]
        with patch.object(E,'exiftool_path',return_value='exiftool'),patch.object(E.subprocess,'run',return_value=SimpleNamespace(stdout=json.dumps(data).encode())) as proc:
            status=E.load_external_metadata([j,r]); E.load_external_metadata([j,r]); self.assertEqual(proc.call_count,1); self.assertIn('0 of 2',status); row=E.camera_info(E.scan(self.src)[0]); self.assertEqual(row.rating,5); self.assertEqual(row.file_ratings[str(j)][0],4)
        E.clear_metadata_cache()
    def test_cross_brand_metadata_normalization(self):
        for brand in ('Canon','Nikon','FujiFilm','Sony','Panasonic','Olympus'):
            m=E.normalize_external({f'{brand}:Rating':4,'IFD0:Rating':0,'IFD0:Orientation':6,'ExifIFD:SubSecTimeOriginal':'025','ExifIFD:FNumber':4}); self.assertEqual(E.embedded_rating(m),(4,brand)); self.assertEqual(m[274],6); self.assertEqual(m[37521],'025')
    def test_burst_and_different_scene(self):
        image=Image.new('RGB',(640,480),'#2b5d72'); d=ImageDraw.Draw(image); d.rectangle((90,70,350,260),fill='white'); d.ellipse((385,230,550,420),fill='orange')
        rows=[]; meta=[]
        for i in range(6):
            p=self.src/f'{i}.jpg'; ex=Image.Exif(); ex[36867]='2026:11:30 12:00:00' if i<4 else f'2026:11:30 12:0{i}:00'; ex[37521]=str(i*2); ex[274]=6 if i==3 else 1; ex[272]='Test'; (Image.new('RGB',(640,480),'red') if i==2 else image).save(p,exif=ex); rows.append(E.analyze(p)); meta.append(E.capture_metadata(str(p),E.stamp(p)))
        groups=E.burst_groups(rows,meta); self.assertIn(('Burst',[0,1]),groups); self.assertFalse(any(kind=='Burst' and (2 in g or 3 in g or 4 in g) for kind,g in groups)); self.assertIn(('Similar',[4,5]),groups)
    def test_collection_cache_and_cancel(self):
        for i in range(3):
            ex=Image.Exif(); ex[36867]='2026:11:30 12:00:00'; Image.new('RGB',(100,60),'blue').save(self.src/f'{i}.jpg',exif=ex)
        rows=E.scan(self.src); E.cached_analysis.cache_clear(); value=E.analyze_collection(rows); self.assertEqual(value[1],[('Burst',[0,1,2])]); before=E.cached_analysis.cache_info().hits; E.analyze_collection(rows); self.assertGreaterEqual(E.cached_analysis.cache_info().hits-before,3); self.assertIsNone(E.analyze_collection(rows,canceled=lambda:True))
    def test_unique_same_folder_conflicting_metadata(self):
        j=self.put(self.src,'a.jpg'); r=self.put(self.src,'a.nef')
        with patch.object(E,'capture_metadata',side_effect=lambda p,v:{36867:'2026:01:01 00:00:00' if p==str(j) else '2026:01:02 00:00:00'}):
            self.assertEqual({x.status for x in E.scan(self.src,smart=True)},{'JPEG only','RAW only'})
