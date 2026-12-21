from __future__ import annotations
import os, re, json, hashlib, shutil, sqlite3, uuid, io, math, time, errno
from difflib import SequenceMatcher
from collections import Counter
from pathlib import Path
from dataclasses import dataclass, field
from collections import defaultdict
from datetime import datetime
from PIL import Image, ImageOps
import numpy as np
from functools import lru_cache
import struct
import subprocess, tempfile, sys
from collections import OrderedDict, deque
from concurrent.futures import ThreadPoolExecutor

JPEG={'.jpg','.jpeg','.jpe','.jfif'}
RAW={'.arw','.sr2','.srf','.cr2','.cr3','.nef','.nrw','.dng','.raf','.orf','.rw2','.pef','.crw','.rwl','.3fr','.iiq','.srw','.mos','.mef','.x3f','.erf','.kdc','.dcr','.arq'}
SKIP={'.photosync-trash','system volume information','$recycle.bin'}
DATA=Path(os.getenv('LOCALAPPDATA',str(Path.home()/'.local/share')))/'PhotoSyncStudio'

def norm(p): return os.path.normcase(str(Path(p).resolve())).casefold()
def stamp(p):
    s=p.stat(); return (s.st_size,s.st_mtime_ns)
@dataclass
class Photo:
    id:str
    jpg:Path|None=None
    raw:Path|None=None
    status:str=''
    rating:int=0
    favorite:bool=False
    flag:str=''
    score:float|None=None
    group:int=0
    recommended:bool=False
    group_kind:str=""
    meta:dict=field(default_factory=dict)
    stamps:dict=field(default_factory=dict)
    match:str=""
    duplicate:bool=False
    captured:str=""
    camera_rating:int|None=None
    rating_source:str=""
    camera_rating_source:str=""
    file_ratings:dict=field(default_factory=dict)
    @property
    def path(self): return self.jpg or self.raw
    @property
    def name(self): return self.path.name
    def paths(self): return [p for p in (self.jpg,self.raw) if p]

def scan(source1,source2=None,recursive=True,*,diagnostics=False,smart=False,metadata_loader=None):
    """Inventory JPEG and RAW in each source, without assigning formats to roots."""
    roots=[Path(x).resolve() for x in (source1,source2) if x is not None and str(x).strip()]
    if not roots or any(not p.is_dir() for p in roots): raise ValueError('Choose at least one accessible source folder.')
    if len(roots)==2:
        a,b=roots
        if norm(a)==norm(b) or a in b.parents or b in a.parents: raise ValueError('Choose distinct, non-overlapping folders, or leave source 2 blank.')
    errors=[]; j=defaultdict(list); r=defaultdict(list); relative={}; sources=[]; directory_stamps={}
    def gather(root):
        counts=Counter(); folders=0; skipped=[]; skipped_count=0; nj=nr=0
        def err(e): errors.append(str(e))
        for base,dirs,files in os.walk(root,onerror=err,followlinks=False):
            folders+=1; keep=[]; directory_stamps[str(base)]=Path(base).stat().st_mtime_ns
            for d in dirs:
                p=Path(base)/d
                if d.casefold() in SKIP or p.is_symlink() or getattr(p,'is_junction',lambda:False)():
                    skipped_count+=1
                    if len(skipped)<30: skipped.append(str(p))
                else: keep.append(d)
            dirs[:]=keep
            for f in files:
                p=Path(base)/f
                if p.is_symlink():
                    skipped_count+=1
                    if len(skipped)<30: skipped.append(str(p))
                    continue
                ext=p.suffix.casefold() or '(no extension)'; counts[ext]+=1
                if ext in JPEG: j[p.stem.casefold()].append(p); nj+=1
                elif ext in RAW: r[p.stem.casefold()].append(p); nr+=1
                else: continue
                relative[p]=str(p.parent.relative_to(root)).casefold()
            if not recursive:
                skipped_count+=len(dirs)
                skipped.extend(str(Path(base)/d) for d in dirs[:max(0,30-len(skipped))]); break
        return {'root':str(root),'folders':folders,'extensions':dict(sorted(counts.items())), 'jpeg':nj,'raw':nr,'eligible':nj+nr,'total':sum(counts.values()),'skipped_count':skipped_count,'skipped':skipped}
    for root in roots: sources.append(gather(root))
    if errors: raise OSError('Scan incomplete; no comparison was made. '+errors[0])
    metadata_status=metadata_loader(list(relative)) if metadata_loader else None
    rows=[]
    def add(a,b,status,reason=''):
        rows.append(Photo(str((a or b).resolve()),a,b,status,stamps={str(p):stamp(p) for p in (a,b) if p},match=reason))
    def evidence(p): return capture_metadata(str(p),stamp(p))
    for k in sorted(j.keys()|r.keys()):
        aa,bb=j[k][:],r[k][:]
        if not aa or not bb:
            for a in aa: add(a,None,'JPEG only')
            for b in bb: add(None,b,'RAW only')
            continue
        matched_a=set(); matched_b=set()
        def pair(a,b,reason):
            add(a,b,'Paired',reason); matched_a.add(a); matched_b.add(b)
        if smart:
            # Metadata only for reused names: ordinary unique names remain fast.
            if len(aa)>1 or len(bb)>1:
                am={a:evidence(a) for a in aa}; bm={b:evidence(b) for b in bb}
                candidates={a:[b for b in bb if capture_agrees(am[a],bm[b])] for a in aa}
                for a,bs in candidates.items():
                    if len(bs)==1 and sum(bs[0] in v for v in candidates.values())==1:
                        pair(a,bs[0],'Capture timestamp + EXIF')
            elif len(aa)==len(bb)==1:
                # Unique stem is a proposed match, not verified capture identity.
                ma,mb=evidence(aa[0]),evidence(bb[0])
                if capture_conflicts(ma,mb):
                    add(aa[0],None,'JPEG only','Conflicting capture metadata'); add(None,bb[0],'RAW only','Conflicting capture metadata'); continue
                pair(aa[0],bb[0],'Capture timestamp + EXIF' if capture_agrees(ma,mb) else 'Unique filename + folder' if relative[aa[0]]==relative[bb[0]] else 'Unique filename (unverified)'); continue
        elif len(aa)==len(bb)==1:
            pair(aa[0],bb[0],'Unique filename (unverified)'); continue
        ag=defaultdict(list); bg=defaultdict(list)
        for a in aa:
            if a not in matched_a: ag[relative[a]].append(a)
        for b in bb:
            if b not in matched_b: bg[relative[b]].append(b)
        for rel in ag.keys() & bg.keys():
            if len(ag[rel])==len(bg[rel])==1:
                a,b=ag[rel][0],bg[rel][0]
                if smart and capture_conflicts(evidence(a),evidence(b)): continue
                pair(a,b,'Filename + relative folder (unverified)')
        for a in aa:
            if a not in matched_a: add(a,None,'Ambiguous','Repeated filename; review before deleting')
        for b in bb:
            if b not in matched_b: add(None,b,'Ambiguous','Repeated filename; review before deleting')
    rows=sorted(rows,key=lambda x:(x.name.casefold(),x.id))
    nj=sum(v['jpeg'] for v in sources); nr=sum(v['raw'] for v in sources)
    if sum(x.jpg is not None for x in rows)!=nj or sum(x.raw is not None for x in rows)!=nr:
        raise RuntimeError('Scan accounting mismatch; file actions disabled.')
    info={'sources':sources,'jpeg':nj,'raw':nr,'eligible':nj+nr,'recursive':recursive,'directory_stamps':directory_stamps,'metadata_backend':metadata_status}
    return (rows,info) if diagnostics else rows

def image_open(p,maxsize=None):
    if p.suffix.lower() in RAW:
        try: import rawpy
        except ImportError: raise RuntimeError('RAW preview unavailable. Install the optional rawpy package.')
        with rawpy.imread(str(p)) as raw:
            try:
                th=raw.extract_thumb()
                im=Image.open(io.BytesIO(th.data)) if th.format==rawpy.ThumbFormat.JPEG else Image.fromarray(th.data)
                im=ImageOps.exif_transpose(im).convert('RGB')
            except (rawpy.LibRawError,ValueError,OSError):
                im=Image.fromarray(raw.postprocess(half_size=True,use_camera_wb=True,no_auto_bright=True))
            if maxsize: im.thumbnail(maxsize,Image.Resampling.LANCZOS)
            return im
    with Image.open(p) as im:
        if maxsize and im.format=='JPEG':
            orientation=im.getexif().get(274,1); target=maxsize[::-1] if orientation in (5,6,7,8) else maxsize
            im.draft('RGB',target); im.thumbnail(target,Image.Resampling.BILINEAR)
        im=ImageOps.exif_transpose(im).convert('RGB')
        if maxsize: im.thumbnail(maxsize,Image.Resampling.BILINEAR)
        return im

def fuzzy_match(query, fields):
    """Tokenized substring, punctuation-insensitive and bounded typo matching."""
    q=query.casefold().strip()
    if not q: return True
    fields=[str(x).casefold() for x in fields if x is not None]
    combined=' '.join(fields)
    if q in combined: return True
    words=re.findall(r'[\w]+',combined)
    compact=lambda v: re.sub(r'[^a-z0-9]','',v.casefold())
    compact_fields=[compact(x) for x in fields]
    def match(token):
        if token in combined or any(compact(token) and compact(token) in x for x in compact_fields): return True
        # Numeric frame IDs should never match merely because their digits are similar.
        if len(token)<4 or any(c.isdigit() for c in token): return False
        return any((len(w)==len(token) and any(token[:i]+token[i+1]+token[i]+token[i+2:]==w for i in range(len(token)-1))) or (abs(len(w)-len(token))<=2 and SequenceMatcher(None,token,w,autojunk=False).ratio()>=.79) for w in words)
    return all(match(t) for t in q.split())

def tonal_stats(image):
    """Preview-based RGB/luma histograms and a representative five-color palette."""
    im=image.convert('RGB'); im.thumbnail((640,640),Image.Resampling.LANCZOS)
    a=np.asarray(im); flat=a.reshape(-1,3); y=np.rint(flat.astype(np.float32) @ np.array([.2126,.7152,.0722],dtype=np.float32)).astype(np.uint8)
    hist=[np.bincount(flat[:,i],minlength=256).tolist() for i in range(3)]
    hist.append(np.bincount(y,minlength=256).tolist())
    palette=im.quantize(colors=5,method=Image.Quantize.MEDIANCUT); colors=palette.getpalette(); entries=[]
    for n,i in sorted(palette.getcolors(),reverse=True):
        rgb=tuple(colors[i*3:i*3+3]); entries.append((rgb,100*n/len(flat)))
    return {'hist':hist,'palette':entries,'shadow':100*float(np.mean(y<=3)),'highlight':100*float(np.mean(y>=252)), 'channel_clip':100*float(np.mean(np.any(flat>=252,axis=1))), 'mean':float(y.mean()), 'pixels':len(flat)}


def tiff_metadata(f,size):
    """Bounded TIFF/EXIF reader; metadata only, no RAW pixel decoding."""
    out={}; head=f.read(8)
    order={b'II':'<',b'MM':'>'}.get(head[:2])
    if not order or len(head)!=8 or struct.unpack(order+'H',head[2:4])[0]!=42: return out
    todo=[struct.unpack(order+'I',head[4:8])[0]]; seen=set()
    rating_tags={18246,18249,0x2002}
    while todo and len(seen)<16:
        off=todo.pop(0)
        if off in seen or off<8 or off+2>size: continue
        seen.add(off); f.seek(off); data=f.read(2)
        if len(data)!=2: continue
        n=struct.unpack(order+'H',data)[0]
        if n>4096 or off+2+n*12>size: continue
        entries=f.read(n*12); tail=f.read(4)
        if len(tail)==4: todo.append(struct.unpack(order+'I',tail)[0])
        for i in range(n):
            try:
                tag,typ,count=struct.unpack_from(order+'HHI',entries,i*12); v=entries[i*12+8:i*12+12]
                if tag in (34665,330) and typ in (4,13) and 0<count<=16:
                    if count==1: todo.insert(0,struct.unpack(order+'I',v)[0])
                    else:
                        ptr=struct.unpack(order+'I',v)[0]
                        if ptr+count*4<=size:
                            f.seek(ptr); todo.extend(struct.unpack(order+str(count)+'I',f.read(count*4)))
                    continue
                if tag not in (271,272,274,36867,37521,36881,42033,42036,34855,33434,33437,37386,18246,18249,700,37500): continue
                length={1:1,2:1,3:2,4:4,5:8,7:1,8:2,9:4,10:8}.get(typ,0)*count
                if not 0<length<=(8_000_000 if tag in (700,37500) else 1024): continue
                if length>4:
                    ptr=struct.unpack(order+'I',v)[0]
                    if ptr+length>size: continue
                    f.seek(ptr); v=f.read(length)
                else: v=v[:length]
                if tag==700:
                    rating=xmp_rating(v)
                    if rating is not None: out['xmp_rating']=max(rating,out.get('xmp_rating',0))
                    continue
                if tag==37500:
                    rating=sony_rating(v,order) if v.startswith((b'SONY DSC',b'SONY CAM')) or 'SONY' in str(out.get(271,'')).upper() or str(out.get(272,'')).startswith(('ILCE','DSC','SLT','NEX')) else sony_rating(v,order) if not out.get(271) and not out.get(272) else None
                    if rating is not None: out[0x2002]=max(rating,out.get(0x2002,0))
                    continue
                if typ==2: value=v.rstrip(b'\0').decode('ascii',errors='ignore').strip()
                elif typ in (1,3,4,8,9) and count==1: value=struct.unpack(order+{1:'B',3:'H',4:'I',8:'h',9:'i'}[typ],v)[0]
                elif typ in (5,10) and count==1:
                    num,den=struct.unpack(order+('II' if typ==5 else 'ii'),v)
                    if not den: continue
                    value=round(num/den,8)
                else: continue
                if tag in rating_tags: out[tag]=max(value,out.get(tag,value))
                else: out.setdefault(tag,value)
            except (struct.error,ValueError,TypeError,OverflowError): continue
    return out

def raw_exif(path):
    try:
        with open(path,'rb') as f: return tiff_metadata(f,os.fstat(f.fileno()).st_size)
    except (OSError,ValueError,struct.error): return {}

def sony_rating(data,order):
    if not isinstance(data,bytes): return None
    offset=12 if data.startswith((b'SONY DSC',b'SONY CAM')) else 0
    for endian in (order,'>' if order=='<' else '<'):
        try:
            n=struct.unpack_from(endian+'H',data,offset)[0]
            if not 0<n<=4096 or offset+2+n*12>len(data): continue
            for i in range(n):
                tag,typ,count=struct.unpack_from(endian+'HHI',data,offset+2+i*12)
                if tag==0x2002 and count==1 and typ in (1,3,4,8,9):
                    v=struct.unpack_from(endian+{1:'B',3:'H',4:'I',8:'h',9:'i'}[typ],data,offset+10+i*12)[0]
                    if 0<=v<=5: return v
        except (struct.error,ValueError): continue
    return None

def xmp_rating(data):
    if isinstance(data,str): data=data.encode('utf-8')
    if not isinstance(data,bytes): return None
    m=re.findall(rb'xmp:Rating\s*=\s*[\"\']([0-5])[\"\']|<xmp:Rating>\s*([0-5])\s*</xmp:Rating>',data)
    return max((int(a or b) for a,b in m),default=None)

def jpeg_metadata(path):
    """Parse all pre-image APP1 EXIF/XMP segments without decoding pixels."""
    result={}
    try:
        with open(path,'rb') as f:
            if f.read(2)!=b'\xff\xd8': return result
            for _ in range(512):
                if f.read(1)!=b'\xff': break
                marker=f.read(1)
                while marker==b'\xff': marker=f.read(1)
                if not marker or marker in (b'\xda',b'\xd9'): break
                if marker in (b'\x01',b'\xd8') or 0xd0<=marker[0]<=0xd7: continue
                length=f.read(2)
                if len(length)!=2: break
                n=int.from_bytes(length,'big')-2
                if n<0: break
                if marker!=b'\xe1': f.seek(n,1); continue
                data=f.read(n)
                if len(data)!=n: break
                if data.startswith(b'Exif\0\0'):
                    meta=tiff_metadata(io.BytesIO(data[6:]),len(data)-6)
                    for tag,v in meta.items():
                        if tag in (18246,18249,0x2002,'xmp_rating'): result[tag]=max(v,result.get(tag,v))
                        else: result.setdefault(tag,v)
                elif data.startswith(b'http://ns.adobe.com/xap/1.0/\0'):
                    v=xmp_rating(data)
                    if v is not None: result['xmp_rating']=max(v,result.get('xmp_rating',0))
    except (OSError,ValueError,struct.error): pass
    return result

@lru_cache(maxsize=24000)
def builtin_metadata(path,version):
    if Path(path).suffix.casefold() in RAW: return raw_exif(path)
    result=jpeg_metadata(path)
    # Pillow fallback is isolated per field so malformed exposure/ISO does not hide ratings.
    tags=(271,272,274,36867,37521,36881,42033,42036,34855,33434,33437,37386,18246,18249)
    try:
        with Image.open(path) as im:
            ex=im.getexif()
            try: sub=ex.get_ifd(34665) if 34665 in ex else {}
            except Exception: sub={}
            for t in tags:
                try:
                    v=sub.get(t,ex.get(t))
                    if v is None: continue
                    v=round(float(v),8) if t in (33434,33437,37386) else str(v).strip() if t not in (274,34855,18246,18249) else int(v)
                    if t in (18246,18249): result[t]=max(v,result.get(t,v))
                    else: result.setdefault(t,v)
                except Exception: continue
            for data in (im.info.get('xmp'),ex.get(700)):
                rating=xmp_rating(data)
                if rating is not None: result['xmp_rating']=max(rating,result.get('xmp_rating',0))
            if str(result.get(272,'')).startswith(('ILCE','DSC','SLT','NEX')) or 'SONY' in str(ex.get(271,'')).upper():
                rating=sony_rating(sub.get(37500),'<')
                if rating is not None: result[0x2002]=max(rating,result.get(0x2002,0))
    except Exception: pass
    return result

# Optional read-only, batched ExifTool backend. The built-in reader remains usable
# without installing it. No per-photo process spawning and no original-file writes.
external_metadata=OrderedDict()

def exiftool_path():
    base=Path(sys.executable).parent if getattr(sys,'frozen',False) else Path(__file__).parent
    for p in (base/'tools'/'exiftool.exe',base/'tools'/'exiftool',base/'exiftool.exe'):
        if p.is_file(): return str(p)
    found=shutil.which('exiftool')
    if found: return found
    if os.name=='nt':
        for var,sub in (('LOCALAPPDATA','Programs/ExifTool'),('ProgramFiles','ExifTool'),('ProgramFiles(x86)','ExifTool')):
            if os.getenv(var):
                p=Path(os.environ[var])/sub/'exiftool.exe'
                if p.is_file(): return str(p)
    return None

def normalize_external(item):
    out={}; ratings=[]; fields={'Make':271,'Model':272,'Orientation':274,'DateTimeOriginal':36867,'SubSecTimeOriginal':37521,'OffsetTimeOriginal':36881,'SerialNumber':42033,'BodySerialNumber':42033,'ISO':34855,'ExposureTime':33434,'FNumber':33437,'FocalLength':37386,'LensModel':42036,'LensID':42036,'RollAngle':'roll','CameraOrientation':'camera_orientation','DriveMode':'drive_mode','SequenceNumber':'sequence','BurstID':'burst_id'}
    for key,v in item.items():
        group,_,tag=key.rpartition(':')
        if tag in ('Rating','RatingPercent'):
            try:
                n=float(v)
                if tag=='RatingPercent': n={0:0,1:1,25:2,50:3,75:4,99:5,100:5}.get(n,-1)
                if 0<=n<=5 and n==int(n): ratings.append((int(n),group or 'ExifTool'))
            except (TypeError,ValueError): pass
        if tag in fields:
            t=fields[tag]
            try:
                if t in (274,34855): v=int(v)
                elif t in (33434,33437,37386,'roll'): v=round(float(v),8)
                else: v=str(v).strip()
                if v!='': out.setdefault(t,v)
            except (TypeError,ValueError): pass
    if ratings: out['external_rating'],out['external_rating_source']=max(ratings,key=lambda x:x[0])
    return out

def load_external_metadata(paths,progress=lambda a,b:None,force=False):
    exe=exiftool_path()
    if force: external_metadata.clear()
    if not exe: return 'Built-in EXIF/XMP/Sony reader (optional ExifTool not installed)'
    todo=[]
    for p in paths:
        k=(str(p),stamp(p))
        if k not in external_metadata: todo.append(k)
    errors=0; total=len(todo)
    tags=['Rating','RatingPercent','Make','Model','Orientation','DateTimeOriginal','SubSecTimeOriginal','OffsetTimeOriginal','SerialNumber','BodySerialNumber','ISO','ExposureTime','FNumber','FocalLength','LensModel','LensID','RollAngle','CameraOrientation','DriveMode','SequenceNumber','BurstID']
    for i in range(0,total,256):
        chunk=todo[i:i+256]; path_map={norm(p):(p,v) for p,v in chunk}; argfile=None
        try:
            with tempfile.NamedTemporaryFile(mode='w',encoding='utf-8',newline='\n',delete=False) as f:
                argfile=f.name
                for p,v in chunk:
                    if '\n' in p or '\r' in p: raise ValueError('Unsupported newline in path')
                    f.write(p+'\n')
            cmd=[exe,'-charset','filename=UTF8','-j','-G1','-a','-n',*['-'+t for t in tags],'-@',argfile]
            res=subprocess.run(cmd,capture_output=True,timeout=120,creationflags=getattr(subprocess,'CREATE_NO_WINDOW',0)); items=json.loads(res.stdout.decode('utf-8-sig'))
            found=set()
            for item in items:
                k=path_map.get(norm(item.get('SourceFile','')))
                if k and not item.get('Error') and not item.get('ExifTool:Error'):
                    external_metadata[k]=normalize_external(item); found.add(k)
            errors+=len(chunk)-len(found)
        except (OSError,ValueError,subprocess.SubprocessError):
            errors+=len(chunk)
        finally:
            if argfile: Path(argfile).unlink(missing_ok=True)
        progress(min(i+len(chunk),total),total)
    while len(external_metadata)>50000: external_metadata.popitem(last=False)
    return f'ExifTool + built-in reader; {errors:,} of {total:,} new metadata reads unavailable (built-in fallback)'

def capture_metadata(path,version):
    base=builtin_metadata(path,version)
    extra=external_metadata.get((path,version))
    if not extra: return base
    return {**base,**extra}

def clear_metadata_cache():
    builtin_metadata.cache_clear(); external_metadata.clear()

# Backward compatible cache control for earlier tests/callers.
capture_metadata.cache_clear=clear_metadata_cache

def embedded_rating(m):
    values=[]
    for tag,source in [(0x2002,'Sony MakerNote'),('xmp_rating','Embedded XMP'),(18246,'EXIF'),('external_rating',m.get('external_rating_source','ExifTool'))]:
        try:
            v=int(m[tag])
            if 0<=v<=5: values.append((v,source))
        except (KeyError,ValueError,TypeError,OverflowError): pass
    percent={0:0,1:1,25:2,50:3,75:4,99:5,100:5}.get(m.get(18249))
    if percent is not None: values.append((percent,'EXIF percent'))
    return max(values,key=lambda v:v[0],default=(None,''))

def camera_info(row):
    dates=[]; ratings=[]; row.file_ratings={}
    row.camera_rating=None; row.camera_rating_source=''; row.rating=0; row.rating_source=''
    for p in row.paths():
        m=capture_metadata(str(p),row.stamps[str(p)])
        try: dates.append(datetime.strptime(str(m.get(36867,''))[:19],'%Y:%m:%d %H:%M:%S').isoformat(sep=' '))
        except ValueError: pass
        for tag,label in [(271,'Make'),(272,'Camera'),(42036,'Lens'),(274,'EXIF orientation'),('roll','Camera roll (degrees)'),('camera_orientation','Camera orientation'),('drive_mode','Drive mode'),('sequence','Sequence number'),('burst_id','Burst ID')]:
            if m.get(tag) not in (None,''): row.meta.setdefault(label,str(m[tag]))
        v,source=embedded_rating(m); row.file_ratings[str(p)]=(v,source)
        if v is not None: ratings.append((v,source,p.suffix.upper()))
    row.captured=dates[0] if dates else ''
    if ratings:
        row.camera_rating,source,fmt=max(ratings,key=lambda v:v[0]); row.rating=row.camera_rating; row.rating_source=f'{source} ({fmt})'; row.camera_rating_source=row.rating_source
    return row

def photo_size(row): return sum(s[0] for s in row.stamps.values())

def group_label(row,mode):
    if mode=='Date': return row.captured[:10] or 'Unknown capture date'
    if mode=='Month': return row.captured[:7] or 'Unknown capture date'
    if mode=='Rating': return f'{row.rating} stars' if row.rating else '0 · Unrated'
    if mode=='Size':
        mb=photo_size(row)/1024**2
        return 'Under 10 MB' if mb<10 else '10–49 MB' if mb<50 else '50–99 MB' if mb<100 else '100 MB and above'
    if mode=='Status': return row.status
    if mode=='Similarity': return f'{row.group_kind or "Group"} {row.group:05d}' if row.group else 'Ungrouped'
    return ''

def group_sort_key(row,mode):
    if mode=='Size': return (0 if photo_size(row)<10*1024**2 else 1 if photo_size(row)<50*1024**2 else 2 if photo_size(row)<100*1024**2 else 3)
    if mode=='Rating': return -row.rating
    if mode in ('Date','Month'): return group_label(row,mode)
    return group_label(row,mode)

def date_in_range(row,start,end):
    d=row.captured[:10]
    return (not start and not end) or bool(d and (not start or d>=start) and (not end or d<=end))

def capture_conflicts(a,b):
    return any(a.get(t) not in (None,'') and b.get(t) not in (None,'') and a[t]!=b[t] for t in (272,36867,37521,36881,42033,34855,33434,33437,37386))

def capture_agrees(a,b):
    return bool(a.get(36867) and a.get(36867)==b.get(36867) and not capture_conflicts(a,b) and any(a.get(t) is not None and a.get(t)==b.get(t) for t in (37521,42033,34855,33434,33437)))

def folders_changed(snapshot):
    try: return any(Path(p).stat().st_mtime_ns!=m for p,m in snapshot.items())
    except OSError: return True

def exact_duplicates(rows,progress=lambda a,b:None,canceled=lambda:False):
    bysize=defaultdict(list)
    for row in rows:
        for p in row.paths(): bysize[('JPEG' if p.suffix.casefold() in JPEG else 'RAW',row.stamps[str(p)][0])].append((row.id,p,row.stamps[str(p)]))
    candidates=[x for v in bysize.values() if len(v)>1 for x in v]; matches=defaultdict(list); errors=[]
    for i,(rid,p,old) in enumerate(candidates):
        if canceled(): return None
        try:
            if stamp(p)!=tuple(old): raise ValueError('File changed')
            h=digest(p)
            if stamp(p)!=tuple(old): raise ValueError('File changed during hashing')
            matches[('JPEG' if p.suffix.casefold() in JPEG else 'RAW',h)].append((rid,str(p)))
        except (OSError,ValueError) as e: errors.append(f'{p}: {e}')
        progress(i+1,len(candidates))
    return [v for v in matches.values() if len(v)>1],errors

def verify_pair(row):
    """Independent evidence for a proposed pair; visual similarity is not identity proof."""
    if not row.jpg or not row.raw: raise ValueError('Requires a pair')
    j,r=row.jpg,row.raw
    for p in (j,r):
        if stamp(p)!=tuple(row.stamps[str(p)]): raise ValueError(f'File changed: {p}')
    a,b=capture_metadata(str(j),stamp(j)),capture_metadata(str(r),stamp(r))
    conflict=capture_conflicts(a,b); agrees=capture_agrees(a,b)
    text='EXIF conflict' if conflict else 'EXIF corroborated' if agrees else 'EXIF inconclusive'
    try:
        x=image_open(j,(320,320)); y=image_open(r,(320,320)); aspect=abs(x.width/x.height-y.width/y.height)
        def sig(im):
            gray=np.asarray(im.convert('L').resize((9,8))); bits=gray[:,1:]>gray[:,:-1]
            rgb=np.asarray(im.resize((16,16)),dtype=np.float32)/255
            return bits,rgb
        h1,c1=sig(x); h2,c2=sig(y); distance=int(np.count_nonzero(h1!=h2)); diff=float(np.mean(np.abs(c1-c2)))
        visual='similar' if distance<=8 and diff<=.14 and aspect<=.12 else 'different / crop or processing possible'
        text+=f'; visual {visual} (hash distance {distance}/64, mean RGB difference {diff:.3f}, aspect difference {aspect:.3f})'
    except Exception as exc: text+=f'; preview comparison unavailable: {exc}'
    return text,conflict

def friendly_error(exc):
    if getattr(exc,'winerror',None)==19 or getattr(exc,'errno',None)==errno.EROFS:
        return f'{exc}\n\nThe volume is write-protected. Unlock the SD card or adapter, reseat it, and check Windows disk read-only status. PhotoSync cannot bypass hardware or operating-system write protection. Previously completed operations may be recoverable with Undo.'
    return str(exc)

def permanent_delete(ops,progress=lambda a,b:None):
    """Explicit direct removal, no destination or recoverable journal. Validate all first."""
    validate(ops); deleted=[]; errors=[]
    if any(not o.get('permanent') for o in ops): raise ValueError('Not a permanent deletion plan')
    for i,o in enumerate(ops):
        p=Path(o['src'])
        try:
            if p.is_symlink() or stamp(p)!=tuple(o['stamp']): raise ValueError(f'File changed: {p}')
            p.unlink(); deleted.append(str(p))
        except (OSError,ValueError) as exc:
            errors.append(f'{p}: {friendly_error(exc)}')
            if getattr(exc,'winerror',None)==19 or getattr(exc,'errno',None)==errno.EROFS: break
        progress(i+1,len(ops))
    return deleted,errors

def metadata(p):
    out={}
    try:
        with Image.open(p) as im:
            out['Dimensions']=f'{im.width:,} × {im.height:,}'
            e=im.getexif(); sub=e.get_ifd(34665) if 34665 in e else {}
            def val(t): return sub.get(t,e.get(t))
            for name,t in [('Camera',272),('Lens',42036),('Captured',36867),('ISO',34855),('Focal length',37386),('Aperture',33437),('Shutter',33434)]:
                v=val(t)
                if v is not None:
                    if name=='Aperture': v=f'f/{float(v):g}'
                    elif name=='Shutter': v=f'1/{round(1/float(v))} s' if 0<float(v)<1 else f'{float(v):g} s'
                    elif name=='Focal length': v=f'{float(v):g} mm'
                    out[name]=str(v)
    except Exception: pass
    if p.suffix.casefold() in RAW:
        raw=raw_exif(p)
        for tag,label in [(272,'Camera'),(36867,'Captured'),(42033,'Camera serial'),(34855,'ISO'),(33434,'Shutter'),(33437,'Aperture'),(37386,'Focal length')]:
            if tag in raw: out[label]=str(raw[tag])
    return out

_DCT=np.cos(np.pi/16*(np.arange(16)[None,:]+.5)*np.arange(16)[:,None]).astype(np.float32)

@lru_cache(maxsize=12000)
def cached_analysis(path,version): return analyze(Path(path))

def analyze(p):
    im=image_open(p,(640,640)); im.thumbnail((512,512))
    a=np.asarray(im.convert('L'),dtype=np.float32)/255
    lap=-4*a[1:-1,1:-1]+a[:-2,1:-1]+a[2:,1:-1]+a[1:-1,:-2]+a[1:-1,2:]
    sharp=float(np.var(lap)) if lap.size else 0
    clip=float(np.mean((a<.015)|(a>.985))); mean=float(a.mean()); contrast=float(a.std())
    # Heuristic, not a calibrated aesthetic model. Scores are most useful within a burst.
    s=100*(.60*(1-math.exp(-sharp/0.008))+.23*max(0,1-clip*2)+.12*max(0,1-abs(mean-.5)*2)+.05*min(1,contrast/.2))
    tiny=np.asarray(im.convert('L').resize((9,8),Image.Resampling.LANCZOS)); bits=(tiny[:,1:]>tiny[:,:-1]).flatten()
    h=int(''.join('1' if b else '0' for b in bits),2)
    color=np.asarray(im.resize((4,4)),dtype=np.float32).flatten()/255
    # Normalized spatial luminance preserves structure better than a tiny color grid.
    patch=np.asarray(im.convert('L').resize((16,16),Image.Resampling.LANCZOS),dtype=np.float32)/255
    norm_patch=(patch-patch.mean())/max(.08,float(patch.std()))
    coeff=_DCT @ patch @ _DCT.T; low=coeff[:8,:8].flatten()[1:]; ph=int(''.join('1' if b else '0' for b in low>np.median(low)),2)
    m={}
    return {'hash':h,'phash':ph,'patch':norm_patch,'aspect':im.width/max(1,im.height),'color':color,'score':round(s,1),'sharpness':round(sharp,5),'clipped':round(clip*100,1),'brightness':round(mean*100,1),'meta':m}

class BK:
    def __init__(self): self.root=None
    def add(self,h,i):
        if self.root is None: self.root=[h,[i],{}]; return
        n=self.root
        while True:
            d=(h^n[0]).bit_count()
            if d==0: n[1].append(i); return
            if d not in n[2]: n[2][d]=[h,[i],{}]; return
            n=n[2][d]
    def query(self,h,r):
        stack=[self.root] if self.root else []
        while stack:
            n=stack.pop(); d=(h^n[0]).bit_count()
            if d<=r: yield from n[1]
            stack.extend(v for k,v in n[2].items() if d-r<=k<=d+r)

def groups(results,threshold=8):
    # Anchor-based grouping avoids transitive chains of gradually changing scenes.
    tree=BK(); anchors=[]; result=[]
    for i,x in enumerate(results):
        if not x: continue
        h=x['hash']; cand=[]
        for g in tree.query(h,threshold):
            other=results[anchors[g]]; cd=float(np.mean(np.abs(x['color']-other['color'])))
            if cd<=.13: cand.append(((h^other['hash']).bit_count()+cd*12,g))
        if cand: result[min(cand)[1]].append(i)
        else:
            g=len(anchors); anchors.append(i); result.append([i]); tree.add(h,g)
    return [g for g in result if len(g)>1]


def capture_seconds(m):
    try:
        dt=datetime.strptime(str(m[36867])[:19],'%Y:%m:%d %H:%M:%S'); sub=str(m.get(37521,'')).strip()
        frac=float('0.'+sub) if sub.isdigit() else 0
        return (dt-datetime(1970,1,1)).total_seconds()+frac
    except (KeyError,ValueError,TypeError,OverflowError): return None

def burst_metadata_compatible(a,b):
    for t in (271,272,42033,274,'camera_orientation'):
        if a.get(t) not in (None,'') and b.get(t) not in (None,'') and a[t]!=b[t]: return False
    for t,limit in ((37386,.15),(33437,.35),(33434,1.0),(34855,1.0)):
        try:
            if abs(math.log2(float(a[t])/float(b[t])))>limit: return False
        except (KeyError,TypeError,ValueError,ZeroDivisionError): pass
    try:
        if abs((float(a['roll'])-float(b['roll'])+180)%360-180)>12: return False
    except (KeyError,TypeError,ValueError): pass
    return True

def visual_distance(a,b):
    dh=(a['hash']^b['hash']).bit_count(); ph=(a['phash']^b['phash']).bit_count(); color=float(np.mean(np.abs(a['color']-b['color'])))
    p=a['patch']; q=b['patch']; pixel=min(float(np.mean(np.abs(p[1:15,1:15]-q[1+dy:15+dy,1+dx:15+dx]))) for dy,dx in ((0,0),(-1,0),(1,0),(0,-1),(0,1)))
    aspect=abs(math.log(a['aspect']/b['aspect']))
    return dh,ph,color,pixel,aspect

def burst_groups(results,metadata,threshold=8,canceled=lambda:False):
    # First cluster time-local captures using anchors and the last member. A bounded
    # active window prevents quadratic comparisons and long transitive chains.
    times=[capture_seconds(m) for m in metadata]; order=sorted((i for i,x in enumerate(results) if x and times[i] is not None),key=lambda i:(times[i],i)); active=deque(maxlen=32); groups=[]; assigned=set()
    def similar(i,j,local):
        a,b=results[i],results[j]
        if not a or not b: return None
        if local and not burst_metadata_compatible(metadata[i],metadata[j]): return None
        dh,ph,cd,pd,ar=visual_distance(a,b)
        if ar>.14 or cd>(.19 if local else .10) or pd>(.77 if local else .39): return None
        if local:
            if (dh>threshold+9 and ph>threshold+8) or (dh+ph)>2*threshold+25: return None
        elif dh>threshold or ph>threshold+3: return None
        return dh+ph+cd*40+pd*12
    for i in order:
        if canceled(): return []
        # Drop inactive anchors. Each candidate has at most a 12s total span and 2s adjacent gap.
        while active and times[i]-times[groups[active[0]][0]]>12: active.popleft()
        candidates=[]
        for g in list(active)[-32:]:
            members=groups[g]; a,last=members[0],members[-1]
            if times[i]-times[last]>2.0: continue
            d=similar(i,a,True); d2=similar(i,last,True) if last!=a else d
            if d is not None and d2 is not None: candidates.append((d+d2,g))
        if candidates: groups[min(candidates)[1]].append(i)
        else: active.append(len(groups)); groups.append([i])
    out=[]
    for g in groups:
        if len(g)>1: out.append(('Burst',g)); assigned.update(g)
    # Non-burst images can still be near duplicates, even on different dates.
    tree=BK(); anchors=[]; other=[]
    for i,x in enumerate(results):
        if canceled(): return []
        if not x or i in assigned: continue
        cand=[]
        for count,g in enumerate(tree.query(x['hash'],threshold)):
            if count>=128: break
            d=similar(i,anchors[g],False)
            if d is not None: cand.append((d,g))
            if len(cand)>=32: break
        if cand: other[min(cand)[1]].append(i)
        else: g=len(anchors); anchors.append(i); other.append([i]); tree.add(x['hash'],g)
    out.extend(('Similar',g) for g in other if len(g)>1)
    return out

def analyze_collection(rows,threshold=8,progress=lambda a,b:None,canceled=lambda:False,workers=3):
    results=[None]*len(rows); meta=[{} for _ in rows]
    def work(r):
        try: return cached_analysis(str(r.path),r.stamps[str(r.path)])
        except Exception: return None
    # Limited batches avoid a huge pending queue, permit cancellation, and reuse
    # decoded features when changing the similarity threshold.
    with ThreadPoolExecutor(max_workers=max(1,min(workers,4))) as pool:
        for start in range(0,len(rows),32):
            if canceled(): return None
            batch=rows[start:start+32]
            for j,x in enumerate(pool.map(work,batch),start):
                if canceled(): return None
                results[j]=x; r=rows[j]; meta[j]=dict(capture_metadata(str(r.path),r.stamps[str(r.path)]))
                if r.jpg and r.raw:
                    raw=capture_metadata(str(r.raw),r.stamps[str(r.raw)])
                    for k,v in raw.items(): meta[j].setdefault(k,v)
                if j%10==0 or j+1==len(rows): progress(j+1,len(rows))
    groups=burst_groups(results,meta,threshold,canceled)
    if canceled(): return None
    return results,groups,sum(x is None for x in results)

def sidecar(p):
    candidate=p.with_suffix('.xmp')
    if candidate.is_file(): return candidate
    try:
        return next((q for q in p.parent.iterdir() if q.is_file() and q.name.casefold()==candidate.name.casefold()),None)
    except OSError: return None

def check_name(name):
    if not name or name in {'.','..'} or re.search(r'[<>:"/\\|?*\x00-\x1f]',name) or name.endswith((' ','.')) or name.split('.')[0].upper() in {'CON','PRN','AUX','NUL',*[f'COM{i}' for i in range(1,10)],*[f'LPT{i}' for i in range(1,10)]}: raise ValueError(f'Invalid Windows file name: {name}')

def plan_files(rows,mode,scope='Both',destination=None,prefix='',suffix='',*,validate_plan=True):
    batch=uuid.uuid4().hex; ops=[]; seen=set(); sidecars={}
    for row in rows:
        if row.status=='Ambiguous' and scope=='Both': raise ValueError('Ambiguous matches require a single-format action; no files changed.')
        for kind,p in [('JPEG',row.jpg),('RAW',row.raw)]:
            if not p or scope not in ('Both',kind): continue
            if row.stamps and tuple(row.stamps[str(p)])!=stamp(p): raise ValueError(f'File changed since scan: {p}. Rescan first.')
            if mode=='rename':
                check_name(prefix+p.stem+suffix); target=p.with_name(prefix+p.stem+suffix+p.suffix)
            elif mode=='trash': target=p.parent/'.photosync-trash'/batch/p.name
            elif mode=='permanent': target=p
            elif mode in ('move','copy'): target=Path(destination)/kind/p.name
            else: raise ValueError('Unknown operation')
            if mode!='permanent' and norm(p)==norm(target): continue
            pairs=[(p,target)]
            if kind=='RAW':
                # Index each folder once, rather than enumerating it for every RAW.
                if p.parent not in sidecars:
                    index=defaultdict(list)
                    for q in p.parent.iterdir():
                        if q.suffix.casefold()=='.xmp': index[q.name.casefold()].append(q)
                    sidecars[p.parent]=index
                candidates=sidecars[p.parent].get(p.with_suffix('.xmp').name.casefold(),[])
                if len(candidates)>1: raise ValueError(f'Ambiguous XMP sidecars: {p}')
                if candidates:
                    sc=candidates[0]
                    if sc.is_symlink() or not sc.is_file(): raise ValueError(f'Unsafe XMP sidecar: {sc}')
                    pairs.append((sc,target.with_suffix(sc.suffix)))
            for a,b in pairs:
                if norm(a) in seen: continue
                seen.add(norm(a)); ops.append({'src':str(a),'dst':str(b),'stamp':stamp(a),'copy':mode=='copy','fast':mode=='trash','permanent':mode=='permanent','record':row.id})
    if validate_plan: validate(ops)
    return ops


def inspect_transfer(rows,mode,scope,destination):
    """Read-only preflight: compare bytes only when names actually collide."""
    ops=plan_files(rows,mode,scope,destination,validate_plan=False)
    existing={}; reserved={}; conflicts=[]; signatures={}
    def sig(p):
        k=(str(p),stamp(p))
        if k not in signatures: signatures[k]=digest(p)
        return signatures[k]
    incoming_sidecars={(x['record'],norm(Path(x['dst']).with_suffix('.xmp'))) for x in ops if Path(x['dst']).suffix.casefold()=='.xmp'}
    for o in ops:
        a,b=Path(o['src']),Path(o['dst']); parent=b.parent
        if parent not in existing:
            if parent.is_symlink() or getattr(parent,'is_junction',lambda:False)(): raise ValueError(f'Unsafe destination folder: {parent}')
            existing[parent]={p.name.casefold():p for p in parent.iterdir()} if parent.is_dir() else {}
        target=existing[parent].get(b.name.casefold()); queued=reserved.get(norm(b))
        # A destination RAW sidecar without a matching incoming sidecar is also a collision.
        orphan=None
        if b.suffix.casefold() in RAW and (o['record'],norm(b.with_suffix('.xmp'))) not in incoming_sidecars:
            orphan=existing[parent].get(b.with_suffix('.xmp').name.casefold())
        if b.suffix.casefold() in RAW and (o['record'],norm(b.with_suffix('.xmp'))) not in incoming_sidecars: o['no_sidecar']=True
        if target or queued or orphan:
            other=target or (Path(queued['src']) if queued else orphan)
            if other.is_symlink() or not other.is_file(): raise ValueError(f'Unsafe collision: {other}')
            identical=bool(not (orphan and not target and not queued) and stamp(a)[0]==stamp(other)[0] and sig(a)==sig(other))
            conflicts.append(dict(record=o['record'],src=str(a),dst=str(b),other=str(other),identical=identical,queued=bool(queued),orphan=str(orphan) if orphan else None,existing=str(target) if target else None,other_stamp=stamp(other),orphan_stamp=stamp(orphan) if orphan else None))
        reserved[norm(b)]=o
    if not conflicts: validate(ops)
    return ops,conflicts

def resolve_transfer(ops,conflicts,policy):
    """Return (destination backups, transfers). Backups are a separate undo batch."""
    if policy not in ('skip','rename','keep_existing','replace'): raise ValueError('Unknown collision policy')
    byrec=defaultdict(list); byconf=defaultdict(list)
    for o in ops: byrec[o['record']].append(dict(o))
    for c in conflicts: byconf[c['record']].append(c)
    backups=[]; transfers=[]; used=set(); existing={}; backed=set(); batch=uuid.uuid4().hex
    original_names={norm(o['dst']) for o in ops}
    def available(p):
        if p.parent not in existing: existing[p.parent]={x.name.casefold() for x in p.parent.iterdir()} if p.parent.is_dir() else set()
        return norm(p) not in used and norm(p) not in original_names and p.name.casefold() not in existing[p.parent]
    def trash(p,st,record,backup=False):
        return dict(src=str(p),dst=str(p.parent/'.photosync-trash'/batch/p.name),stamp=st,copy=False,fast=True,permanent=False,record=record,collision_backup=backup)
    for rec,items in byrec.items():
        cs=byconf[rec]
        if cs and policy=='skip': continue
        if cs and policy=='rename':
            n=2
            while True:
                dests=[Path(o['dst']).with_name(Path(o['dst']).stem+f'_{n}'+Path(o['dst']).suffix) for o in items]
                if all(available(p) and (p.suffix.casefold() not in RAW or available(p.with_suffix('.xmp'))) for p in dests): break
                n+=1
                if n>100000: raise ValueError('Unable to find a free name')
            for o,p in zip(items,dests): o['dst']=str(p)
        elif cs and policy=='keep_existing':
            # Only quarantine incoming files that have a real existing counterpart.
            # An unrelated sidecar or queued collision cannot authorize deleting a photo.
            if any(c['queued'] or not c['existing'] for c in cs): raise ValueError('Keep existing requires an actual existing file for each collision. Use Skip or Rename instead.')
            if any(o['copy'] for o in items): raise ValueError('Quarantine incoming is available only for Move.')
            colliding={norm(c['src']) for c in cs}; stems={Path(c['src']).stem.casefold() for c in cs if Path(c['src']).suffix.casefold() in RAW}
            for o in items:
                p=Path(o['src'])
                if norm(p) in colliding or (p.suffix.casefold()=='.xmp' and p.stem.casefold() in stems):
                    q=trash(p,o['stamp'],rec); q['guards']=[(c['existing'],c['other_stamp']) for c in cs]; transfers.append(q)
            # Do not move a noncolliding counterpart when the record was skipped.
            continue
        elif cs and policy=='replace':
            if any(c['queued'] for c in cs): raise ValueError('Two selected records want the same destination. Use Rename or Skip; nothing changed.')
            for c in cs:
                for field,st in (('existing',c['other_stamp']),('orphan',c['orphan_stamp'])):
                    if not c[field]: continue
                    p=Path(c[field]); k=norm(p)
                    if k not in backed: backups.append(trash(p,st,rec,True)); backed.add(k)
                # On case-sensitive filesystems retain actual destination spelling only for replacement of a matching name.
        for o in items:
            key=norm(o['dst'])
            if key in used: raise ValueError('Unresolved collision between selected files.')
            used.add(key); transfers.append(o)
    if backups: validate(backups)
    else: validate(transfers)
    return backups,transfers

def validate(ops):
    dest=set(); src={norm(o['src']) for o in ops}; existing={}
    for o in ops:
        a,b=Path(o['src']),Path(o['dst']); k=norm(b)
        if o.get('permanent'):
            if a.is_symlink() or not a.is_file() or tuple(o['stamp'])!=stamp(a): raise ValueError(f'Source missing or changed: {a}')
            continue
        if o.get('fast'): check_quarantine_path(a,b)
        for path,expected in o.get('guards',[]):
            guard=Path(path)
            if guard.is_symlink() or not guard.is_file() or stamp(guard)!=tuple(expected): raise ValueError(f'Collision counterpart changed or missing: {guard}. Nothing was deleted.')
        if a.is_symlink() or not a.is_file() or tuple(o['stamp'])!=stamp(a): raise ValueError(f'Source missing or changed: {a}')
        if k in dest or k in src or b.exists(): raise FileExistsError(f'Name collision: {b}')
        # Detect case-only collisions on case-sensitive test systems too.
        if b.parent not in existing: existing[b.parent]={x.name.casefold() for x in b.parent.iterdir()} if b.parent.is_dir() else set()
        if o.get('no_sidecar') and b.with_suffix('.xmp').name.casefold() in existing[b.parent]: raise FileExistsError(f'Unmatched destination XMP sidecar: {b.with_suffix(".xmp")}')
        if b.name.casefold() in existing[b.parent]: raise FileExistsError(f'Name collision: {b}')
        dest.add(k)

def digest(p):
    h=hashlib.sha256()
    with open(p,'rb') as f:
        for chunk in iter(lambda:f.read(1024*1024),b''): h.update(chunk)
    return h.digest()

def check_quarantine_path(a,b):
    # Quarantine must stay beside the original, never follow a redirected folder.
    for p in (b.parent,b.parent.parent):
        if p.is_symlink() or getattr(p,'is_junction',lambda:False)():
            raise ValueError(f'Unsafe quarantine directory: {p}')
    if b.parent.parent != a.parent/'.photosync-trash':
        raise ValueError(f'Invalid quarantine location: {b}')


def transfer(a,b,copy=False,*,fast=False,restoring=False):
    a,b=Path(a),Path(b)
    if fast: check_quarantine_path(b,a) if restoring else check_quarantine_path(a,b)
    b.parent.mkdir(parents=True,exist_ok=True)
    if b.exists() or b.is_symlink(): raise FileExistsError(str(b))
    if not copy:
        if os.name=='nt':
            # On Windows os.rename is a no-overwrite native move. Unlike hard
            # links, it works on exFAT/FAT32 and does not read image contents.
            try: os.rename(a,b); return
            except OSError as exc:
                if fast or (getattr(exc,'winerror',None)!=17 and exc.errno!=errno.EXDEV): raise
        else:
            try: os.link(a,b)
            except OSError:
                if fast: raise
            else:
                try: a.unlink()
                except Exception: b.unlink(); raise
                return
        if fast: raise OSError('Quarantine requires a same-volume metadata move; original retained.')
    before=stamp(a); created=False
    try:
        with a.open('rb') as f,b.open('xb') as g:
            created=True; shutil.copyfileobj(f,g,1024*1024); g.flush(); os.fsync(g.fileno())
        shutil.copystat(a,b)
        if stamp(a)!=before or digest(a)!=digest(b): raise OSError('Copy verification failed; original retained.')
        if not copy: a.unlink()
    except Exception:
        if created and a.exists(): b.unlink(missing_ok=True)
        raise

class Store:
    def __init__(self,base=DATA):
        self.base=Path(base); self.base.mkdir(parents=True,exist_ok=True)
        self.db=sqlite3.connect(self.base/'library.sqlite',timeout=30)
        self.db.execute('PRAGMA journal_mode=WAL'); self.db.execute('PRAGMA synchronous=FULL')
        self.db.execute('PRAGMA foreign_keys=ON')
        self.db.execute('create table if not exists marks (path text primary key, rating int, favorite int, flag text, rating_override int not null default 1)')
        if 'rating_override' not in {x[1] for x in self.db.execute('pragma table_info(marks)')}: self.db.execute('alter table marks add column rating_override int not null default 1')
        self.db.execute('create table if not exists operation_batches (id integer primary key, label text, time text)')
        self.db.execute('create table if not exists operation_entries (id integer primary key, batch_id integer references operation_batches(id) on delete cascade, payload text not null)')
        self.db.execute('create index if not exists operation_batch_idx on operation_entries(batch_id,id)')
        self.db.execute('create table if not exists journal_meta (key text primary key)'); self.db.commit()
        self.journal=self.base/'undo.json'
        # Import the old journal exactly once. Leave the original as a backup.
        self.db.execute('BEGIN IMMEDIATE')
        try:
            if not self.db.execute("select 1 from journal_meta where key='legacy_imported'").fetchone():
                old=json.loads(self.journal.read_text(encoding='utf-8')) if self.journal.exists() else []
                for batch in old:
                    bid=self.db.execute('insert into operation_batches(label,time) values (?,?)',(batch['label'],batch.get('time',''))).lastrowid
                    self.db.executemany('insert into operation_entries(batch_id,payload) values (?,?)',[(bid,json.dumps(o)) for o in batch['ops']])
                self.db.execute("insert into journal_meta values ('legacy_imported')")
            self.db.commit()
        except Exception:
            self.db.rollback(); self.db.close(); raise
    def apply(self,row):
        marks=[v for p in row.paths() if (v:=self.db.execute('select rating,favorite,flag,rating_override from marks where path=?',(norm(p),)).fetchone())]
        if marks:
            row.favorite=any(v[1] for v in marks); row.flag=next((v[2] for v in marks if v[2]),'')
            overrides=[v[0] for v in marks if v[3]]
            if overrides: row.rating=max(overrides); row.rating_source='Local override'
    def clear_rating_overrides(self,rows):
        self.db.executemany('update marks set rating_override=0 where path=?',((norm(p),) for row in rows for p in row.paths()))
        self.db.commit()
    def mark(self,row,rating_override=True):
        for p in row.paths(): self.db.execute('insert or replace into marks values (?,?,?,?,?)',(norm(p),row.rating,int(row.favorite),row.flag,int(rating_override)))
        self.db.commit()
    def migrate(self,a,b):
        v=self.db.execute('select rating,favorite,flag,rating_override from marks where path=?',(norm(a),)).fetchone()
        if v: self.db.execute('insert or replace into marks values (?,?,?,?,?)',(norm(b),*v))
        else: self.db.execute('delete from marks where path=?',(norm(b),))
    def history(self):
        batches={i:{'id':i,'label':label,'time':t,'ops':[]} for i,label,t in self.db.execute('select id,label,time from operation_batches order by id')}
        for i,bid,payload in self.db.execute('select id,batch_id,payload from operation_entries order by id'):
            entry=json.loads(payload); entry['id']=i; batches[bid]['ops'].append(entry)
        return list(batches.values())
    def update(self,o):
        self.db.execute('update operation_entries set payload=? where id=?',(json.dumps({k:v for k,v in o.items() if k!='id'}),o['id']))
    def execute(self,ops,label,progress=lambda a,b:None):
        if any(o.get('permanent') for o in ops): raise ValueError('Use explicit permanent deletion')
        validate(ops)
        # Journal all planned moves in one durable commit before touching the card.
        with self.db:
            bid=self.db.execute('insert into operation_batches(label,time) values (?,?)',(label,datetime.now().isoformat())).lastrowid
            entries=[]
            for o in ops:
                entry=dict(o,state='pending'); entry['id']=self.db.execute('insert into operation_entries(batch_id,payload) values (?,?)',(bid,json.dumps(entry))).lastrowid; entries.append(entry)
        for i,o in enumerate(entries):
            a,b=Path(o['src']),Path(o['dst'])
            if a.is_symlink() or stamp(a)!=tuple(o['stamp']): raise ValueError(f'Source changed: {a}')
            for path,expected in o.get('guards',[]):
                guard=Path(path)
                if guard.is_symlink() or not guard.is_file() or stamp(guard)!=tuple(expected): raise ValueError(f'Collision counterpart changed or missing: {guard}. Review journal before continuing.')
            transfer(a,b,o['copy'],fast=o.get('fast',False)); o.update(state='done',after=stamp(b))
            # One small indexed update per file; never rewrite prior batches.
            with self.db:
                self.update(o); self.migrate(a,b)
            progress(i+1,len(entries))
    def reconcile(self,o):
        a,b=Path(o['src']),Path(o['dst']); state=o['state']
        if state=='pending':
            if not b.exists() and a.is_file() and stamp(a)==tuple(o['stamp']): return
            if o.get('fast') and not a.exists() and a.parent.is_dir() and b.is_file() and stamp(b)==tuple(o['stamp']):
                o.update(state='done',after=stamp(b))
                with self.db: self.update(o); self.migrate(a,b)
                return
            raise ValueError(f'Interrupted transfer or unavailable card: {a} → {b}. Inspect before continuing.')
        if state=='undoing':
            if b.is_file() and stamp(b)==tuple(o['after']) and (o['copy'] or not a.exists()):
                o['state']='done'
            elif not b.exists() and b.parent.is_dir() and (o['copy'] or (a.is_file() and stamp(a)==tuple(o['after']))):
                o['state']='undone'
            else: raise ValueError(f'Interrupted Undo: {a} → {b}. Inspect before continuing.')
            with self.db: self.update(o)
        if state=='purging':
            if not b.parent.is_dir(): raise ValueError(f'Quarantine drive unavailable: {b}')
            if not b.exists(): o['state']='purged'
            elif b.is_file() and stamp(b)==tuple(o['after']): o['state']='done'
            else: raise ValueError(f'Interrupted purge: {b}. Inspect before continuing.')
            with self.db: self.update(o)
    def undo(self,progress=lambda a,b:None):
        h=self.history()
        if not h: raise ValueError('No operations to undo.')
        batch=h[-1]; ops=batch['ops']
        for o in ops: self.reconcile(o)
        done=[o for o in ops if o['state']=='done']
        for o in done:
            a,b=Path(o['src']),Path(o['dst'])
            if not b.is_file() or b.is_symlink() or tuple(o['after'])!=stamp(b) or (not o['copy'] and (a.exists() or a.is_symlink())): raise ValueError(f'Undo blocked by changed or occupied path: {b}')
        for i,o in enumerate(reversed(done)):
            a,b=Path(o['src']),Path(o['dst'])
            if stamp(b)!=tuple(o['after']): raise ValueError(f'Undo source changed: {b}')
            o['state']='undoing'
            with self.db: self.update(o)
            if o['copy']: b.unlink()
            else:
                is_trash=b.parent.parent==a.parent/'.photosync-trash'
                transfer(b,a,fast=is_trash,restoring=is_trash)
            o['state']='undone'
            with self.db:
                self.update(o)
                if not o['copy']: self.migrate(b,a)
            progress(i+1,len(done))
        with self.db: self.db.execute('delete from operation_batches where id=?',(batch['id'],))
    def purge_targets(self,roots):
        targets=[]
        for batch in self.history():
            for o in batch['ops']:
                p=Path(o['dst']); src=Path(o['src'])
                if p.parent.parent!=src.parent/'.photosync-trash' or not (o.get('collision_backup') or any(root in p.parents for root in roots)): continue
                self.reconcile(o)
                if o['state']!='done': continue
                check_quarantine_path(src,p)
                if p.is_symlink() or not p.is_file() or stamp(p)!=tuple(o['after']): raise ValueError(f'Quarantine file missing or changed: {p}. Resolve manually first.')
                targets.append(o)
        return targets
    def purge(self,targets,progress=lambda a,b:None):
        for i,o in enumerate(targets):
            p=Path(o['dst']); check_quarantine_path(Path(o['src']),p)
            if p.is_symlink() or stamp(p)!=tuple(o['after']): raise ValueError(f'Changed: {p}')
            o['state']='purging'
            with self.db: self.update(o)
            p.unlink(); o['state']='purged'
            with self.db: self.update(o)
            progress(i+1,len(targets))
