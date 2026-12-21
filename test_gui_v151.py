"""Display-dependent regressions for v1.5.1. PHOTOSYNC_GUI_TEST=1 python test_gui_v151.py."""
import unittest.mock
import os, tempfile, time, unittest
from pathlib import Path
from unittest.mock import patch
from PIL import Image

@unittest.skipUnless(os.environ.get('PHOTOSYNC_GUI_TEST')=='1','Requires display')
class Interactions(unittest.TestCase):
    @unittest.mock.patch("tkinter.Menu.tk_popup")  # Native menus wait for a click on Windows.
    def test_interactions(self,_popup):
        import app, engine as E
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp)/'photos'; root.mkdir(); ex=Image.Exif(); ex[18246]=4
            for i in range(8): Image.new('RGB',(100,80),(i*15,60,90)).save(root/f'Photo {i}.jpg',exif=ex)
            (root/'Photo 0.arw').write_bytes(b'synthetic RAW')
            orig=E.Store; E.Store=lambda base=Path(tmp)/'data':orig(base)
            a=app.Studio(); a.geometry('1400x850'); a.auto_scan.set(False); errors=[]; a.report_callback_exception=lambda *x:errors.append(x)
            def pump(n=8):
                for _ in range(n): a.update(); time.sleep(.025)
            try:
                pump(); self.assertTrue(a.empty_list.winfo_ismapped()); a.j.set(str(root)); a.finish_scan(a.scan_work(a.args(),True),a.args(),True); pump(25)
                ids=[r.id for r in a.visible]; self.assertEqual(a.current.rating,4); self.assertIn('embedded rating: 4/5',a.details.get()); self.assertIn(ids[0],a.thumbs)
                a.view_mode.set('Tiles'); a.switch_view(); pump(); c=a.tile_canvas
                def pos(rid,dx,dy):
                    x,y,w,h=a.tile_positions[rid]; return int(x+dx(w)),int(y+dy(h)-c.canvasy(0))
                def click(rid,dx,dy,state=0):
                    x,y=pos(rid,dx,dy); c.event_generate('<ButtonPress-1>',x=x,y=y,state=state); c.event_generate('<ButtonRelease-1>',x=x,y=y,state=state); pump()
                # No Motion event, and force a thumbnail redraw immediately before clicking.
                a.paint_tile(ids[1]); stars=c.find_withtag('rating:'+ids[1]); self.assertEqual(len(stars),5); self.assertEqual(sum(c.itemcget(i,'fill')=='#efc66b' for i in stars),4); click(ids[1],lambda w:w/2,lambda h:55); self.assertEqual(a.current.id,ids[1]); self.assertFalse(a.checked)
                click(ids[2],lambda w:w/2,lambda h:125,4); self.assertEqual(a.multi,{ids[1],ids[2]}); click(ids[2],lambda w:16,lambda h:16); self.assertEqual(a.checked,{ids[1],ids[2]})
                a.select_photo(ids[0]); a.preview.event_generate('<Button-1>',x=22,y=22); pump(); self.assertTrue(a.current.favorite)
                click(ids[0],lambda w:w-20,lambda h:39); self.assertFalse(a.byid[ids[0]].favorite); self.assertEqual(a.checked,{ids[1],ids[2]})
                a.preview.event_generate('<Button-1>',x=22,y=22); pump(); a.full(); pump(); viewer=next(w for w in a.winfo_children() if isinstance(w,app.Viewer)); viewer.heart_button.event_generate('<Button-1>',x=17,y=17); pump(); self.assertFalse(a.current.favorite); viewer.destroy()
                x,y=pos(ids[0],lambda w:w/2,lambda h:55); c.event_generate('<Button-3>',x=x,y=y,rootx=c.winfo_rootx()+x,rooty=c.winfo_rooty()+y); pump(); menu=a.photo_menu; labels=[menu.entrycget(i,'label') for i in range(menu.index('end')+1) if menu.type(i)!='separator']; self.assertIn('Reveal in File Explorer',labels); self.assertIn('Reveal RAW in File Explorer',labels)
                with patch.object(a,'reveal_file') as reveal:
                    menu.invoke(labels.index('Reveal in File Explorer')); reveal.assert_called_once_with(root/'Photo 0.jpg')
                menu.unpost()
                with patch.object(a,'delete_dialog') as delete:
                    ix=next(i for i in range(menu.index('end')+1) if menu.type(i)!='separator' and menu.entrycget(i,'label')=='Delete this photo…'); menu.invoke(ix); self.assertEqual([r.id for r in delete.call_args.args[0]],[ids[0]])
                a.rate(2); a.finish_scan(a.scan_work(a.args(),True),a.args()); pump(); self.assertEqual(a.byid[ids[0]].rating,2); self.assertEqual(a.byid[ids[0]].camera_rating,4)
                a.select_photo(ids[0]); a.set_favorite(ids[0]); a.view_mode.set('List'); a.switch_view(); pump(); x,y,w,h=a.tree.bbox(ids[0],'#0'); a.tree.event_generate('<Button-1>',x=x+135,y=y+35); pump(); self.assertFalse(a.byid[ids[0]].favorite)
                a.search.set('zzzz-no-match'); pump(20); self.assertTrue(a.empty_list.winfo_ismapped()); a.view_mode.set('Tiles'); a.switch_view(); pump(); self.assertTrue(c.find_withtag('empty')); self.assertEqual(c.itemcget(c.find_withtag('empty')[0],'text'),'No results found')
                a.busy=True; a.update_busy_wheel(); self.assertTrue(a.busy_wheel.find_all()); a.busy=False; a.thumbnail_jobs.clear(); a.preview_pending=None; a.update_busy_wheel(); self.assertFalse(a.busy_wheel.find_all()); self.assertFalse(errors,errors)
            finally:
                a.busy=False; a.close(); E.Store=orig
if __name__=='__main__': unittest.main()
