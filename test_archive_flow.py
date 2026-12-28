"""Offline cross-module tests. No real accounts, windows or network."""
from io import BytesIO
import base64
from hashlib import sha256
import json
import re
from types import SimpleNamespace
from unittest import TestCase
from unittest.mock import patch
from zipfile import ZipFile, ZIP_DEFLATED
import sled
from checks import sample


class ArchiveFlow(TestCase):
    def setUp(self):
        self.job=job=sled.Job(False)
        job.jpg=sled.jpeg(sample())
        job.set(busy=False,photo=dict(name='private-name.jpg',gps=[42,43],sha=sha256(job.jpg).hexdigest(),
            size=[500,320],meta={'GPS':'private-gps'},fmt='JPEG',bytes=500),ocr='secret-ocr',ai='secret-ai',
            engines={'demo':{'link':'https://example.org/secret-session','message':'ok'}})
        job.views['aa']='data:image/jpeg;base64,'+base64.b64encode(job.jpg).decode()
        job.set(pages=[dict(url='https://example.org/post',title='<script>alert(1)</script>',domain='example.org',
            date='2015-06-01',compared='Превью страницы',status='Похожая копия',previewId='aa')])
        job.claimed='2018'
        self.disallow=patch('socket.getaddrinfo',side_effect=AssertionError('unexpected network'))
        self.disallow.start()
        self.addCleanup(self.disallow.stop)

    def post(self,action,data,code=200,stale=False):
        h=object.__new__(sled.Handler)
        h.server=SimpleNamespace(host='127.0.0.1:8765')
        h.path='/'+action
        body=data if isinstance(data,bytes) else json.dumps(data).encode()
        h.headers={'Host':h.server.host,'Content-Length':str(len(body)),'X-Sled':sled.TOKEN,
                   'X-Job':'stale' if stale else self.job.data['id']}
        h.rfile=BytesIO(body)
        replies=[]
        h.respond=lambda value,mime=None,code=200:replies.append((value,code))
        with patch.object(sled,'current',self.job):
            h.do_POST()
        self.assertEqual(len(replies),1)
        result,status=replies[0]
        self.assertEqual(status,code,str(result)[:120])
        return result

    def test_default_privacy_and_verification(self):
        raw=self.post('dossier',{'note':'<b>Заметка</b>'})
        with ZipFile(BytesIO(raw)) as z:
            text=z.read('index.html').decode()
            report=z.read('report.json').decode()
            self.assertIn('&lt;b&gt;Заметка&lt;/b&gt;',text)
            self.assertNotIn('<script',text)
            self.assertFalse(re.search('<img[^>]+src="https?:',text))
            self.assertTrue(any(x.startswith('images/') for x in z.namelist()))
            for path in re.findall('src="(images/[^"]+)"',text):
                self.assertIn(path,z.namelist())
            for private in ('secret-ai','secret-ocr','private-gps','private-name','secret-session',sled.TOKEN):
                self.assertNotIn(private,text+report)
            self.assertEqual(json.loads(report)['history']['earlier'],[1])
            changed=BytesIO()
            with ZipFile(changed,'w',compression=ZIP_DEFLATED) as other:
                for path in z.namelist():
                    other.writestr(path,z.read(path)+(b' ' if path=='index.html' else b''))
        self.assertTrue(self.post('verify-archive',raw)['valid'])
        self.assertFalse(self.post('verify-archive',changed.getvalue())['valid'])
        self.assertFalse(self.post('verify-archive',b'not a zip')['valid'])

    def test_guard_and_opt_in(self):
        self.post('dossier',{},400,True)
        self.post('dossier',{'full':'yes'},400)
        self.post('dossier',{'note':'a'*4001},400)
        raw=self.post('dossier',{'full':True})
        with ZipFile(BytesIO(raw)) as z:
            self.assertIn('private-gps',z.read('report.json').decode())
            self.assertNotIn('secret-session',z.read('report.json').decode())
        self.job.set(busy=True)
        self.post('dossier',{},400)

    def test_interactive_maps_have_only_local_images(self):
        self.job.maps['aa']=(self.job.views['aa'],self.job.views['aa'])
        raw=self.post('dossier',{})
        with ZipFile(BytesIO(raw)) as z:
            text=z.read('index.html').decode()
            self.assertEqual(text.count('type="radio"'),4)
            self.assertNotIn('<script',text)
            self.assertEqual(set(re.findall('src="([^"]+)"',text)),{
                'images/original.jpg','images/post-01.jpg','images/post-01-map.jpg','images/post-01-aligned.jpg'})
            self.assertTrue(set(re.findall('src="([^"]+)"',text)) <= set(z.namelist()))
            self.assertEqual(re.findall('<label for="([^"]+)"',text),re.findall('<input type="radio" id="([^"]+)"',text))
