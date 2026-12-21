import os, tempfile, time, unittest, json
from pathlib import Path
from unittest.mock import patch
from PIL import Image

@unittest.skipUnless(os.environ.get('PHOTOSYNC_GUI_TEST')=='1','Requires display')
class GUI16(unittest.TestCase):
    def test_auto_scan_and_layout(self):
        import app, engine as E, tkinter as tk
        from tkinter import ttk
        with tempfile.TemporaryDirectory() as tmp:
            tmp=Path(tmp); p=tmp/'j'; q=tmp/'r'; p.mkdir(); q.mkdir(); data=tmp/'data'; data.mkdir()
            for i in range(4):
                ex=Image.Exif(); ex[18246]=i+1; ex[36867]=f'2026:11:{29+i//2:02} 10:00:00'; Image.new('RGB',(120,80),'blue').save(p/f'{i}.jpg',exif=ex); (q/f'{i}.arw').write_bytes(b'fake RAW')
            (data/'settings.json').write_text(json.dumps({'source1':str(p),'source2':str(q),'auto_scan':True,'group_mode':'Date','view_mode':'Tiles'}))
            original=E.Store; E.Store=lambda base=data:original(base); a=app.Studio(); errors=[]; a.report_callback_exception=lambda *x:errors.append(x)
            def until(fn,timeout=10):
                end=time.monotonic()+timeout
                while time.monotonic()<end:
                    a.update(); time.sleep(.025)
                    if fn(): return
                self.fail('Timed out: '+a.status.get())
            try:
                until(lambda:a.scan_valid and len(a.rows)==4 and bool(a.drawn)); self.assertIn('Comparison complete',a.status.get()); self.assertEqual(len(a.tile_bands),4)
                heads=[v for v in a.tile_bands if v[2]]; self.assertEqual(len(heads),2); self.assertEqual(len(a.tile_canvas.find_withtag('header:'+str(heads[0][0]))),2)
                r=a.visible[0]; x,y,w,h=a.tile_positions[r.id]; coords=a.tile_canvas.coords(a.tile_canvas.find_withtag('rating:'+r.id)[0]); self.assertGreater(min(coords[1::2]),y+80); self.assertGreater(min(coords[0::2]),x+w-85)
                until(lambda:len(a.preview.find_withtag('preview-rating'))==5); self.assertEqual(a.rating_buttons[r.rating].cget('style'),'Panel.Accent.TButton'); self.assertEqual(ttk.Style(a).lookup('Panel.TButton','background'),app.PANEL)
                a.export_dialog(); a.update(); win=next(w for w in a.winfo_children() if isinstance(w,tk.Toplevel) and w.title()=='Export / Lightroom'); win.geometry('750x380'); a.update(); label=win.winfo_children()[0].winfo_children()[1]; self.assertGreater(int(label.cget('wraplength')),600); win.geometry('340x250'); a.update(); self.assertLess(int(label.cget('wraplength')),340); win.destroy()
                a.auto_scan.set(False); a.j.set(str(p)); self.assertIn('Click Compare folders',a.status.get()); self.assertFalse(a.scan_valid); a.auto_scan.set(True); a.schedule_auto(); until(lambda:a.scan_valid); self.assertFalse(errors,errors)
            finally: a.close(); E.Store=original
