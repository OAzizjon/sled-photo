"""Local comparison regression test. Never uploads samples or writes to disk."""
from pathlib import Path
import io, os, hashlib, time, json
import numpy as np
from PIL import Image, ImageOps, ImageEnhance, ImageDraw
import photo

def encode(im,quality=88):
    data = io.BytesIO()
    im.save(data,format='JPEG',quality=quality)
    return data.getvalue()

def variants(im):
    w,h=im.size
    yield 'thumbnail',encode(im.resize((240,round(240*h/w))),35)
    yield 'mirror',encode(ImageOps.mirror(im))
    yield 'mono',encode(ImageOps.grayscale(im))
    yield 'exposure',encode(ImageEnhance.Brightness(im).enhance(1.38))
    yield 'rot90',encode(im.transpose(Image.Transpose.ROTATE_90))
    yield 'rot3',encode(im.rotate(3,resample=Image.Resampling.BICUBIC))
    yield 'crop10',encode(im.crop((w*.1,h*.1,w*.9,h*.9)))
    yield 'asym',encode(im.crop((w*.19,h*.05,w*.97,h*.83)))
    marked=im.copy()
    pen=ImageDraw.Draw(marked)
    pen.rectangle((0,h*.83,w,h),fill='#151b20')
    pen.text((20,h*.86),'NEWS  /  VERIFY',font_size=round(.08*h),fill='white')
    yield 'caption',encode(marked)
    yield 'screenshot',encode(ImageOps.expand(im,(26,48,26,80),fill='#222733'))
    yield 'mixed',encode(ImageOps.grayscale(im.crop((w*.08,h*.18,w*.88,h*.98))).resize((320,round(320*h/w))),43)

def dataset():
    folder=Path(os.environ['SystemRoot'])/'Web'
    paths=sorted((folder/'Screen').glob('*.jpg'))+sorted((folder/'Wallpaper').glob('Theme*/*.jpg'))
    used=set()
    for path in paths:
        key=hashlib.sha256(path.read_bytes()).digest()
        if key in used: continue
        used.add(key)
        with Image.open(path) as src:
            im=src.convert('RGB')
            im.thumbnail((720,540))
        yield im

def run():
    items=list(dataset())
    assert len(items)>=2
    refs=[photo.fingerprint(i) for i in items]
    hits={}
    times=[]
    false=[]
    def compare(i,raw):
        t=time.perf_counter()
        value=photo.compare(refs[i], raw, '')
        times.append((time.perf_counter()-t)*1000)
        return value.startswith(('\u041f\u043e\u0445\u043e\u0436','\u0412\u043e\u0437\u043c\u043e\u0436','\u0418\u0434\u0435\u043d\u0442'))
    for i,im in enumerate(items):
        for kind,raw in variants(im):
            hits[kind]=hits.get(kind,0)+int(compare(i,raw))
        other=encode(im)
        for j in range(len(items)):
            if i!=j and compare(j,other):
                false.append([i,j])
    print(json.dumps(dict(images=len(items),hits=hits,tp=sum(hits.values()),positive=len(items)*len(hits),
          negative=len(items)*(len(items)-1),false=false,p50p95ms=np.percentile(times,[50,95]).round(2).tolist())))
if __name__=='__main__':
    run()

# Independent wallpaper set, different crop and rotation
def variants(im):
    w,h=im.size
    yield 'thumbnail',encode(im.resize((180,round(180*h/w))),49)
    yield 'mirror',encode(ImageOps.mirror(im))
    yield 'mono',encode(ImageOps.grayscale(im))
    yield 'exposure',encode(ImageEnhance.Brightness(im).enhance(1.25))
    yield 'rot270',encode(im.transpose(Image.Transpose.ROTATE_270))
    yield 'rot-4',encode(im.rotate(-4,resample=Image.Resampling.BICUBIC))
    yield 'crop7',encode(im.crop((w*.07,h*.07,w*.93,h*.93)))
    yield 'asym',encode(im.crop((w*.08,h*.14,w*.94,h*.9)))
    marked=im.copy()
    pen=ImageDraw.Draw(marked)
    pen.rectangle((0,h*.8,w,h),fill='#151b20')
    pen.text((20,h*.86),'NEWS  /  VERIFY',font_size=round(.08*h),fill='white')
    yield 'caption',encode(marked)
    yield 'screenshot',encode(ImageOps.expand(im,(20,80,28,42),fill='#222733'))
    yield 'mixed',encode(ImageOps.grayscale(im.crop((w*.14,h*.08,w*.85,h*.82))).resize((320,round(320*h/w))),43)

def dataset():
    folder=Path(os.environ['SystemRoot'])/'Web'
    paths=sorted((folder/'touchkeyboard').glob('*.jpg'))+sorted((folder/'Wallpaper'/'Windows').glob('*.jpg'))+sorted((folder/'Wallpaper').glob('*.jpg'))
    used=set()
    for path in paths:
        key=hashlib.sha256(path.read_bytes()).digest()
        if key in used: continue
        used.add(key)
        with Image.open(path) as src:
            im=src.convert('RGB')
            im.thumbnail((720,540))
        yield im

def run():
    items=list(dataset())
    assert len(items)>=2
    refs=[photo.fingerprint(i) for i in items]
    hits={}
    times=[]
    false=[]
    def compare(i,raw):
        t=time.perf_counter()
        value=photo.compare(refs[i], raw, '')
        times.append((time.perf_counter()-t)*1000)
        return value.startswith(('\u041f\u043e\u0445\u043e\u0436','\u0412\u043e\u0437\u043c\u043e\u0436','\u0418\u0434\u0435\u043d\u0442'))
    for i,im in enumerate(items):
        for kind,raw in variants(im):
            hits[kind]=hits.get(kind,0)+int(compare(i,raw))
        other=encode(im)
        for j in range(len(items)):
            if i!=j and compare(j,other):
                false.append([i,j])
    print(json.dumps(dict(images=len(items),hits=hits,tp=sum(hits.values()),positive=len(items)*len(hits),
          negative=len(items)*(len(items)-1),false=false,p50p95ms=np.percentile(times,[50,95]).round(2).tolist())))
if __name__=='__main__':
    run()
