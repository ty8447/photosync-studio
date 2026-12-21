import tempfile, unittest
from pathlib import Path
from collections import Counter
import engine as E

class MixedSources(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory(); self.base=Path(self.tmp.name); self.a=self.base/'I'; self.b=self.base/'L'; self.a.mkdir(); self.b.mkdir()
    def tearDown(self): self.tmp.cleanup()
    def put(self,root,name):
        p=root/name; p.parent.mkdir(parents=True,exist_ok=True); p.write_bytes(b'synthetic'); return p
    def test_reported_inventory(self):
        # Recreate the exact reported counts, not the user's actual capture identities.
        for i in range(4020):
            sub=f'{100+i//500}MSDCF'; stem=f'DSC{i:05}'
            self.put(self.a if i<3638 else self.b,f'{sub}/{stem}.ARW')
            self.put(self.b if i<3638 else self.a,f'{sub}/{stem}.JPG')
        for i in range(4020,5334): self.put(self.b,f'108MSDCF/DSC{i:05}.JPG')
        self.put(self.b,'100MSDCF/.photosync-trash/old.ARW')
        rows,info=E.scan(self.a,self.b,diagnostics=True)
        self.assertEqual([(x['jpeg'],x['raw']) for x in info['sources']],[(382,3638),(4952,382)])
        self.assertEqual(info['eligible'],9354); self.assertEqual(Counter(x.status for x in rows),{'Paired':4020,'JPEG only':1314})
        self.assertEqual({p for x in rows for p in x.paths()},{p for root in (self.a,self.b) for p in root.rglob('*') if p.is_file() and '.photosync-trash' not in p.parts})
        rev=E.scan(self.b,self.a); self.assertEqual([(x.id,x.jpg,x.raw,x.status) for x in rows],[(x.id,x.jpg,x.raw,x.status) for x in rev])
    def test_one_source_same_folder(self):
        j=self.put(self.a,'x.JPG'); r=self.put(self.a,'x.ARW'); self.put(self.a,'nested/y.JPG')
        rows=E.scan(self.a,'',False); self.assertEqual(len(rows),1); self.assertEqual(rows[0].paths(),[j,r]); self.assertEqual(len(E.scan('',self.a)),2)
    def test_repeated_relative_directory(self):
        self.put(self.a,'100MSDCF/x.JPG'); self.put(self.b,'100MSDCF/x.ARW'); self.put(self.b,'101MSDCF/x.JPG'); self.put(self.a,'101MSDCF/x.ARW')
        self.assertEqual(Counter(x.status for x in E.scan(self.a,self.b)),{'Paired':2})
    def test_duplicate_candidates_no_pair(self):
        self.put(self.a,'100MSDCF/x.JPG'); self.put(self.b,'100MSDCF/x.JPG'); self.put(self.a,'100MSDCF/x.ARW')
        rows=E.scan(self.a,self.b); self.assertEqual(len(rows),3); self.assertTrue(all(x.status=='Ambiguous' for x in rows)); self.assertRaises(ValueError,E.plan_files,rows,'trash')
    def test_cross_format_delete_and_undo(self):
        j1=self.put(self.a,'x.JPG'); r1=self.put(self.b,'x.ARW'); j2=self.put(self.b,'y.JPG'); r2=self.put(self.a,'y.ARW'); sc=self.put(self.a,'y.xmp')
        store=E.Store(self.base/'state')
        try:
            rows=E.scan(self.a,self.b); store.execute(E.plan_files(rows,'trash','RAW'),'RAW only'); self.assertTrue(j1.exists() and j2.exists()); self.assertFalse(r1.exists() or r2.exists() or sc.exists()); store.undo(); self.assertTrue(all(p.exists() for p in (j1,r1,j2,r2,sc)))
            store.execute(E.plan_files(E.scan(self.a,self.b),'trash'),'Both'); self.assertFalse(any(p.exists() for p in (j1,r1,j2,r2,sc))); store.undo(); self.assertTrue(all(p.exists() for p in (j1,r1,j2,r2,sc)))
        finally: store.db.close()
    def test_overlap_and_empty(self):
        sub=self.a/'nested'; sub.mkdir(); self.assertRaises(ValueError,E.scan,self.a,sub); self.assertRaises(ValueError,E.scan,'','')
if __name__=='__main__': unittest.main()
