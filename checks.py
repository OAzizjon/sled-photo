"""Offline regression checks. No user photos, registry writes, or API calls."""
import io, json, base64, hashlib, html, unittest
from unittest.mock import patch
from PIL import Image, ImageDraw,ImageOps,PngImagePlugin
import photo, sled, sources, install


def sample():
    im = Image.new('RGB',(680,320),'#e7ddd7')
    pen = ImageDraw.Draw(im)
    pen.ellipse((30,10,330,310),fill='navy')
    pen.polygon([(250,300),(550,40),(660,250)],fill='red')
    pen.text((360,30),'PHOTO 2026',font_size=40,fill='black')
    return im


def camera():
    meta = Image.Exif()
    meta[271]='Testing'
    meta[272]='Model 26'
    meta[34853]={1:'N',2:(41,30,0),3:'W',4:(69,15,0)}
    meta[305]='Test Software'
    meta[315]='Private hidden author'
    out=io.BytesIO()
    sample().save(out,format='JPEG',exif=meta)
    return out.getvalue()


class Checks(unittest.TestCase):
    def setUp(self):
        service=patch.object(sled,'commons_search',return_value=({'message':'Тест','link':''},[]))
        service.start()
        self.addCleanup(service.stop)

    def test_post_binding(self):
        row=sources.candidate('https://t.me/s/channel/123','example','browser')
        page='<div data-post="channel/122"><time datetime="2024-01-12"></time></div><div data-post="channel/123"><time datetime="2025-04-01"></time></div>'
        sources.parse_page(row,page)
        self.assertEqual(row['date'],'2025-04-01')
        row=sources.candidate('https://example.org/news','test','browser')
        sources.parse_page(row,'<meta property="article:published_time" content="2000-30-71">')
        self.assertFalse(row['date'])

    def test_manual_search(self):
        job=sled.Job(False)
        with patch.object(sled,'ocr',return_value='ok'),patch.object(sled,'search',return_value=({'message':'ok','link':''},[])),patch.object(sled,'summarize') as ai:
            job.start(camera(),'x.jpg')
            job.repeat('search')
            self.assertFalse(job.data['error'])
            self.assertEqual(job.data['stage'],'Поиск завершён')
            ai.assert_not_called()

    def test_geometric_copies(self):
        img=sample()
        ref=photo.fingerprint(img)
        for v in (img.transpose(Image.Transpose.ROTATE_90),ImageOps.grayscale(img).convert('RGB')):
            self.assertTrue(photo.compare(ref,photo.jpeg(v),'').startswith('Похожая'))

    def test_menu_plan(self):
        from pathlib import Path
        with patch.object(install,'register') as add, patch.object(install,'remove') as delete, \
             patch.object(Path,'mkdir'), patch.object(Path,'write_text'), patch.object(Path,'write_bytes'), \
             patch.object(Image.Image,'save'), patch.object(install.ctypes.windll.shell32,'SHChangeNotify'):
            install.setup()
            install.setup(True)
        mapping = {call.args[0]:call.args[1] for call in add.call_args_list}
        jpg = r'Software\Classes\SystemFileAssociations\.jpg\shell\SledPhoto'
        self.assertEqual(mapping[jpg][''],'Отследить фото')
        self.assertIn('"%1"',mapping[jpg+r'\command'][''])
        self.assertEqual(set(mapping)|{r'Software\SledPhoto'},{call.args[0] for call in delete.call_args_list})

    def test_local_server(self):
        import requests,threading
        server=sled.ThreadingHTTPServer(('127.0.0.1',0),sled.Handler)
        server.host='127.0.0.1:'+str(server.server_port)
        thread=threading.Thread(target=server.serve_forever,daemon=True)
        thread.start()
        base='http://'+server.host
        try:
            with requests.Session() as client,patch.object(sled,'key',return_value=''),patch.object(sled,'getpref',return_value=0):
                client.trust_env=False
                self.assertEqual(client.get(base).status_code,200)
                self.assertEqual(client.post(base+'/state').status_code,403)
                client.headers.update({'X-Sled':sled.TOKEN})
                self.assertEqual(client.post(base+'/state',headers={'Origin':'https://example.org'}).status_code,403)
                self.assertFalse(client.post(base+'/state').json()['online'])
                self.assertEqual(client.get(base+'/sled.py').status_code,404)
        finally:
            server.shutdown()
            server.server_close()

    def test_gps(self):
        raw=camera()
        p,j,ref=photo.analyze(raw,'file')
        self.assertEqual(p['gps'],[41.5,-69.25])
        self.assertEqual(p['meta']['EXIF · Model'],'Model 26')
        self.assertNotIn(b'Private hidden author',j)
        self.assertFalse(Image.open(io.BytesIO(j)).getexif())
        self.assertEqual(p['sha'],hashlib.sha256(raw).hexdigest())
        self.assertEqual(photo.compare(ref,raw,p['sha']),'Идентичный файл')
        self.assertIn('Похожая',photo.compare(ref,j,p['sha']))
        mirror=photo.jpeg(ImageOps.mirror(sample()))
        self.assertIn('отражение',photo.compare(ref,mirror,p['sha']))
        self.assertIn('не подтверждено',photo.compare(ref,photo.jpeg(Image.new('RGB',(80,30))),p['sha']))

    def test_png(self):
        buf=io.BytesIO()
        meta=PngImagePlugin.PngInfo()
        meta.add_text('Camera','снимок')
        meta.add_itxt('XML:com.adobe.xmp','<meta><date>2003</date></meta>')
        sample().save(buf,format='PNG',pnginfo=meta)
        p,j,_=photo.analyze(buf.getvalue(),'кадр.png')
        self.assertIn('2003',p['meta'].values())
        self.assertFalse(p['notes'])
        self.assertIsNone(p['gps'])
        self.assertNotIn(b'2003',j)

    def test_formats(self):
        for fmt in ['WEBP','TIFF','BMP','AVIF','GIF']:
            buf=io.BytesIO()
            sample().save(buf,format=fmt)
            self.assertEqual(photo.analyze(buf.getvalue(),'test')[0]['fmt'],fmt)

    def test_sources(self):
        state={'initialState':{'cbirSites':{'sites':[{'url':'https://t.me/example/42','title':'Public','thumb':{'url':'//example.org/p'}}]}}}
        y=sources.parse_results('Яндекс','<div data-state="'+html.escape(json.dumps(state))+'"></div>')
        self.assertEqual(y[0]['thumb'],'https://example.org/p')
        g=sources.parse_results('Google Lens','<a href="https://vk.com/photo-123_4" class="LBcIee"><div class="Yt787">Кадр</div></a>')
        self.assertEqual(g[0]['title'],'Кадр')
        sources.parse_page(g[0],'<meta property="article:published_time" content="2014-02-10">')
        self.assertEqual(g[0]['kind'],'Публикация')
        self.assertEqual(g[0]['date'],'2014-02-10')
        image=sources.parse_page(y[0],'<time datetime="2024-05-09T22:00"></time><span class="tgme_widget_message_text">Test</span><a class="tgme_widget_message_photo_wrap" style="background-image:url(https://example.org/img)"></a>')
        self.assertEqual(image,'https://example.org/img')
        self.assertEqual(y[0]['date'],'2024-05-09')
        for site,url in [('X','x.com/a/status/1685555555555555555'),('Reddit','reddit.com/r/b/comments/123/'),('Instagram','www.instagram.com/p/post/'),('TikTok','www.tiktok.com/@a/video/123')]:
            x=sources.candidate('https://'+url,'','test')
            sources.parse_page(x,'<shreddit-post post-title="Example" created-timestamp="2023-05-01"></shreddit-post>')
            self.assertEqual(x['platform'],site)
            self.assertEqual(x['kind'],'Публикация')
            if site in ('Reddit','X'):
                self.assertTrue(x['date'])

    def test_urls(self):
        for u in ('javascript:abc','file:///windows','http://site.com','https://u:p@site.com','https://test.com:3000/'):
            self.assertFalse(sources.valid(u))
        with self.assertRaises(ValueError):
            sources.public_get('https://127.0.0.1')
        with self.assertRaises(ValueError):
            sources.public_get('https://192.168.1.1')

    def test_private(self):
        job=sled.Job(False)
        with patch.object(sled,'search',side_effect=AssertionError()),patch.object(sled,'ocr',return_value='demo'):
            job.start(camera(),'file')
        self.assertFalse(job.data['busy'])
        self.assertFalse(job.data['error'])
        self.assertEqual(job.data['pages'],[])
        payload=sled.ai_request(job.data,job.jpg)
        self.assertEqual(payload['model'],'openrouter/free')
        for field in ['Private hidden author','69.25','41.5','GPSLatitude']:
            self.assertNotIn(field,json.dumps(payload))

    def test_pipeline(self):
        row=sources.candidate('https://example.com/post','Example','test')
        job=sled.Job(True)
        with patch.object(sled,'search',return_value=({'message':'Example','link':''},[row])), \
             patch.object(sources,'public_get',side_effect=[b'<meta property="og:image" content="https://example.com/photo">',camera()]), \
             patch.object(sled,'ocr',return_value='OCR'),patch.object(sled,'getpref',return_value=1),patch.object(sled,'key',return_value='test'), \
             patch('requests.Session.post') as api:
            api.return_value.status_code=200
            api.return_value.json.return_value={'model':'test','choices':[{'message':{'content':'example'}}]}
            job.start(camera(),'photo')
        self.assertEqual(len(job.data['pages']),1)
        self.assertEqual(job.data['pages'][0]['status'],'Идентичный файл')
        self.assertTrue(job.views[job.data['pages'][0]['previewId']].startswith('data:image/jpeg;'))
        self.assertNotIn('base64',json.dumps(job.data))
        self.assertEqual(job.data['ai'],'example')
        self.assertEqual(job.data['ocr'],'OCR')

    def test_extension_id(self):
        manifest=json.loads((photo.ROOT/'manifest.json').read_text('utf8'))
        digest=hashlib.sha256(base64.b64decode(manifest['key'])).hexdigest()[:32]
        self.assertEqual(''.join(chr(int(c,16)+97) for c in digest),install.EXT)

    def test_bad_input(self):
        job=sled.Job(False)
        job.start(b'invalid','bad')
        self.assertTrue(job.data['error'])


if __name__=='__main__':
    unittest.main(verbosity=2)
