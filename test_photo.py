import random, unittest
from PIL import Image, ImageDraw, ImageOps
import photo

def drawings():
    rng=random.Random(412)
    def color():
        return tuple(rng.randrange(256) for _ in range(3))
    for i in range(32):
        im=Image.new('RGB',(590,410),color())
        pen=ImageDraw.Draw(im)
        for j in range(26):
            x,y=rng.randrange(510),rng.randrange(350)
            draw=rng.choice((pen.rectangle,pen.ellipse))
            draw((x,y,x+rng.randrange(15,137),y+rng.randrange(16,112)),fill=color())
        yield im

class Geometry(unittest.TestCase):
    def test_drawings(self):
        images=list(drawings())
        counts=[0]*4
        for i,pic in enumerate(images):
            ref=photo.fingerprint(pic)
            for j,v in enumerate([pic.crop((77,23,558,305)),pic.crop((54,76,424,398)),
                                  ImageOps.grayscale(pic.crop((33,29,539,330))),images[i-1]]):
                verdict=photo.compare(ref,photo.jpeg(v),'')
                counts[j]+=verdict.startswith(('Похожая','Возможно','Идентичный'))
        print('Synthetic crops / mixed / unrelated',counts)
        self.assertGreaterEqual(min(counts[:3]),22)
        self.assertEqual(counts[3],0)
if __name__=='__main__':
    unittest.main()
