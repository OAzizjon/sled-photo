"""Offline regression checks for user-facing actions and AI evidence."""
import unittest
from unittest.mock import patch
import json
import sled
from checks import camera

class Flow(unittest.TestCase):
    def test_browser_origin_is_preserved(self):
        url='https://www.youtube.com/watch?v=abcdefghijk'
        job=sled.Job(False)
        with patch.object(sled,'ocr',return_value=''), patch.object(job,'online') as web:
            job.start(camera(),'test.jpg',url)
            web.assert_not_called()
            job.repeat('search')
            web.assert_called_once_with(url)

    def test_evidence(self):
        row=sled.candidate('https://t.me/channel/7','post','Яндекс')
        row.update(pageStatus='Страница недоступна',compared='Миниатюра поиска',dateSource='данные страницы')
        payload=sled.ai_request(dict(photo=dict(meta={},size=[10,10],gps=None),pages=[row],ocr=''),b'data')
        page=json.loads(payload['messages'][1]['content'][0]['text'])['pages'][0]
        for k in ('pageStatus','compared','dateSource'):
            self.assertEqual(page[k],row[k])

    def test_local_shortcut(self):
        with patch.object(sled,'local_window',False),patch('sys.argv',['Start.pyw','--local',str(sled.ROOT/'demo.png')]),patch.object(sled,'begin') as start,patch.object(sled,'serve'):
            sled.main()
            self.assertIs(start.call_args.kwargs['online'],False)

    def test_duplicate_page_retains_hash_and_date(self):
        url='https://commons.wikimedia.org/wiki/File:Example.jpg'
        row=sled.candidate(url,'Example.jpg','Wikimedia Commons')
        row.update(date='2024-02-14',compared='SHA-1 файла',status='Совпадает SHA-1')
        other=sled.candidate(url,'search','Яндекс','https://example.org/thumb')
        report={'message':'ok','link':''}
        job=sled.Job(False)
        with patch.object(sled,'search',return_value=(report,[other])),patch.object(sled,'commons_search',return_value=(report,[row])),patch.object(sled,'ocr',return_value=''),patch('sources.public_get',side_effect=ValueError()):
            job.start(camera(),'file',url)
            job.repeat('search')
        self.assertEqual(len(job.data['pages']),1)
        match=job.data['pages'][0]
        self.assertEqual(match['date'],'2024-02-14')
        self.assertEqual(match['compared'],'SHA-1 файла')
        self.assertEqual(match['engine'],'Браузер + Wikimedia Commons + Яндекс')

    def test_full_camera_copy(self):
        import io,photo
        from checks import sample
        base=sample()
        buf=io.BytesIO()
        base.resize((6800,3200)).save(buf,format='JPEG')
        ref=photo.fingerprint(base)
        self.assertIn('Похожая',photo.compare(ref,buf.getvalue(),'',max_pixels=60_000_000))
        self.assertIn('большое',photo.compare(ref,buf.getvalue(),''))
