"""Exercise the actual POST handlers, page parsers and comparison pipeline in memory.

Only the HTTP transport and search results use fixtures. No sockets, API keys, user
settings or photos are needed.
"""
from contextlib import ExitStack
from hashlib import sha256
import io
import json
from types import SimpleNamespace
import unittest
from unittest.mock import patch

from PIL import Image

import photo
import registration
import sled
import sources
from checks import sample


POST = 'https://t.me/s/gallery/37'
EMBED = 'https://t.me/gallery/37?embed=1'
MEDIA = 'https://cdn.example/image.jpg'
ARTICLE = 'https://news.example/item'
COMMONS = 'https://commons.wikimedia.org/wiki/File:Scene.jpg'
REPORT = dict(message='test', link='')


def article(stamp='2021-05-03', image=MEDIA):
    return (f'<meta property="article:published_time" content="{stamp}">'
            f'<meta property="og:image" content="{image}">').encode()


class Investigation(unittest.TestCase):
    def setUp(self):
        stack = ExitStack()
        self.addCleanup(stack.close)
        self.job = job = sled.Job(False)
        job.jpg = photo.jpeg(sample())
        job.ref = photo.fingerprint(sample())
        job.set(busy=False, photo=dict(sha=sha256(job.jpg).hexdigest(), size=[680, 320],
                                      gps=None, meta={'EXIF · DateTimeOriginal':'2020:08:01 10:20:15'}))
        self.web = {
            ARTICLE: article(),
            MEDIA: job.jpg,
            EMBED: b"""
                <div data-post="gallery/36">
                    <time datetime="2001-12-31"></time>
                    <div class="tgme_widget_message_photo_wrap" style="background-image:url('https://cdn.example/other')"></div>
                </div>
                <div data-post="gallery/37">
                    <time datetime="2017-04-09T22:12:11Z"></time>
                    <span class="tgme_widget_message_text">Right post</span>
                    <div class="tgme_widget_message_photo_wrap" style="background-image:url('https://cdn.example/image.jpg')"></div>
                </div>""",
        }
        self.results = {}
        self.commons = []
        stack.enter_context(patch.object(sled, 'current', job))
        stack.enter_context(patch.object(sled, 'last', 0))
        stack.enter_context(patch.object(sled, 'key', return_value=''))
        stack.enter_context(patch.object(sled, 'getpref', return_value=0))
        stack.enter_context(patch('socket.getaddrinfo', side_effect=AssertionError('offline test')))
        self.get = stack.enter_context(patch.object(sources, 'public_get', side_effect=lambda u,*a: self.web[u]))
        stack.enter_context(patch.object(sled, 'commons_search', return_value=(REPORT, self.commons)))
        stack.enter_context(patch.object(sled, 'search', side_effect=lambda engine, image:
                                         (REPORT, list(self.results.get(engine, [])))))

    def post(self, path, text='', *, job_id=None, expected=200):
        handler = object.__new__(sled.Handler)
        handler.server = SimpleNamespace(host='127.0.0.1:6000')
        handler.path = '/' + path
        raw = text.encode()
        handler.headers = {'Host':handler.server.host, 'Origin':'http://' + handler.server.host,
                           'Content-Length':str(len(raw)), 'X-Sled':sled.TOKEN,
                           'X-Job':self.job.data['id'] if job_id is None else job_id}
        handler.rfile = io.BytesIO(raw)
        replies = []
        handler.respond = lambda value, mime=None, code=200: replies.append((code, value))
        handler.do_POST()
        [(code, value)] = replies
        self.assertEqual(code, expected, value)
        return json.loads(value) if isinstance(value, bytes) else value

    def test_manual_post_scope_claim_and_clearing(self):
        self.job.set(ai='Old [1]', model='test')
        self.assertEqual(self.post('claim', '01.01.2019')['verdict'], 'empty')
        self.post('page', POST + '#comments')
        state = self.post('state')['job']
        [page] = state['pages']
        self.assertTrue(page['manual'])
        self.assertEqual(page['url'], POST)
        self.assertEqual(page['description'], 'Right post')
        self.assertEqual(page['status'], 'Идентичный файл')
        self.assertIn(page['previewId'], self.post('views'))
        self.assertFalse(state['ai'] or state['model'] or state['busy'])
        history = state['history']
        self.assertEqual(history['claimed'], '2019-01-01')
        self.assertEqual(history['captured'], '2020-08-01')
        self.assertEqual(history['earlier'], [1])
        self.assertEqual(history['conflicts'], [1])
        self.assertEqual(history['events'][0]['date'], '2017-04-09')
        self.assertEqual(history['events'][0]['evidence'], 'sha256')
        self.post('claim', '2019-02-29', expected=400)
        self.assertEqual(self.post('state')['job']['history'], history)
        self.assertEqual(self.post('claim', '')['verdict'], 'timeline')
        self.assertEqual(self.get.call_count, 2)

    def test_reordered_search_rebuilds_references_and_previews(self):
        self.post('page', POST)
        self.post('claim', '2019')
        news = sources.candidate(ARTICLE, '', 'Яндекс')
        post = sources.candidate(POST, '', 'Яндекс')
        for order, expected_ref in [([news, post], 2), ([post, news], 1), ([news], 2)]:
            self.results['Яндекс'] = order
            self.job.repeat('search')
            state = self.post('state')['job']
            self.assertEqual(len(state['pages']), 2)
            self.assertEqual(state['history']['earlier'], [expected_ref])
            self.assertEqual(state['history']['events'][0]['ref'], expected_ref)
            saved = state['pages'][expected_ref-1]
            self.assertEqual(saved['url'], POST)
            self.assertTrue(saved['manual'])
            self.assertEqual(saved['engine'].count('Вручную'), 1)
            self.assertEqual(set(self.post('views')), {p['previewId'] for p in state['pages']})
            payload = sled.ai_request(state, self.job.jpg)
            citations = json.loads(payload['messages'][1]['content'][0]['text'])['pages']
            target = citations[expected_ref-1]
            self.assertEqual(target['citation'], expected_ref)
            self.assertEqual(target['description'], 'Right post')

    def test_recheck_replaces_previous_preview_and_does_not_duplicate(self):
        self.post('page', ARTICLE)
        old = self.job.data['pages'][0]['previewId']
        self.web[ARTICLE] = article('2014-06-05')
        self.post('page', ARTICLE + '#top')
        [new] = self.job.data['pages']
        self.assertEqual(new['date'], '2014-06-05')
        self.assertNotIn(old, self.post('views'))
        self.assertEqual(list(self.job.pinned), [ARTICLE])
        self.assertEqual(self.post('claim', '2019')['earlier'], [1])

    @unittest.skipUnless(hasattr(registration.cv2, 'SIFT_create'), 'OpenCV SIFT unavailable')
    def test_real_demo_alignment_follows_the_post_when_number_changes(self):
        with Image.open(sled.ROOT/'demo.png') as demo:
            image = demo.convert('RGB')
        self.job.jpg = self.web[MEDIA] = photo.jpeg(image)
        self.job.ref = photo.fingerprint(image)
        self.job.data['photo'].update(sha=sha256(self.job.jpg).hexdigest(), size=image.size)
        self.post('page', POST)
        uid = self.job.data['pages'][0]['previewId']
        output = self.post('align', uid)
        self.assertGreater(output['coverage'], 95)
        self.assertTrue(output['heatmap'].startswith('data:image/jpeg;base64,'))
        self.results['Яндекс'] = [sources.candidate(ARTICLE, '', 'Яндекс')]
        self.job.repeat('search')
        state = self.post('state')['job']
        [news, saved] = state['pages']
        self.assertNotIn('alignment', news)
        self.assertEqual(saved['url'], POST)
        self.assertEqual(saved['alignment'], {k:output[k] for k in ('coverage', 'inliers', 'changed')})
        self.assertEqual(state['history']['conflicts'], [2])
        self.assertNotIn('data:image/', json.dumps(state))

    def test_newly_available_post_is_not_hidden_by_old_failure(self):
        del self.web[ARTICLE]
        self.post('page', ARTICLE)
        self.assertEqual(self.post('claim', '2022')['verdict'], 'empty')
        self.web[ARTICLE] = article()
        self.results['Яндекс'] = [sources.candidate(ARTICLE, '', 'Яндекс')]
        self.job.repeat('search')
        [row] = self.job.data['pages']
        self.assertTrue(row['manual'])
        self.assertEqual(self.job.chronology()['earlier'], [1])
        self.assertIn(row['previewId'], self.job.views)

    def test_repeat_does_not_restore_outdated_picture(self):
        self.post('page', ARTICLE)
        self.web[MEDIA] = photo.jpeg(Image.new('RGB', (100, 100), 'red'))
        self.results['Яндекс'] = [sources.candidate(ARTICLE, '', 'Яндекс')]
        self.job.repeat('search')
        [row] = self.job.data['pages']
        self.assertTrue(row['manual'])
        self.assertTrue(row['status'].startswith('Сходство не подтверждено'))
        self.assertFalse(self.job.chronology()['events'])

    def test_manual_link_cannot_downgrade_commons_hash(self):
        hit = sources.candidate(COMMONS, '', 'Wikimedia Commons')
        hit.update(compared='SHA-1 файла', status='Совпадает SHA-1', date='2012-11-16',
                   dateSource='загрузка на Commons')
        self.commons.append(hit)
        self.job.repeat('search')
        self.post('page', COMMONS)
        for _ in range(2):
            [row] = self.job.data['pages']
            self.assertTrue(row['manual'])
            self.assertEqual(row['date'], '2012-11-16')
            self.assertEqual(self.job.chronology()['events'][0]['evidence'], 'sha1')
            self.job.repeat('search')

    def test_search_thumbnail_does_not_authenticate_missing_post(self):
        self.web[EMBED] = b'<div data-post="gallery/36"><time datetime="2001-12-31"></time></div>'
        self.results['Яндекс'] = [sources.candidate(POST, '', 'Яндекс', MEDIA)]
        self.job.repeat('search')
        result = self.post('claim', '2020')
        self.assertEqual(result['verdict'], 'empty')
        self.assertEqual(result['thumbnails'], [1])
        self.post('page', POST)
        self.assertEqual(self.post('state')['job']['history']['events'], [])

    def test_stale_busy_invalid_and_limit_checks(self):
        for operation, value in [('page', POST), ('claim', '2000'), ('align', 'id')]:
            self.post(operation, value, job_id='old-id', expected=400)
        self.job.set(busy=True)
        self.post('page', POST, expected=400)
        self.job.set(busy=False)
        self.post('page', 'file:///local', expected=400)
        self.assertFalse(self.job.data['busy'])
        self.get.assert_not_called()
        self.assertFalse(self.job.claimed)
        for i in range(12):
            self.post('page', f'https://example.org/{i}')
        self.post('page', ARTICLE, expected=400)
        self.post('page', 'https://example.org/0#again')
        self.assertFalse(self.job.data['busy'])
        self.assertEqual(len(self.job.data['pages']), 12)


if __name__ == '__main__':
    unittest.main()
