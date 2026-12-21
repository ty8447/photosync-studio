import tempfile,unittest
from pathlib import Path
from PIL import Image
import engine as E
class V11(unittest.TestCase):
    def test_large_scan(self):
        with tempfile.TemporaryDirectory() as d:
            root=Path(d); j=root/'JPEG'; r=root/'RAW'
            for card in (j,r):
                for i in range(4): (card/'DCIM'/f'{100+i}MSDCF').mkdir(parents=True)
            for i in range(4000):
                a=f'{100+i//1000}MSDCF'; stem=f'DSC{i%1000:05}'
                (j/'DCIM'/a/(stem+'.JPG')).touch(); (r/'DCIM'/a/(stem+'.ARW')).touch()
            (j/'DCIM'/'movie.MP4').touch(); (r/'DCIM'/'other.JPG').touch()
            (j/'.photosync-trash').mkdir(); (j/'.photosync-trash'/'old.JPG').touch()
            rows,info=E.scan(j,r,True,diagnostics=True)
            self.assertEqual(len(rows),4001); self.assertEqual(sum(x.status=='Paired' for x in rows),4000); self.assertEqual(info['jpeg'],4001); self.assertEqual(info['raw'],4000); self.assertEqual(info['sources'][0]['total'],4001); self.assertEqual(info['sources'][1]['extensions']['.jpg'],1); self.assertEqual(info['sources'][0]['skipped_count'],1)
            self.assertEqual(len(E.scan(j,r,False)),0)
    def test_fuzzy(self):
        self.assertTrue(E.fuzzy_match('dsc 03421',['DSC03421.JPG'])); self.assertFalse(E.fuzzy_match('03422',['DSC03421.JPG'])); self.assertTrue(E.fuzzy_match('lighroom',['Lightroom export'])); self.assertTrue(E.fuzzy_match('jepg',['JPEG only']))
    def test_tonal(self):
        im=Image.new('RGB',(100,100),'black'); im.paste((255,255,255),(50,0,100,100)); t=E.tonal_stats(im)
        self.assertEqual(t['shadow'],50); self.assertEqual(t['highlight'],50); self.assertEqual(sum(t['hist'][0]),10000); self.assertAlmostEqual(sum(v for _,v in t['palette']),100)
    def test_wrong_format_count(self):
        with tempfile.TemporaryDirectory() as d:
            root=Path(d); j=root/'j'; r=root/'r'; j.mkdir(); r.mkdir(); (j/'a.JFIF').touch(); (j/'b.ARW').touch(); (r/'c.JPG').touch(); rows,info=E.scan(j,r,diagnostics=True); self.assertEqual(len(rows),3); self.assertEqual(info['sources'][0]['raw'],1); self.assertEqual(info['sources'][1]['jpeg'],1)
if __name__=='__main__': unittest.main()
