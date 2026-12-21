from PIL import Image, ImageDraw
from pathlib import Path
# Original paired-file mark: two offset photo cards, aperture/sun and a sync arrow.
root=Path(__file__).parent; S=512
im=Image.new('RGBA',(S,S)); d=ImageDraw.Draw(im)
d.rounded_rectangle((9,9,503,503),radius=108,fill='#152b38',outline='#345563',width=6)
d.rounded_rectangle((159,83,427,369),radius=30,fill='#263f50',outline='#729bad',width=14)
d.rounded_rectangle((71,132,345,419),radius=30,fill='#0b202b',outline='#76ead0',width=15)
d.rounded_rectangle((96,158,320,383),radius=16,fill='#274b59')
d.ellipse((250,185,291,226),fill='#f4d08c')
d.polygon([(96,342),(171,238),(220,292),(257,252),(320,335),(320,383),(96,383)],fill='#76ead0')
d.polygon([(96,369),(166,310),(211,343),(265,302),(320,355),(320,383),(96,383)],fill='#448d86')
d.arc((303,300,465,462),20,300,fill='#f4d08c',width=22)
d.polygon([(450,316),(466,375),(405,355)],fill='#f4d08c')
im.save(root/'photosync.png'); im.save(root/'photosync.ico',sizes=[(16,16),(24,24),(32,32),(48,48),(64,64),(128,128),(256,256)])
