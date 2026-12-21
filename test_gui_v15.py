"""Optional GUI smoke test: python test_gui_v15.py (requires display)."""
import os, tempfile, time, unittest
from pathlib import Path
from PIL import Image

@unittest.skipUnless(os.environ.get('PHOTOSYNC_GUI_TEST')=='1','Set PHOTOSYNC_GUI_TEST=1 for display-dependent tests')
class GUI(unittest.TestCase):
    def test_browse(self):
        with tempfile.TemporaryDirectory() as tmp:
            import app, engine as E
            E.DATA=Path(tmp)/'appdata'
            original=E.Store
            E.Store=lambda base=E.DATA:original(base)
            root=Path(tmp)/'photos'; root.mkdir(); ex=Image.Exif(); ex[36867]='2026:11:30 12:00:00'; ex[18246]=4
            sample=root/'0000.jpg'; Image.new('RGB',(100,70),(30,80,150)).save(sample,exif=ex); data=sample.read_bytes()
            for i in range(1,4000): (root/f'{i:04}.jpg').write_bytes(data)
            # A synthetic ARW is used only to test navigation and format selection, not decoding.
            (root/'0000.arw').write_bytes(b'not a real ARW')
            a=app.Studio(); a.auto_scan.set(False); a.geometry('1400x850'); errors=[]; a.report_callback_exception=lambda *x:errors.append(x)
            def pump(n=12):
                for _ in range(n): a.update(); time.sleep(.025)
            try:
                a.j.set(str(root)); a.finish_scan(a.scan_work(a.args(),True),a.args(),True); pump(); self.assertEqual(len(a.visible),4000); self.assertEqual(a.rows[0].rating,4); self.assertLess(len(a.list_drawn),30)
                a.select_photo(a.visible[2].id); a.select_photo(a.visible[6].id,1); self.assertEqual(len(a.multi),5); a.toggle(a.visible[4].id); self.assertEqual(len(a.checked),5); a.toggle(a.visible[5].id); self.assertFalse(a.checked)
                a.select_photo(a.visible[0].id); a.switch_format(); self.assertEqual(a.preview_format,'RAW'); a.switch_format(); self.assertEqual(a.preview_format,'JPEG'); a.full(); pump(); v=next(w for w in a.winfo_children() if isinstance(w,app.Viewer)); v.switch_format(); self.assertEqual(v.format,'RAW'); v.destroy()
                a.view_mode.set('Tiles'); a.switch_view(); pump(); a.tile_canvas.yview_moveto(.65); pump(40); self.assertLess(len(a.drawn),50); self.assertTrue(all(a.visible_index[i]>2400 for i in a.drawn)); self.assertTrue(any(i in a.thumb_base for i in a.drawn))
                # Real canvas click on a fully visible tile, then on its checkbox.
                c=a.tile_canvas; top=c.canvasy(0); bottom=top+c.winfo_height(); rid=next(i for i in a.drawn if top<=a.tile_positions[i][1] and a.tile_positions[i][1]+a.tile_positions[i][3]<=bottom); x,y,w,h=a.tile_positions[rid]; cy=int(y-top)
                c.event_generate('<Motion>',x=int(x+w/2),y=cy+55); c.event_generate('<Button-1>',x=int(x+w/2),y=cy+55); pump(); self.assertEqual(a.current.id,rid)
                c.event_generate('<Motion>',x=int(x+16),y=cy+16); c.event_generate('<Button-1>',x=int(x+16),y=cy+16); pump(); self.assertIn(rid,a.checked)
                a.group_mode.set('Date'); a.refresh(True); pump(); self.assertEqual(len(a.group_headers),1); a.date_start='2026-12-01'; a.refresh(True); pump(); self.assertEqual(len(a.visible),0); a.clear_dates(); pump(); self.assertEqual(len(a.visible),4000)
                a.histogram_window(); a.pin_hist.set(True); a.nav(1); pump(); self.assertTrue(a.hist_win.winfo_exists()); self.assertTrue(a.tonal); self.assertTrue(a.preview.find_all()); self.assertTrue(list(a.thumb_disk.glob('*.jpg'))); self.assertFalse(errors,errors)
            finally:
                a.close(); E.Store=original
if __name__=='__main__': unittest.main()
