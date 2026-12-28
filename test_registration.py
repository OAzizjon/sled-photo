"""Offline checks using the bundled demo. No screenshots, files written or network."""
import base64
import io
from pathlib import Path
import unittest
from unittest.mock import patch

import numpy as np
from PIL import Image, ImageDraw, ImageOps

import registration


def jpeg(image, limit=880):
    image = image.copy()
    image.thumbnail((limit, limit))
    stream = io.BytesIO()
    image.save(stream, 'JPEG', quality=90)
    return stream.getvalue()


def decode(url):
    prefix, payload = url.split(',', 1)
    if prefix != 'data:image/jpeg;base64':
        raise ValueError('Unexpected image format')
    with Image.open(io.BytesIO(base64.b64decode(payload, validate=True))) as image:
        return np.asarray(image.convert('RGB'))


class Limits(unittest.TestCase):
    def test_missing_opencv(self):
        with patch.object(registration, 'cv2', None):
            self.assertIsNone(registration.register(b'x', b'y'))

    def test_small_or_oversized_input(self):
        for raw in [None, b'', b'x' * (12 * 1024 * 1024 + 1), jpeg(Image.new('RGB', (63, 100)))]:
            self.assertIsNone(registration._preview(raw))


@unittest.skipUnless(hasattr(registration.cv2, 'SIFT_create'), 'OpenCV SIFT unavailable')
class CropRegistration(unittest.TestCase):
    @staticmethod
    def smooth(seed):
        # Few high-frequency corners, but distinctive large contours.
        grid = np.random.default_rng(seed).integers(15, 220, (13, 17), dtype=np.uint8)
        field = Image.fromarray(grid).resize((640, 492), Image.Resampling.BICUBIC)
        return field.convert('RGB')

    @staticmethod
    def label(image):
        copy = image.copy()
        pen = ImageDraw.Draw(copy)
        pen.rectangle((0, 0, copy.width, copy.height//6), fill='#122234')
        pen.text((10, 8), 'REFERENCE 24', font_size=19, fill='white')
        return copy

    @patch.object(registration, '_features', return_value=None)
    def test_crop_without_keypoints(self, _):
        original = self.smooth(102)
        crop = original.crop((42, 93, 575, 437))
        ImageDraw.Draw(crop).rectangle((267, 149, 390, 207), fill='#fd7f30')
        result = registration.register(jpeg(original), jpeg(crop))
        self.assertIsNotNone(result)
        self.assertAlmostEqual(100*533*344/(640*492), result['coverage'], delta=.1)
        self.assertGreaterEqual(result['inliers'], 20)
        self.assertTrue(3 < result['changed'] < 6)

    @patch.object(registration, '_features', return_value=None)
    def test_resized_copy_with_top_banner(self, _):
        original = self.smooth(32)
        crop = original.crop((65, 61, 545, 421)).resize((320, 240))
        result = registration.register(jpeg(original), jpeg(self.label(crop)))
        self.assertIsNotNone(result)
        self.assertAlmostEqual(100*480*360/(640*492), result['coverage'], delta=1.5)
        self.assertGreaterEqual(result['inliers'], 20)
        self.assertTrue(11 < result['changed'] < 24)

    @patch.object(registration, '_features', return_value=None)
    def test_unrelated_and_ambiguous(self, _):
        first, second = (self.label(self.smooth(i)) for i in [54, 16])
        self.assertIsNone(registration.register(jpeg(first), jpeg(second)))
        repeated = np.tile(np.random.default_rng(54).integers(0, 256, (32, 32), dtype=np.uint8), (16, 16))
        tile = Image.fromarray(repeated)
        self.assertIsNone(registration.register(jpeg(tile), jpeg(tile.crop((64, 64, 448, 448)))))
        flat = Image.new('RGB', (506, 378), '#789abc')
        self.assertIsNone(registration.register(jpeg(flat), jpeg(self.label(flat))))


@unittest.skipUnless(hasattr(registration.cv2, 'SIFT_create'), 'OpenCV SIFT unavailable')
class DemoRegistration(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.png = Path(__file__).with_name('demo.png').read_bytes()
        with Image.open(io.BytesIO(cls.png)) as image:
            cls.image = image.convert('RGB')
        cls.original = jpeg(cls.image, 1440)
        cls.crop = cls.image.crop((220, 100, 1370, 910))

    def test_crop_matches_original_frame(self):
        result = registration.register(self.original, jpeg(self.crop))
        self.assertIsNotNone(result)
        expected = 100 * self.crop.width * self.crop.height / (self.image.width * self.image.height)
        self.assertAlmostEqual(result['coverage'], expected, delta=.6)
        self.assertLess(result['changed'], .6)
        self.assertIsInstance(result['inliers'], int)
        self.assertGreaterEqual(result['inliers'], 12)
        aligned = decode(result['aligned'])
        self.assertEqual((640, 960, 3), aligned.shape)
        self.assertEqual(aligned.shape, decode(result['heatmap']).shape)
        ref = np.asarray(self.image.resize((960, 640))).astype(float)
        inside = np.s_[80:550, 150:840]
        self.assertLess(np.abs(aligned[inside] - ref[inside]).mean(), 10)
        self.assertLess(aligned[10:40, 10:40].std(axis=(0, 1)).max(), 3)

    def test_caption_is_localized_in_original_coordinates(self):
        marked = self.crop.copy()
        ImageDraw.Draw(marked).text((55, 50), 'NEWS 2026', font_size=130, fill='white',
                                    stroke_width=3, stroke_fill='black')
        result = registration.register(self.original, jpeg(marked))
        self.assertIsNotNone(result)
        self.assertAlmostEqual(result['coverage'], 59.2, delta=.6)
        self.assertTrue(1 < result['changed'] < 10)
        heat = decode(result['heatmap']).astype(float)
        hot = heat[:, :, 0] - heat[:, :, 2] > 120
        self.assertGreater(hot.sum(), 1000)
        self.assertGreater(hot[80:225, 155:710].sum(), .97 * hot.sum())
        self.assertFalse(hot[:55].any())

    def test_rotated_and_mirrored_copy(self):
        copy = ImageOps.mirror(self.crop).transpose(Image.Transpose.ROTATE_90)
        result = registration.register(self.png, jpeg(copy))
        self.assertIsNotNone(result)
        self.assertAlmostEqual(result['coverage'], 59.2, delta=.7)
        self.assertLess(result['changed'], 1)

    def test_small_compressed_preview(self):
        result = registration.register(self.original, jpeg(self.crop, 240))
        self.assertIsNotNone(result)
        self.assertAlmostEqual(result['coverage'], 59.2, delta=1)
        self.assertLess(result['changed'], 1.5)

    def test_no_registration_for_unrelated_or_unusable_input(self):
        noise = np.random.default_rng(736).integers(0, 256, size=(480, 720, 3), dtype=np.uint8)
        for raw in [b'not an image', jpeg(Image.new('RGB', (720, 480), '#dddddd')),
                    jpeg(Image.fromarray(noise))]:
            self.assertIsNone(registration.register(self.original, raw))

    def test_reject_tiny_common_patch(self):
        # A shared logo or inset should not determine alignment of unrelated scenes.
        shared = self.image.crop((400, 420, 700, 620))
        self.assertIsNone(registration.register(self.original, jpeg(shared)))
        synthetic = Image.new('RGB', self.image.size, '#193038')
        synthetic.paste(shared, (400, 420))
        self.assertIsNone(registration.register(self.original, jpeg(synthetic)))


if __name__ == '__main__':
    unittest.main(verbosity=2)
