import io, struct, tempfile, unittest
from pathlib import Path
from PIL import Image
import engine as E


def note(rating,order='<'):
    return b'SONY DSC \0\0\0'+struct.pack(order+'H',1)+struct.pack(order+'HHII',0x2002,4,1,rating)+b'\0'*4

def tiff(rating,standard=0,order='<'):
    # IFD0 -> EXIF sub-IFD -> Sony MakerNote, plus standard rating in IFD0.
    return (b'II' if order=='<' else b'MM')+struct.pack(order+'HI',42,8)+struct.pack(order+'H',2)+struct.pack(order+'HHII',34665,4,1,38)+struct.pack(order+'HHI',18246,3,1)+struct.pack(order+'H',standard)+b'\0\0'+b'\0'*4+struct.pack(order+'H',1)+struct.pack(order+'HHII',37500,7,len(note(rating,order)),56)+b'\0'*4+note(rating,order)

def jpeg(path,rating,standard=0,xmp=None,order='<'):
    im=io.BytesIO(); Image.new('RGB',(64,48)).save(im,format='JPEG'); data=im.getvalue()
    payload=b'Exif\0\0'+tiff(rating,standard,order)
    seg=lambda p:b'\xff\xe1'+struct.pack('>H',len(p)+2)+p
    extra=seg(b'http://ns.adobe.com/xap/1.0/\0'+f'<rdf:Description xmp:Rating="{xmp}"/>'.encode()) if xmp is not None else b''
    path.write_bytes(data[:2]+seg(payload)+extra+data[2:])

class RatingRegression(unittest.TestCase):
    def setUp(self): self.tmp=tempfile.TemporaryDirectory(); self.root=Path(self.tmp.name)
    def tearDown(self): self.tmp.cleanup()
    def test_jpeg_native_makernote_and_xmp(self):
        p=self.root/'a.jpg'; jpeg(p,0,0,4); m=E.capture_metadata(str(p),E.stamp(p)); self.assertEqual(m[0x2002],0); self.assertEqual(E.embedded_rating(m),(4,'Embedded XMP'))
    def test_jpeg_big_endian_makernote(self):
        p=self.root/'a.jpg'; jpeg(p,3,0,order='>'); self.assertEqual(E.embedded_rating(E.capture_metadata(str(p),E.stamp(p))),(3,'Sony MakerNote'))
    def test_pair_max_and_per_file_diagnostics(self):
        j=self.root/'a.jpg'; r=self.root/'a.arw'; jpeg(j,2); r.write_bytes(tiff(5)); row=E.camera_info(E.scan(self.root)[0]); self.assertEqual(row.rating,5); self.assertEqual(row.file_ratings[str(j)][0],2); self.assertEqual(row.file_ratings[str(r)][0],5)
        jpeg(j,5); r.write_bytes(tiff(1)); E.capture_metadata.cache_clear(); row=E.camera_info(E.scan(self.root)[0]); self.assertEqual(row.rating,5); self.assertIn('JPG',row.camera_rating_source)
    def test_zero_cannot_mask_standard_or_percent(self):
        self.assertEqual(E.embedded_rating({0x2002:0,18246:4}),(4,'EXIF')); self.assertEqual(E.embedded_rating({0x2002:0,18249:100}),(5,'EXIF percent')); self.assertEqual(E.embedded_rating({}),(None,''))
    def test_existing_marks_and_reimport(self):
        j=self.root/'a.jpg'; r=self.root/'a.arw'; jpeg(j,2); r.write_bytes(tiff(5)); row=E.camera_info(E.scan(self.root)[0]); store=E.Store(self.root/'data')
        try:
            row.rating=0; row.favorite=True; row.flag='Pick'; store.mark(row); row=E.camera_info(E.scan(self.root)[0]); store.apply(row); self.assertEqual(row.rating,0); self.assertEqual(row.camera_rating,5)
            store.clear_rating_overrides([row]); row=E.camera_info(E.scan(self.root)[0]); store.apply(row); self.assertEqual(row.rating,5); self.assertTrue(row.favorite); self.assertEqual(row.flag,'Pick')
            row.rating=3; store.mark(row); self.assertEqual(store.db.execute('select rating from marks order by path').fetchall(),[(3,),(3,)])
        finally: store.db.close()
    def test_raw_local_override_not_hidden_by_jpeg_flag(self):
        j=self.root/'a.jpg'; r=self.root/'a.arw'; jpeg(j,2); r.write_bytes(tiff(5)); row=E.camera_info(E.scan(self.root)[0]); store=E.Store(self.root/'data')
        try:
            store.db.execute('insert into marks values(?,?,?,?,?)',(E.norm(j),2,0,'',0)); store.db.execute('insert into marks values(?,?,?,?,?)',(E.norm(r),3,1,'Pick',1)); store.db.commit(); store.apply(row); self.assertEqual(row.rating,3); self.assertTrue(row.favorite)
        finally: store.db.close()
    def test_truncated_metadata_does_not_erase_rating(self):
        # Valid APP1 rating followed by a broken segment; preserve already decoded metadata.
        p=self.root/'a.jpg'; jpeg(p,4); data=p.read_bytes(); p.write_bytes(data[:2+2+2+6+len(tiff(4))]+b'\xff\xe1\xff\xffbroken'); self.assertEqual(E.embedded_rating(E.jpeg_metadata(p)),(4,'Sony MakerNote'))
