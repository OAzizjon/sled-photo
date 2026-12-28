"""End to end with real comparison, index & HTML-free network fixtures."""
from pathlib import Path
from unittest import TestCase
from unittest.mock import patch
from tempfile import TemporaryDirectory
from PIL import Image
import hashlib
import json
import sled
import sources
from checks import sample
import discovery


class Direct(TestCase):
    def setUp(self):
        folder=TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.db=Path(folder.name)/'library.sqlite3'
        self.raw=sled.jpeg(sample())
        self.other=sled.jpeg(Image.new('RGB',(500,320),'blue'))
        self.feed='https://example.org/news.xml'
        self.media='https://cdn.example.org/photo.jpg'
        self.page='https://example.org/posts/35'
        self.job=self.newjob()
        for name in ['socket.getaddrinfo','sled.search','sled.summarize','sled.commons_search']:
            guard=patch(name,side_effect=AssertionError(name))
            mock=guard.start()
            self.addCleanup(guard.stop)
            self.addCleanup(mock.assert_not_called)

    def newjob(self):
        job=sled.Job(False)
        job.jpg=self.raw
        job.ref=sled.__dict__['analyze'](self.raw,'file.jpg')[2]
        job.set(busy=False,photo={'sha':hashlib.sha256(self.raw).hexdigest(),'meta':{}},ocr='secret-text')
        return job

    def record(self,media,url=None):
        return dict(sources.candidate(url or self.page,'Пост','RSS',media),date='2021-02-05',dateSource='RSS')

    def scan(self,rows,save=False):
        blobs={self.media:self.raw,self.media+'2':self.other}
        with patch.object(discovery.channels,'collect',return_value=rows) as fetch, \
                patch.object(discovery,'public_get',side_effect=lambda url,*args,**opts:blobs[url]):
            discovery.run(self.job,{'mode':'feeds','feeds':[self.feed],'save':save},self.db)
            self.assertEqual(fetch.call_args.args[0],self.feed)

    def test_direct_positive_and_control(self):
        self.scan([self.record(self.media+'2',self.page+'x'),self.record(self.media)])
        rows=self.job.data['pages']
        self.assertEqual(rows[0]['status'],'Идентичный файл')
        self.assertEqual(rows[0]['url'],self.page)
        self.assertEqual(self.job.chronology()['events'][0]['date'],'2021-02-05')
        self.assertEqual(len(self.job.chronology()['events']),1)
        self.assertFalse(self.db.exists())
        self.assertFalse(self.job.data['online'])
        self.assertNotIn('data:image/',json.dumps(self.job.data))
        self.assertNotIn(self.media,json.dumps(self.job.data))

    def test_cross_site_feed_never_dates_a_linked_page(self):
        self.feed='https://feed.example.org/news.xml'
        self.scan([self.record(self.media)],True)
        row=self.job.data['pages'][0]
        self.assertEqual(row['status'],'Идентичный файл')
        self.assertEqual(row['date'],'')
        self.assertTrue(row['pageStatus'])
        self.assertFalse(self.job.chronology()['events'])
        cached=self.newjob()
        discovery.run(cached,{'mode':'local'},self.db)
        self.assertFalse(cached.chronology()['events'])

    def test_opt_in_and_offline_retrieval(self):
        self.scan([self.record(self.media)],True)
        job=self.newjob()
        with patch.object(discovery,'public_get',side_effect=AssertionError('offline')) as get:
            discovery.run(job,{'mode':'local'},self.db)
            get.assert_not_called()
        self.assertEqual(job.data['pages'][0]['status'],'Идентичный файл')
        self.assertTrue(job.data['pages'][0]['localIndex'])
        self.assertEqual(job.chronology()['events'][0]['date'],'2021-02-05')
        self.assertTrue(job.views)

    def test_album_second_photo_and_duplicate_url(self):
        self.scan([self.record(self.media+'2'),self.record(self.media),self.record(self.media)])
        self.scan([self.record(self.media+'2'),self.record(self.media)])
        self.assertEqual(len(self.job.data['pages']),1)
        self.assertEqual(self.job.data['pages'][0]['status'],'Идентичный файл')
        self.assertEqual(len(self.job.views),1)

    def test_options_are_explicit(self):
        for opts in ({'mode':'text','query':'','providers':['flickr']},{'mode':'feeds','feeds':[]},
                     {'mode':'text','query':'flowers','providers':['unknown']},{'mode':'local','save':True},
                     {'mode':'feeds','feeds':[self.feed],'save':'yes'}):
            with self.assertRaises(ValueError):discovery.run(self.job,opts,self.db)
