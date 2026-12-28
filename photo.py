import io, base64, hashlib, os, json, shutil, subprocess, warnings, sys
from pathlib import Path
import xml.etree.ElementTree as ET
import numpy as np
from PIL import Image, ImageCms, ExifTags, ImageOps, IptcImagePlugin

ROOT = Path(__file__).resolve().parent
MAX = 48*1024*1024
Image.MAX_IMAGE_PIXELS = 60_000_000
warnings.simplefilter('error', Image.DecompressionBombWarning)
FORMATS = ['JPEG','PNG','WEBP','GIF','TIFF','BMP','AVIF','JPEG2000']
if (ROOT/'tools/heic').is_dir():
    sys.path.append(str(ROOT/'tools/heic'))
try:
    import pillow_heif
    pillow_heif.register_heif_opener()
    FORMATS.append('HEIF')
except ImportError:
    pass


def string(v):
    if isinstance(v, bytes):
        try:
            if v.startswith(b'UNICODE\0'):
                return v[8:].decode('utf-16-be').strip('\0')[:4096]
            s = v.removeprefix(b'ASCII\0\0\0').decode()
            if any(ord(x)<9 for x in s):
                raise ValueError()
            v = s
        except ValueError:
            return f'Бинарные данные · {len(v)} байт'
    if isinstance(v,(tuple,list)):
        return ', '.join(map(string,v[:128]))[:4096]
    return str(v).strip(' \0')[:4096]


def coords(tags):
    def d(t,ref,pos,neg,bound):
        a,b,c = map(float,tags[t])
        n = a+b/60+c/3600
        r = string(tags[ref])
        if r not in (pos,neg) or not (0<=n<=bound and 0<=b<60 and 0<=c<60):
            raise ValueError()
        return round(n if r==pos else -n,7)
    return [d(2,1,'N','S',90),d(4,3,'E','W',180)]


def fields(im):
    out,notes,gps = {},[],None
    def put(group,key,v):
        tag = f'{group} · {key}'
        i = 1
        while tag in out:
            i += 1
            tag = f'{group} · {key} ({i})'
        if len(out)<5000:
            out[tag] = string(v)
    try:
        ex = im.getexif()
        for group,idx in [('EXIF',None),('EXIF',34665),('GPS',34853),('Interop',40965),('IFD1',-1)]:
            try:
                tags = ex if idx is None else ex.get_ifd(idx)
            except KeyError:
                continue
            for k,v in tags.items():
                if k not in [34665,34853,40965]:
                    put(group,(ExifTags.GPSTAGS if idx==34853 else ExifTags.TAGS).get(k,hex(k)),v)
            if idx==34853 and tags:
                try:
                    gps = coords(tags)
                except Exception:
                    notes.append('Неполные GPS-теги.')
    except Exception:
        notes.append('Не удалось извлечь часть EXIF.')
    try:
        for k,v in (IptcImagePlugin.getiptcinfo(im) or {}).items():
            put('IPTC',k,v)
    except Exception:
        notes.append('Ошибка IPTC.')
    for k,v in im.info.items():
        if k=='icc_profile' and v:
            try:
                profile = ImageCms.ImageCmsProfile(io.BytesIO(v))
                put('ICC','Название',ImageCms.getProfileName(profile).strip())
                put('ICC','Описание',ImageCms.getProfileInfo(profile).strip())
            except Exception:
                notes.append('Не удалось разобрать цветовой профиль.')
        elif k in ('xmp','XML:com.adobe.xmp'):
            try:
                xml = v if isinstance(v,bytes) else v.encode()
                if len(xml)>2000000 or b'<!DOCTYPE' in xml.upper():
                    raise ValueError()
                for el in ET.fromstring(xml.strip(b'\0')).iter():
                    for key,value in el.attrib.items():
                        put('XMP',key.split('}')[-1],value)
                    if el.text and el.text.strip():
                        put('XMP',el.tag.split('}')[-1],el.text.strip())
            except Exception:
                notes.append('Ошибка XMP.')
        elif k not in ('exif','photoshop','icc_profile'):
            put('Image',k,v)
    return out,notes,gps


def native_tags(raw):
    try:
        loc=str(ROOT/'tools/tags')
        if loc not in sys.path: sys.path.append(loc)
        import exifread
        tags=exifread.process_file(io.BytesIO(raw),details=True,extract_thumbnail=False)
        return {'ExifRead · '+k:string(v) for k,v in tags.items() if k.startswith(('MakerNote','Thumbnail','Interoperability')) or '0x' in k},'ExifRead + Pillow'
    except Exception:
        return {},'Pillow'


def extra(raw):
    exe = ROOT/'tools'/'exiftool.exe'
    if not exe.is_file():
        exe = ROOT/'tools/node_modules/exiftool-vendored.exe/bin/exiftool.exe'
    if not exe.exists():
        exe = shutil.which('exiftool.exe')
    if not exe:
        return native_tags(raw)
    try:
        p = subprocess.run([str(exe),'-config','','-j','-G1:4','-a','-u','-ee','-'],input=raw,
                           capture_output=True,timeout=18,creationflags=subprocess.CREATE_NO_WINDOW)
        return {k.replace(':',' · '):string(v) for k,v in json.loads(p.stdout)[0].items()
                if k!='SourceFile' and not k.startswith(('System:','ExifTool:'))},'ExifTool + Pillow'
    except Exception:
        return native_tags(raw)


def rgb(im):
    im = ImageOps.exif_transpose(im)
    if 'A' in im.getbands() or 'transparency' in im.info:
        layer = im.convert('RGBA')
        im = Image.new('RGB',layer.size,'white')
        im.paste(layer,mask=layer.getchannel('A'))
    return im.convert('RGB')


def jpeg(pic):
    pic = pic.copy()
    pic.thumbnail((1440,1440),Image.Resampling.LANCZOS)
    pic.info.clear()
    stream = io.BytesIO()
    pic.save(stream,format='JPEG',quality=90,optimize=True)
    return stream.getvalue()


def fingerprint(pic):
    small = np.array(pic.resize((32,32),Image.Resampling.LANCZOS),dtype=float)
    grey = small @ [0.299,0.587,0.114]
    basis = np.cos(np.pi/32*np.outer(np.arange(8),np.arange(32)+.5))
    ac = (basis @ grey @ basis.T).flatten()[1:]
    return np.packbits(ac>np.median(ac)).tobytes().hex(), small, float(grey.std()), _grid(pic), pic.width/pic.height



# Geometric validation on local luminance and edges.
def _grid(pic):
    return np.asarray(pic.convert('L').resize((48,48),Image.Resampling.LANCZOS),dtype=np.float32)

def _signature(array):
    raw = array.astype(np.float32)
    high = 4*raw - np.roll(raw,1,0)-np.roll(raw,-1,0)-np.roll(raw,1,1)-np.roll(raw,-1,1)
    high[0,:]=high[-1,:]=0
    high[:,0]=high[:,-1]=0
    return raw,high

def _corr(a,b):
    x,y=a-a.mean(),b-b.mean()
    return float((x*y).sum()/np.sqrt((x*x).sum()*(y*y).sum()+1e-6))

def _check(a,b):
    light=_corr(a,b)
    if light<.95: return False
    edge=_corr(_signature(a)[1],_signature(b)[1])
    return light>.95 and edge>.55

def _score(samples, target):
    samples = samples - samples.mean(axis=1,keepdims=True)
    target = target - target.mean()
    norm = np.einsum('ij,ij->i',samples,samples)
    return np.einsum('ij,j->i',samples,target)/np.sqrt(np.maximum(norm,16*len(target))*max(1,target@target))


def _lookup(boxes, n):
    left,top,right,bottom = boxes.T
    t = (np.arange(n,dtype=np.float32)+.5)/n
    x = (left[:,None]+(right-left)[:,None]*t).astype(np.int32)
    y = (top[:,None]+(bottom-top)[:,None]*t).astype(np.int32)
    return (48*y[:,:,None]+x[:,None,:]).reshape(len(boxes),-1)


from functools import lru_cache

@lru_cache(maxsize=24)
def _windows(ratio):
    boxes=[]
    for length in range(28,49,2):
        w = min(length,round(length*ratio))
        h = min(length,round(length/ratio))
        if min(w,h)<18:
            continue
        for y in range(0,49-h,2):
            for x in range(0,49-w,2):
                boxes.append((x,y,x+w,y+h))
    if not boxes:
        return None
    boxes=np.array(boxes,dtype=np.int32)
    return boxes,_lookup(boxes,8)


_OFFSETS=np.indices((5,5,5,5)).reshape(4,-1).T.astype(np.int32)-2

def _fit(a,b,ratio):
    if .95<ratio<1.05:
        image=Image.fromarray(b)
        for margin in (3,5,7,9):
            w=48-2*margin
            if _check(a[margin:-margin,margin:-margin],np.asarray(image.resize((w,w),Image.Resampling.LANCZOS))):
                return True
    target=b.reshape(8,6,8,6).mean(axis=(1,3)).ravel()
    best=.72
    box=None
    for aspect in dict.fromkeys((max(.01,round(ratio,2)),1.0)):
        windows=_windows(aspect)
        if windows is None: continue
        boxes,lookup=windows
        scores=_score(a.ravel()[lookup],target)
        i=scores.argmax()
        if scores[i]>best:
            best,box=scores[i],boxes[i]
    if box is None:
        return False
    boxes=_OFFSETS+box
    boxes=boxes[(boxes[:,:2].min(axis=1)>=0)&(boxes[:,2:].max(axis=1)<=48)]
    target=b.reshape(16,3,16,3).mean(axis=(1,3)).ravel()
    scores=_score(a.ravel()[_lookup(boxes,16)],target)
    if scores.max()<.82:
        return False
    image=Image.fromarray(b)
    for i in np.argpartition(-scores,min(10,len(scores)-1))[:10]:
        l,u,r,d=boxes[i]
        sample=np.asarray(image.resize((int(r-l),int(d-u)),Image.Resampling.LANCZOS))
        if _check(a[u:d,l:r],sample):
            return True
    return False

def _compatible(ref,pic):
    left=ref[1].mean(axis=(0,1))
    right=np.asarray(pic.resize((1,1)),dtype=float)[0,0]
    if min(np.ptp(left),np.ptp(right))<5:
        return True
    return max(left.mean(),right.mean())<1.65*min(left.mean(),right.mean()) and np.abs(left/left.mean()-right/right.mean()).max()<.42


def compare(ref,raw,sha,*,max_pixels=20_000_000):
    if hashlib.sha256(raw).hexdigest()==sha:
        return 'Идентичный файл'
    with Image.open(io.BytesIO(raw),formats=FORMATS) as im:
        if im.width*im.height>max_pixels:
            return 'Превью слишком большое'
        im.thumbnail((320,320))
        pic=rgb(im)
    a=ref[3]
    b=_grid(pic)
    if min(a.std(),b.std())<5:
        return 'Сходство не подтверждено · мало деталей'
    for name,test in [('Похожая копия',b),('Возможно, отражение',b[:,::-1]),
                      ('Похожая копия · поворот 90°',np.rot90(b,-1)),('Похожая копия · поворот 180°',np.rot90(b,2)),
                      ('Похожая копия · поворот 270°',np.rot90(b,1))]:
        if _check(a,test):
            if not _compatible(ref,pic): return 'Сходство не подтверждено · цвет отличается'
            return name
    if _check(a[1:37,1:47],b[1:37,1:47]) and _corr(a,b)>.42:
        return 'Похожая копия · проверьте нижнюю часть'
    if _corr(a,b)>.58:
        for angle in (3,-3,4,-4,6,-6):
            rotated=_grid(pic.convert('L').rotate(angle,resample=Image.Resampling.BILINEAR))
            if _check(a[5:-5,5:-5],rotated[5:-5,5:-5]):
                return 'Похожая копия · наклон'
    # Crop a flat surround (messenger frames / screenshots), then verify.
    luma = np.asarray(pic.convert('L'),dtype=np.float32)
    h,w=luma.shape
    for axis in (0,1):
        idx=np.flatnonzero(luma.std(axis=axis)>6)
        if idx.size>0:
            if axis==0: left,right=int(idx[0]),int(idx[-1])+1
            else: top,bottom=int(idx[0]),int(idx[-1])+1
        else:
            break
    else:
        if (right-left)>.5*w and (bottom-top)>.5*h and (right-left)*(bottom-top)<.94*w*h:
            margin=max(2,round(min(h,w)*.008))
            if right-left>2*margin and bottom-top>2*margin:
                inner=_grid(pic.crop((left+margin,top+margin,right-margin,bottom-margin)))
                if _check(a,inner):
                    return 'Похожая копия · рамка'
    ratio=(pic.width/pic.height)/ref[4]
    if _fit(a,b,ratio) or _fit(b,a,1/ratio):
        return 'Похожая копия · кадрирование'
    return 'Сходство не подтверждено'


def analyze(raw,name):
    if len(raw)>MAX:
        raise ValueError()
    with Image.open(io.BytesIO(raw),formats=FORMATS) as im:
        if im.width*im.height>60_000_000:
            raise ValueError()
        meta,notes,gps = fields(im)
        fmt,size = im.format,im.size
        if getattr(im,'is_animated',False):
            notes.append('Взят первый кадр.')
        im.thumbnail((2200,2200),Image.Resampling.LANCZOS)
        pic = rgb(im)
    ref = fingerprint(pic)
    palette = pic.resize((100,100)).quantize(colors=5)
    colors = palette.getpalette()
    swatches = ['#%02x%02x%02x'%tuple(colors[i*3:i*3+3]) for _,i in sorted(palette.getcolors(),reverse=True)]
    more,reader = extra(raw)
    meta.update(more)
    result = dict(name=name[:220],fmt=fmt,size=size,bytes=len(raw),sha=hashlib.sha256(raw).hexdigest(),
                  phash=ref[0],palette=swatches,meta=meta,gps=gps,notes=notes,reader=reader)
    return result,jpeg(pic),ref


def recognize(clean):
    try:
        cmd = (ROOT/'ocr.ps1').read_text(encoding='utf-8')
        exe = Path(os.environ['SystemRoot'])/'System32/WindowsPowerShell/v1.0/powershell.exe'
        p = subprocess.run([str(exe),'-NoProfile','-NonInteractive','-Command',cmd],
                           input=base64.b64encode(clean),capture_output=True,timeout=25,
                           creationflags=subprocess.CREATE_NO_WINDOW)
        if p.returncode:
            raise ValueError()
        return p.stdout.decode('utf-8-sig').strip()[:6000]
    except Exception:
        return 'OCR недоступен'


def ocr(clean):
    value = recognize(clean)
    if value == 'OCR недоступен':
        return value
    if len(value)<350:
        with Image.open(io.BytesIO(clean)) as im:
            # The brightest colour channel can separate dark letters on a red or blue sign.
            from PIL import ImageChops
            r,g,b = im.convert('RGB').split()
            mono = ImageOps.autocontrast(ImageChops.lighter(r,ImageChops.lighter(g,b)),cutoff=1)
            scale = min(2,1900/max(im.size))
            mono = mono.resize(tuple(max(1,round(x*scale)) for x in im.size),Image.Resampling.LANCZOS)
            buf = io.BytesIO()
            mono.save(buf,format='PNG')
            alt = recognize(buf.getvalue())
            if alt and alt!='OCR недоступен':
                lines = [line for line in alt.splitlines() if line and line.casefold() not in value.casefold()]
                if lines:
                    value += ('\n\nПосле усиления контраста\n' if value else '')+'\n'.join(lines)
    return value or 'Текст не обнаружен'
