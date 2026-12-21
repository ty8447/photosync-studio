import tempfile, unittest
from pathlib import Path
from PIL import Image, ImageDraw
import engine as E

class TestEngine(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory(); self.root=Path(self.tmp.name); self.j=self.root/'jpeg'; self.r=self.root/'raw'; self.j.mkdir(); self.r.mkdir(); self.st=E.Store(self.root/'state')
    def tearDown(self): self.st.db.close(); self.tmp.cleanup()
    def file(self,p,data=b'example'): p.parent.mkdir(parents=True,exist_ok=True); p.write_bytes(data); return p
    def pair(self): return self.file(self.j/'DSC001.JPG'), self.file(self.r/'dsc001.ARW',b'raw data')
    def test_pair_and_outliers(self):
        self.pair(); self.file(self.j/'DSC002.jpg'); self.file(self.r/'DSC003.ARW'); rows=E.scan(self.j,self.r); self.assertEqual([r.status for r in rows],['Paired','JPEG only','RAW only'])
    def test_reused_name(self):
        self.file(self.j/'a'/'x.jpg'); self.file(self.j/'b'/'x.jpg'); self.file(self.r/'c'/'x.arw'); self.assertEqual({r.status for r in E.scan(self.j,self.r)},{'Ambiguous'}); self.file(self.r/'a'/'x.arw'); self.assertEqual([r.status for r in E.scan(self.j,self.r)].count('Paired'),1)
    def test_rename_sidecar_undo(self):
        j,r=self.pair(); x=self.file(r.with_suffix('.xmp')); rows=E.scan(self.j,self.r); rows[0].rating=4; self.st.mark(rows[0]); ops=E.plan_files(rows,'rename',prefix='Trip_'); self.assertEqual(len(ops),3); self.st.execute(ops,'Rename'); self.assertFalse(j.exists()); self.assertTrue(r.with_name('Trip_'+r.name).exists()); new=E.scan(self.j,self.r)[0]; self.st.apply(new); self.assertEqual(new.rating,4); self.st.undo(); self.assertTrue(j.exists() and r.exists() and x.exists())
    def test_jpeg_delete_only(self):
        j,r=self.pair(); rows=E.scan(self.j,self.r); self.st.execute(E.plan_files(rows,'trash','JPEG'),'Trash'); self.assertFalse(j.exists()); self.assertTrue(r.exists()); self.assertEqual(E.scan(self.j,self.r)[0].status,'RAW only'); self.st.undo(); self.assertTrue(j.exists())
    def test_pair_delete(self):
        j,r=self.pair(); self.st.execute(E.plan_files(E.scan(self.j,self.r),'trash'),'Trash'); self.assertEqual(E.scan(self.j,self.r),[]); self.st.undo(); self.assertTrue(j.exists() and r.exists())
    def test_collision_preflight(self):
        j,r=self.pair(); self.file(self.j/'P_DSC001.JPG'); row=next(x for x in E.scan(self.j,self.r) if x.raw); self.assertRaises(FileExistsError,E.plan_files,[row],'rename',prefix='P_'); self.assertTrue(j.exists() and r.exists())
    def test_changed_since_scan(self):
        j,r=self.pair(); rows=E.scan(self.j,self.r); j.write_bytes(b'changed'); self.assertRaises(ValueError,E.plan_files,rows,'trash')
    def test_move_and_copy(self):
        j,r=self.pair(); rows=E.scan(self.j,self.r); target=self.root/'export'; self.st.execute(E.plan_files(rows,'copy',destination=target),'Copy'); self.assertTrue(j.exists() and (target/'RAW'/r.name).exists()); self.st.undo(); self.assertFalse((target/'RAW'/r.name).exists()); self.st.execute(E.plan_files(rows,'move',destination=target),'Move'); self.assertFalse(j.exists()); self.st.undo(); self.assertTrue(j.exists())
    def test_undo_refuses_changed_file(self):
        j,r=self.pair(); ops=E.plan_files(E.scan(self.j,self.r),'trash'); self.st.execute(ops,'Trash'); Path(ops[0]['dst']).write_bytes(b'changed'); self.assertRaises(ValueError,self.st.undo); self.assertFalse(j.exists())
    def test_quality_similarity(self):
        p=self.j/'a.jpg'; q=self.j/'b.jpg'; t=self.j/'c.jpg'; im=Image.new('RGB',(400,300),'#37475a'); d=ImageDraw.Draw(im); d.rectangle((40,40,210,150),fill='white'); d.ellipse((225,130,340,245),fill='#cc7744'); im.save(p); im.save(q,quality=90); Image.new('RGB',(400,300),'#ff0000').save(t); a,b,c=[E.analyze(x) for x in (p,q,t)]; self.assertEqual(E.groups([a,b,c]),[[0,1]]); self.assertTrue(0<=a['score']<=100)
    def test_overlap(self): self.assertRaises(ValueError,E.scan,self.j,self.j)
    def test_ambiguous_block(self):
        self.file(self.j/'a'/'x.jpg'); self.file(self.j/'b'/'x.jpg'); self.file(self.r/'c'/'x.arw'); self.assertRaises(ValueError,E.plan_files,E.scan(self.j,self.r),'trash')

if __name__=='__main__': unittest.main()
