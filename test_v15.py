import tempfile, unittest, struct
from pathlib import Path
from PIL import Image
import engine as E

class MetadataTests(unittest.TestCase):
    def setUp(self): self.tmp=tempfile.TemporaryDirectory(); self.root=Path(self.tmp.name)
    def tearDown(self): self.tmp.cleanup()
    def jpeg(self,rating=3,date='2026:11:30 12:34:56',name='DSC001.JPG'):
        p=self.root/name; ex=Image.Exif(); ex[18246]=rating; ex[36867]=date; Image.new('RGB',(40,30)).save(p,exif=ex); return p
    def test_rating_and_date(self):
        self.jpeg(5); r=E.camera_info(E.scan(self.root)[0]); self.assertEqual(r.rating,5); self.assertEqual(r.captured,'2026-11-30 12:34:56'); self.assertEqual(E.group_label(r,'Date'),'2026-11-30'); self.assertTrue(E.date_in_range(r,'2026-11-30','2026-11-30')); self.assertFalse(E.date_in_range(r,'2026-12-01','')); self.assertEqual(E.group_label(r,'Rating'),'5 stars')
    def test_sony_makernote_both_byte_orders(self):
        for order in ('<','>'):
            b=b'SONY DSC \x00\x00\x00'+struct.pack(order+'H',1)+struct.pack(order+'HHII',0x2002,4,1,4)+b'\0'*4
            self.assertEqual(E.sony_rating(b,order),4); self.assertIsNone(E.sony_rating(b[:15],order))
    def test_synthetic_raw_rating(self):
        p=self.root/'DSC001.ARW'; note=b'SONY DSC \x00\x00\x00'+struct.pack('<H',1)+struct.pack('<HHII',0x2002,4,1,5)+b'\0'*4
        p.write_bytes(b'II'+struct.pack('<HI',42,8)+struct.pack('<H',1)+struct.pack('<HHII',37500,7,len(note),26)+b'\0'*4+note)
        self.jpeg(0); r=E.camera_info(E.scan(self.root)[0]); self.assertEqual(r.rating,5); self.assertIn('Sony MakerNote',r.rating_source)
    def test_xmp_rating(self):
        self.assertEqual(E.xmp_rating(b'<rdf:Description xmp:Rating="4" />'),4); self.assertEqual(E.xmp_rating(b'<xmp:Rating>2</xmp:Rating>'),2); self.assertIsNone(E.xmp_rating(b'<xmp:Rating>-1</xmp:Rating>'))
    def test_local_override_and_reset(self):
        self.jpeg(4); r=E.camera_info(E.scan(self.root)[0]); store=E.Store(self.root/'data'); r.favorite=True; store.mark(r,False); r=E.camera_info(E.scan(self.root)[0]); store.apply(r); self.assertEqual(r.rating,4); self.assertTrue(r.favorite); r.rating=0; store.mark(r); r=E.camera_info(E.scan(self.root)[0]); store.apply(r); self.assertEqual(r.rating,0); self.assertEqual(r.camera_rating,4); self.assertEqual(r.rating_source,'Local override'); r.rating=r.camera_rating; store.mark(r,False); r=E.camera_info(E.scan(self.root)[0]); store.apply(r); self.assertEqual(r.rating,4); store.db.close()
    def test_unknown_capture_date(self):
        r=E.Photo('missing'); self.assertFalse(E.date_in_range(r,'2026-01-01','')); self.assertTrue(E.date_in_range(r,'','')); self.assertEqual(E.group_label(r,'Month'),'Unknown capture date')
    def test_size_group(self):
        r=E.Photo('s',stamps={'a':(55*1024**2,1),'b':(12*1024**2,2)}); self.assertEqual(E.photo_size(r),67*1024**2); self.assertEqual(E.group_label(r,'Size'),'50–99 MB')
