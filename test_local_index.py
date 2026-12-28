"""Synthetic images, no network. All databases live in a temporary directory."""
from concurrent.futures import ThreadPoolExecutor
from hashlib import sha256
import io
from pathlib import Path
from random import Random
import sqlite3
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from PIL import Image, ImageDraw, ImageOps
import local_index as li


def picture(seed=1):
    rng = Random(seed)
    image = Image.new('RGB', (420, 300), '#eeeeee')
    draw = ImageDraw.Draw(image)
    for _ in range(65):
        x, y = rng.randrange(390), rng.randrange(280)
        draw.ellipse((x, y, x+rng.randrange(15, 120), y+rng.randrange(15, 95)),
                     fill=tuple(rng.randrange(255) for _ in range(3)))
    return image


def encode(image):
    out = io.BytesIO()
    meta = Image.Exif()
    meta[315] = 'ORIGINAL_PRIVATE_AUTHOR'
    image.save(out, 'JPEG', quality=92, exif=meta)
    return out.getvalue()


def source(number=1, photo=1, **kwargs):
    row = dict(url=f'https://t.me/sample/{number}', title='Тест', engine='Telegram',
               thumb=f'https://img.example.org/{photo}?secret=PRIVATE_SIGNATURE',
               compared='Вложение публикации', date='2023-06-05', dateSource='Telegram',
               checkedUTC='2026-02-03T11:10:00+00:00', description='PRIVATE_DESCRIPTION',
               status='Идентичный файл', previewId='PRIVATE_ID')
    row.update(kwargs)
    return row


class Offline(unittest.TestCase):
    def setUp(self):
        work = Path(__file__).resolve().parents[2]/'work'
        directory = TemporaryDirectory(dir=work if work.is_dir() else None)
        self.addCleanup(directory.cleanup)
        self.path = Path(directory.name)/'Тест #1'/'public.db'
        self.index = li.Index(self.path)
        self.raw = encode(picture())
        block = patch('socket.getaddrinfo', side_effect=AssertionError('Unexpected DNS lookup'))
        block.start()
        self.addCleanup(block.stop)

    def test_no_implicit_creation(self):
        self.assertEqual(self.index.stats(), {'count':0, 'bytes':0})
        self.assertEqual(self.index.find(self.raw), [])
        self.index.clear()
        self.assertFalse(self.path.parent.exists())

    def test_restart_removes_original_tags_and_verdict(self):
        raw = encode(picture().resize((1050,750)))
        row = source(previewSHA256=sha256(raw).hexdigest(), pageSHA256='0'*64)
        self.assertTrue(self.index.add(row, raw))
        other = li.Index(self.path)
        self.assertEqual(other.stats(), {'count':1, 'bytes':self.path.stat().st_size})
        [(item, jpeg)] = other.find(self.raw)
        self.assertEqual(item['engine'], 'Локальный индекс')
        self.assertEqual(item['originEngine'], row['engine'])
        self.assertTrue(item['localIndex'])
        for key in ('date', 'dateSource', 'url', 'title', 'compared','checkedUTC','previewSHA256','pageSHA256'):
            self.assertEqual(item[key], row[key])
        self.assertEqual(item['status'], 'Без проверки')
        self.assertNotIn('thumb', item)
        for secret in (raw, b'PRIVATE_DESCRIPTION', b'PRIVATE_ID', b'PRIVATE_SIGNATURE', b'ORIGINAL_PRIVATE_AUTHOR'):
            self.assertNotIn(secret, self.path.read_bytes())
        with Image.open(io.BytesIO(jpeg)) as sample:
            self.assertEqual(sample.format, 'JPEG')
            self.assertLessEqual(max(sample.size), 768)
            self.assertFalse(sample.getexif())
        self.assertFalse(other.add(item,jpeg))
        other.clear()
        self.assertEqual(self.index.stats(), {'count':0, 'bytes':0})
        self.assertNotIn(row['url'].encode(), self.path.read_bytes())
        self.assertEqual(self.index.find(self.raw), [])

    def test_album_update_dedup_and_crossposts(self):
        photo2 = encode(picture(2))
        self.index.add(source(), self.raw)
        self.index.add(source(photo=1, title='Обновлено'), self.raw)
        self.index.add(source(photo=2), photo2)
        self.index.add(source(number=2), self.raw)
        self.assertEqual(self.index.stats()['count'], 3)
        self.assertEqual(self.index.find(photo2, 1)[0][0]['previewSHA256'], sha256(photo2).hexdigest())
        titles = {r['title'] for r, _ in self.index.find(self.raw, 2)}
        self.assertIn('Обновлено', titles)
        self.index.add(source(photo=2), encode(picture(3)))
        self.index.add(source(photo=3), self.raw)
        self.assertEqual(self.index.stats()['count'], 3)
        self.assertNotIn(sha256(photo2).hexdigest(),
                         [r['previewSHA256'] for r, _ in self.index.find(self.raw)])

    def test_thumbnail_cannot_replace_post_binding(self):
        self.index.add(source(), self.raw)
        weak = source(compared='Миниатюра поиска',pageStatus='Страница недоступна')
        self.assertFalse(self.index.add(weak,self.raw))
        self.assertEqual(self.index.find(self.raw)[0][0]['compared'], 'Вложение публикации')
        weak['url'] = 'https://example.org/2'
        self.assertTrue(self.index.add(weak,self.raw))
        item = next(r for r,_ in self.index.find(self.raw) if r['url']==weak['url'])
        self.assertEqual(item['compared'], weak['compared'])
        self.assertEqual(item['pageStatus'], weak['pageStatus'])

    def test_link_without_media_url_and_multiple_attachments(self):
        page = source(url='https://news.example.org/story/1', engine='RSS', thumb='',
                      date='2024-02-31', dateSource='RSS')
        first = encode(picture().crop((140,0,420,200)))
        self.index.add(page, first)
        self.index.add(page, first)
        self.index.add(page, encode(picture(2)))
        self.assertEqual(self.index.stats()['count'], 2)
        item, _ = self.index.find(self.raw, limit=1)[0]
        self.assertEqual(item['previewSHA256'], sha256(first).hexdigest())
        self.assertEqual(item['kind'], 'Публикация')
        self.assertEqual(item['originEngine'], 'RSS')
        self.assertEqual(item['date'], '')
        self.assertEqual(item['dateSource'], '')

    def test_neighbors_under_transforms(self):
        image = picture()
        for i in range(1, 24):
            self.assertTrue(self.index.add(source(i), encode(picture(i))))
        for test in (image.resize((161,115)), ImageOps.mirror(image), image.rotate(90, expand=True),
                     image.crop((140,0,420,200)), ImageOps.grayscale(image)):
            top = self.index.find(encode(test), limit=1)
            self.assertEqual(top[0][0]['url'], source()['url'])
        self.assertEqual(len(self.index.find(self.raw)), 12)
        self.assertEqual(self.index.find(b'bad'), [])
        self.assertEqual(self.index.find(self.raw, 0), [])

    def test_original_digest_breaks_visual_tie_after_reencoding(self):
        original = self.raw
        # Same pixels, different file bytes and two different sources.
        other = original + b'extra'
        self.index.add(source(1), original)
        self.index.add(source(2), other)
        query = encode(picture().resize((210,150)))
        self.assertEqual(self.index.find(query, 1)[0][0]['url'], source(2)['url'])
        digest = sha256(original).hexdigest()
        [(row, _)] = self.index.find(query, 1, original_sha=digest.upper())
        self.assertEqual(row['previewSHA256'], digest)
        self.assertEqual(row['url'], source(1)['url'])
        self.assertEqual(row['status'], 'Без проверки')
        self.assertEqual(self.index.find(original, 1, original_sha='bad')[0][0]['url'], source(1)['url'])

    def test_reject_invalid_input(self):
        for url in ('https://127.0.0.1/', 'https://127.1/', 'https://box.local/',
                    'https://user:pw@example.org/', 'file:///path', 'javascript:alert(1)', None):
            self.assertFalse(self.index.add(source(url=url), self.raw))
        self.assertFalse(self.index.add(source(), b'bad'))
        self.assertFalse(self.index.add(source(previewSHA256='0'*64), self.raw))
        self.assertFalse(self.index.add(source(compared='SHA-1 файла'), self.raw))
        self.assertFalse(self.path.exists())

    def test_evict_least_recently_saved(self):
        with patch.object(li, 'MAX_ITEMS', 2):
            for i in (1, 2, 1, 3):
                self.assertTrue(self.index.add(source(i), self.raw))
        self.assertEqual(self.index.stats()['count'], 2)
        self.assertEqual([r['url'] for r,_ in self.index.find(self.raw)], [source(3)['url'],source(1)['url']])
        with patch.object(li, 'MAX_BYTES', 256*1024):
            for i in range(4, 24):
                self.index.add(source(i), self.raw)
            self.assertLessEqual(self.index.stats()['bytes'], li.MAX_BYTES)
            self.assertLess(self.index.stats()['count'], 20)

    def test_concurrent_adds(self):
        with ThreadPoolExecutor(4) as executor:
            saved = executor.map(lambda i: li.Index(self.path).add(source(i), self.raw), range(10))
            self.assertTrue(all(saved))
        self.assertEqual(self.index.stats()['count'], 10)

    def test_other_sqlite_database_is_not_ours(self):
        self.path.parent.mkdir()
        db = sqlite3.connect(self.path)
        try:
            db.execute('CREATE TABLE elsewhere (id INTEGER)')
        finally:
            db.close()
        previous = self.path.read_bytes()
        with self.assertRaises(ValueError):
            self.index.clear()
        with self.assertRaises(ValueError):
            self.index.add(source(),self.raw)
        self.assertEqual(self.path.read_bytes(), previous)


if __name__ == '__main__':
    unittest.main()
