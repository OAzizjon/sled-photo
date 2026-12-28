"""Stress test independent crop shapes and resizes, including shared stamp on unrelated images."""
from pathlib import Path
import os
import random
import json
from statistics import median
from time import perf_counter
from PIL import Image, ImageDraw
from benchmark import encode
import photo, sled, registration


def photos():
    root=Path(os.environ['SystemRoot'])/'Web'
    paths=sorted((root/'Screen').glob('*.jpg'))+sorted((root/'Wallpaper').glob('Theme*/*.jpg'))
    for path in paths:
        with Image.open(path) as im:
            src=im.convert('RGB')
            src.thumbnail((900,640))
            yield src


def stamp(im):
    out=im.copy()
    w,h=out.size
    pen=ImageDraw.Draw(out)
    pen.rectangle((0,h*.78,w,h),fill='#0d3650')
    pen.text((w*.05,h*.81),'PHOTO REPORT  •  2026',fill='white',font_size=max(12,round(h*.075)))
    return out


def measure():
    assert registration.cv2 is not None
    rng=random.Random(38714)
    images=list(photos())
    assert len(images)>1
    controls=[]
    edits=[]
    for im in images:
        w,h=im.size
        crop=im.crop((int(w*rng.uniform(.02,.27)),int(h*rng.uniform(.02,.19)),
                      int(w*rng.uniform(.76,.98)),int(h*rng.uniform(.78,.96))))
        k=rng.uniform(.58,.93)
        resized=crop.resize((round(crop.width*k),round(crop.height*k)),Image.Resampling.LANCZOS)
        edits.append(encode(stamp(resized),quality=66))
        controls.append(encode(stamp(im),quality=66))
    for group in ('cropped_resized','other_same_stamp'):
        rows=[]
        for i,im in enumerate(images):
            source,copy=(im,edits[i]) if group=='cropped_resized' else (stamp(im),controls[(i+1)%len(images)])
            t=perf_counter()
            row={'status':photo.compare(photo.fingerprint(source),copy,'')}
            def matched():
                return int(row['status'].startswith(('Похожая','Возможно','Идентичный')))
            before=matched()
            sled.refine_match(photo.jpeg(source),sled.preview_image(copy),row)
            rows.append((before,matched(),(perf_counter()-t)*1000))
        print(json.dumps(dict(group=group,n=len(rows),before=sum(r[0] for r in rows),
            after=sum(r[1] for r in rows),median_ms=round(median(r[2] for r in rows)),
            exceptions=[i for i,r in enumerate(rows) if r[1]!=int(group=='cropped_resized')])))


if __name__=='__main__':
    measure()
