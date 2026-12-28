"""Controlled paired benchmark on local Windows backgrounds. Nothing leaves the PC."""
from benchmark import dataset, encode
from PIL import ImageDraw
from statistics import median
from time import perf_counter
import photo,sled,registration


def edit(image):
    w,h=image.size
    cut=image.crop((round(w*.14),round(h*.12),round(w*.86),round(h*.85)))
    pen=ImageDraw.Draw(cut)
    pen.rectangle((15,20,.39*w,.15*h),fill='#102337')
    pen.text((22,23),'DEMO 2025',font_size=int(.055*h),fill='white')
    return encode(cut,quality=80)


def measure():
    assert registration.cv2 is not None, 'Install OpenCV first'
    images=list(dataset())
    edits=[edit(im) for im in images]
    assert len(images)>1
    for offset in (0,1):
        initial=after=0
        times=[]
        for i,image in enumerate(images):
            candidate=edits[(i+offset)%len(images)]
            start=perf_counter()
            row={'status':photo.compare(photo.fingerprint(image),candidate,'')}
            initial+=row['status'].startswith(('Похожая','Возможно','Идентичный'))
            sled.refine_match(photo.jpeg(image),sled.preview_image(candidate),row)
            after+=row['status'].startswith(('Похожая','Возможно','Идентичный'))
            times.append((perf_counter()-start)*1000)
        print('own' if not offset else 'next',len(images),'before',initial,'after',after,'median_ms',round(median(times)),flush=True)


if __name__=='__main__':
    measure()
