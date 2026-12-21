import unittest,tempfile,os,errno,struct
from pathlib import Path
from unittest.mock import patch
from PIL import Image
import engine as E

class V14(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory(); self.root=Path(self.tmp.name); self.a=self.root/'a'; self.b=self.root/'b'; self.a.mkdir(); self.b.mkdir()
    def tearDown(self): self.tmp.cleanup()
    def put(self,root,name,data=b'test'):
        p=root/name; p.parent.mkdir(parents=True,exist_ok=True); p.write_bytes(data); return p
    def test_reused_names_resolved_by_capture(self):
        j1=self.put(self.a,'100/x.JPG'); j2=self.put(self.a,'101/x.JPG'); r1=self.put(self.b,'103/x.ARW'); r2=self.put(self.b,'104/x.ARW')
        values={str(j1):{36867:'2026:11:01 10:00:00',34855:100},str(j2):{36867:'2026:11:02 10:00:00',34855:100},str(r1):{36867:'2026:11:02 10:00:00',34855:100},str(r2):{36867:'2026:11:01 10:00:00',34855:100}}
        with patch.object(E,'capture_metadata',side_effect=lambda p,v:values[p]): rows=E.scan(self.a,self.b,smart=True)
        self.assertEqual({(r.jpg,r.raw) for r in rows},{(j1,r2),(j2,r1)}); self.assertTrue(all('EXIF' in r.match for r in rows))
    def test_conflicting_relative_folder(self):
        j=self.put(self.a,'100/x.JPG'); other=self.put(self.a,'101/x.JPG'); r=self.put(self.b,'100/x.ARW')
        with patch.object(E,'capture_metadata',side_effect=lambda p,v:{36867:'2026:01:01 00:00:00' if p==str(r) else '2026:02:01 00:00:00',34855:100}): rows=E.scan(self.a,self.b,smart=True)
        self.assertEqual(len(rows),3); self.assertTrue(all(x.status=='Ambiguous' for x in rows))
    def test_nonunique_metadata_not_forced(self):
        self.put(self.a,'100/x.JPG'); self.put(self.a,'100/x.jpeg'); self.put(self.b,'100/x.ARW')
        with patch.object(E,'capture_metadata',return_value={36867:'2026:01:01 00:00:00',34855:100}): rows=E.scan(self.a,self.b,smart=True)
        self.assertEqual(len(rows),3); self.assertTrue(all(x.status=='Ambiguous' for x in rows))
    def test_tiff_capture_parser(self):
        # Synthetic little-endian TIFF/ARW: IFD0 points at EXIF IFD with timestamp and ISO.
        date=b'2026:11:01 10:12:13\0'; data=b'II'+struct.pack('<HI',42,8)+struct.pack('<H',1)+struct.pack('<HHII',34665,4,1,26)+struct.pack('<I',0)+struct.pack('<H',2)+struct.pack('<HHII',36867,2,len(date),56)+struct.pack('<HHI',34855,3,1)+struct.pack('<HH',400,0)+struct.pack('<I',0)+date
        r=self.put(self.a,'a.ARW',data); self.assertEqual(E.raw_exif(r),{36867:'2026:11:01 10:12:13',34855:400})
    def test_direct_delete_does_not_quarantine(self):
        j=self.put(self.a,'x.JPG'); r=self.put(self.b,'x.ARW'); sc=self.put(self.b,'x.xmp'); ops=E.plan_files(E.scan(self.a,self.b),'permanent','RAW')
        deleted,errors=E.permanent_delete(ops); self.assertEqual(len(deleted),2); self.assertFalse(errors); self.assertTrue(j.exists()); self.assertFalse(r.exists() or sc.exists()); self.assertFalse((self.b/'.photosync-trash').exists())
    def test_permanent_plan_refuses_changed_file(self):
        j=self.put(self.a,'x.JPG'); ops=E.plan_files(E.scan(self.a),'permanent','JPEG'); j.write_bytes(b'changed'); self.assertRaises(ValueError,E.permanent_delete,ops); self.assertTrue(j.exists())
    def test_write_protection_preserves_file(self):
        j=self.put(self.a,'x.JPG'); ops=E.plan_files(E.scan(self.a),'permanent','JPEG')
        with patch.object(Path,'unlink',side_effect=OSError(errno.EROFS,'read only')): deleted,errors=E.permanent_delete(ops)
        self.assertFalse(deleted); self.assertIn('write-protected',errors[0]); self.assertTrue(j.exists())
    def test_duplicate_detection_across_names_extensions(self):
        j=self.put(self.a,'x.JPG',b'aaa'); j2=self.put(self.b,'y.jpeg',b'aaa'); j3=self.put(self.b,'z.JPG',b'bbb'); self.put(self.a,'x.ARW',b'aaa'); groups,errors=E.exact_duplicates(E.scan(self.a,self.b)); self.assertEqual(len(groups),1); self.assertEqual({p for _,p in groups[0]},{str(j),str(j2)}); self.assertFalse(errors)
    def test_folder_snapshot(self):
        self.put(self.a,'x.JPG'); _,info=E.scan(self.a,diagnostics=True); self.assertFalse(E.folders_changed(info['directory_stamps'])); old=self.a.stat().st_mtime_ns; os.utime(self.a,ns=(old+1000000000,old+1000000000)); self.assertTrue(E.folders_changed(info['directory_stamps']))
    def test_verify_visual_advisory(self):
        j=self.put(self.a,'x.JPG'); r=self.put(self.b,'x.ARW'); row=E.scan(self.a,self.b)[0]
        with patch.object(E,'capture_metadata',return_value={36867:'2026:01:01 00:00:00',34855:100}),patch.object(E,'image_open',return_value=Image.new('RGB',(50,50),'red')):
            result,conflict=E.verify_pair(row)
        self.assertIn('EXIF corroborated',result); self.assertIn('visual similar',result); self.assertFalse(conflict)
    def test_jpeg_orientation_after_fast_decode(self):
        p=self.a/'rotate.JPG'; ex=Image.Exif(); ex[274]=6; Image.new('RGB',(1800,900),'blue').save(p,exif=ex); im=E.image_open(p,(240,140)); self.assertEqual(im.size,(70,140))
if __name__=='__main__': unittest.main()
