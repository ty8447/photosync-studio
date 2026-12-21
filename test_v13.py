import json, os, tempfile, unittest, time
from pathlib import Path
from unittest.mock import patch
import engine as E

class FastQuarantine(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory(); self.root=Path(self.tmp.name); self.src=self.root/'card'; self.src.mkdir(); self.state=self.root/'state'; self.st=E.Store(self.state)
    def tearDown(self): self.st.db.close(); self.tmp.cleanup()
    def make(self,name,size=4):
        p=self.src/name
        with p.open('wb') as f: f.truncate(size)
        return p
    def test_large_files_no_payload_io_and_undo(self):
        a=self.make('a.ARW',128*1024**2); b=self.make('a.JPG',16*1024**2); c=self.make('a.xmp')
        ops=E.plan_files(E.scan(self.src),'trash')
        with patch.object(E,'digest',side_effect=AssertionError('payload hashing')),patch.object(E.shutil,'copyfileobj',side_effect=AssertionError('payload copy')):
            self.st.execute(ops,'Trash'); self.assertFalse(any(p.exists() for p in (a,b,c))); self.st.undo()
        self.assertEqual(a.stat().st_size,128*1024**2); self.assertTrue(b.exists() and c.exists())
    def test_failed_native_move_never_copies(self):
        a=self.make('a.ARW'); ops=E.plan_files(E.scan(self.src),'trash')
        with patch.object(E.os,'rename' if os.name=='nt' else 'link',side_effect=OSError('blocked')),patch.object(E.shutil,'copyfileobj',side_effect=AssertionError('payload copy')):
            with self.assertRaises(OSError): self.st.execute(ops,'Trash')
        self.assertTrue(a.exists()); self.st.undo()
    def test_interrupted_after_move(self):
        a=self.make('a.ARW'); ops=E.plan_files(E.scan(self.src),'trash')
        with patch.object(self.st,'update',side_effect=RuntimeError('interrupted')):
            with self.assertRaises(RuntimeError): self.st.execute(ops,'Trash')
        self.assertFalse(a.exists()); self.st.db.close(); self.st=E.Store(self.state); self.st.undo(); self.assertTrue(a.exists())
    def test_legacy_history_migration_and_undo(self):
        a=self.make('a.ARW'); o=E.plan_files(E.scan(self.src),'trash')[0]; o.pop('fast'); E.transfer(a,Path(o['dst'])); o.update(state='done',after=E.stamp(Path(o['dst'])))
        self.st.db.close(); legacy=self.root/'legacy'; legacy.mkdir(); (legacy/'undo.json').write_text(json.dumps([{'label':'Legacy','time':'2026','ops':[o]}])); self.st=E.Store(legacy)
        self.assertEqual(len(self.st.history()),1); self.st.undo(); self.assertTrue(a.exists()); self.st.db.close(); self.st=E.Store(legacy); self.assertEqual(self.st.history(),[]); self.assertTrue((legacy/'undo.json').exists())
    def test_purge_and_undo_other_files(self):
        a=self.make('a.ARW'); b=self.make('b.JPG'); self.st.execute(E.plan_files(E.scan(self.src),'trash'),'Trash'); targets=self.st.purge_targets([self.src]); self.assertEqual(len(targets),2); self.st.purge(targets[:1]); self.st.undo(); self.assertEqual(sum(p.exists() for p in (a,b)),1)
    def test_interrupted_purge(self):
        a=self.make('a.ARW'); self.st.execute(E.plan_files(E.scan(self.src),'trash'),'Trash'); o=self.st.purge_targets([self.src])[0]; o['state']='purging'
        with self.st.db: self.st.update(o)
        Path(o['dst']).unlink(); self.assertEqual(self.st.purge_targets([self.src]),[]); self.st.undo(); self.assertFalse(a.exists())
    def test_collision_after_plan(self):
        a=self.make('a.ARW'); o=E.plan_files(E.scan(self.src),'trash')[0]; b=Path(o['dst']); b.parent.mkdir(parents=True); b.write_bytes(b'other')
        with self.assertRaises(FileExistsError): self.st.execute([o],'Trash')
        self.assertTrue(a.exists()); self.assertEqual(b.read_bytes(),b'other')
    @unittest.skipIf(os.name=='nt','Windows symlink privileges vary')
    def test_redirected_quarantine(self):
        self.make('a.ARW'); dest=self.root/'other'; dest.mkdir(); (self.src/'.photosync-trash').symlink_to(dest,target_is_directory=True)
        with self.assertRaises(ValueError): E.plan_files(E.scan(self.src),'trash')
    def test_large_batch(self):
        for i in range(1000): self.make(f'DSC{i:05}.ARW')
        t=time.monotonic(); ops=E.plan_files(E.scan(self.src),'trash'); self.st.execute(ops,'Trash'); self.assertEqual(len(self.st.history()[0]['ops']),1000); self.st.undo(); self.assertEqual(len(E.scan(self.src)),1000); print(f'\n1000-file scan, quarantine, undo and rescan: {time.monotonic()-t:.2f}s')

if __name__=='__main__': unittest.main()
