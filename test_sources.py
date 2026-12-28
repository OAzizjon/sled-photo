"""Offline regression tests for reverse search and public post parsing."""
import html
import json
import unittest
from unittest.mock import patch

from requests import Response
import sources


def response(url,body='',redirect=''):
    r = Response()
    r.status_code = 303 if redirect else 200
    r.url = url
    r._content = body.encode()
    if redirect:
        r.headers['Location'] = redirect
    return r


class SearchTests(unittest.TestCase):
    @patch('requests.Session.request')
    def test_lens_js_preserves_result_link(self,request):
        upload = sources.ENGINES['Google Lens'][0]
        url = 'https://www.google.com/search?vsrid=example&udm=26'
        request.side_effect = [response(upload,redirect=url),
                               response(url,'<a href="/httpservice/retry/enablejs?sei=example">js</a>')]
        report,rows = sources.search('Google Lens',b'jpeg')
        self.assertEqual([],rows)
        self.assertIn('JavaScript',report['message'])
        self.assertEqual(url,report['link'])
        self.assertIsNone(request.call_args.kwargs['files'])

    @patch('requests.Session.request')
    def test_lens_exact_and_deferred_images(self,request):
        request.side_effect = [
            response('https://www.google.com/search','''
                <a href="/search?udm=48&amp;vsrid=example">Exact</a>
                <div class="vEWxFf"><div class="q07dbf"><img id="dimg_2"></div>
                    <a class="LBcIee" href="https://example.com/visual">Second</a></div>
                <script>google.ldi={"dimg_2":"https://example.com/image"}</script>'''),
            response('https://www.google.com/search',r'''
                <div class="YxbOwd"><a class="ngTNl" href="https://example.com/exact"></a>
                    <div class="ZhosBf">First</div><div class="zVq10e"><img data-iid="imageid"></div></div>
                <script>var ii=['imageid'];var s='data:image/jpeg;base64,ZA\x3d\x3d';_setImagesSrc(ii,s);</script>''')]
        _,rows = sources.search('Google Lens',b'jpeg')
        self.assertEqual(['First','Second'],[row['title'] for row in rows])
        self.assertEqual(['data:image/jpeg;base64,ZA==','https://example.com/image'],[row['thumb'] for row in rows])
        self.assertEqual('Без проверки',rows[0]['status'])
        self.assertFalse(request.call_args.kwargs['allow_redirects'])

    @patch('requests.Session.request')
    def test_yandex_bad_row_and_duplicates(self,request):
        state = {'initialState':{'cbirSites':{'sites':[
            None,{'url':'https://example.com/post','thumb':'//example.com/a'},
            {'url':'https://example.com/post#text'},{'url':'javascript:alert(1)'}]}}}
        request.return_value = response('https://yandex.com/images/search',
            '<div data-state="'+html.escape(json.dumps(state))+'"></div>')
        _,rows = sources.search('Яндекс',b'jpeg')
        self.assertEqual(1,len(rows))
        self.assertEqual('https://example.com/a',rows[0]['thumb'])
        self.assertEqual('1',request.call_args.kwargs['data']['prg'])

    @patch('requests.Session.request')
    def test_yandex_captcha(self,request):
        request.return_value = response('https://yandex.com/images/search','<form id="captcha-form"></form>')
        report,rows = sources.search('Яндекс',b'jpeg')
        self.assertEqual([],rows)
        self.assertIn('проверка',report['message'])

    @patch('requests.Session.request')
    def test_redirect_not_followed_outside_engine(self,request):
        request.return_value = response('https://lens.google.com',redirect='https://yandex.com/other')
        report,rows = sources.search('Google Lens',b'jpeg')
        self.assertFalse(report['link'])
        self.assertEqual([],rows)
        request.assert_called_once()

    @patch('requests.Session.get')
    def test_commons_digest_only(self,get):
        sha1 = 'a1'*20
        url = 'https://commons.wikimedia.org/wiki/File:Sample.jpg'
        item = dict(sha1=sha1,title='File:Sample.jpg',descriptionurl=url,timestamp='2017-06-03T22:12:34Z')
        get.return_value = response('https://commons.wikimedia.org/w/api.php',json.dumps({
            'query':{'allimages':[dict(item,sha1='0'*40),dict(item,descriptionurl='https://example.org/wiki/File:Other'),item,item]}}))
        report,rows = sources.commons_search(sha1.upper())
        self.assertEqual(url,report['link'])
        self.assertEqual(1,len(rows))
        self.assertEqual('2017-06-03',rows[0]['date'])
        self.assertEqual('Совпадает SHA-1',rows[0]['status'])
        self.assertEqual(sha1,get.call_args.kwargs['params']['aisha1'])
        self.assertFalse(get.call_args.kwargs['allow_redirects'])
        self.assertNotIn('files',get.call_args.kwargs)
        with patch.object(sources,'public_get') as download:
            result = sources.enrich(rows[0],None,'')
            download.assert_not_called()
        self.assertEqual('Совпадает SHA-1',result['status'])

    @patch('requests.Session.get')
    def test_commons_errors_not_empty_result(self,get):
        sources.commons_search('oops')
        get.assert_not_called()
        for content in ['<html>', '{"error":{}}', '{"query":{"allimages":[{"sha1":"different"}]}}']:
            get.return_value = response('https://commons.wikimedia.org/w/api.php',content)
            self.assertIn('Не удалось',sources.commons_search('a'*40)[0]['message'])
        get.return_value = response('https://commons.wikimedia.org/w/api.php','{"query":{"allimages":[]}}')
        self.assertIn('· 0',sources.commons_search('a'*40)[0]['message'])


class SocialTests(unittest.TestCase):
    unrelated = '''
        <meta property="article:published_time" content="2018-06-01">
        <meta property="og:image" content="https://wrong.example/other.jpg">
        <meta property="og:description" content="Чужое описание">
        <script type="application/ld+json">{"datePublished":"2019-01-02"}</script>'''

    def test_missing_post_never_inherits_feed_metadata(self):
        cases = [
            ('vk.com/wall-3_5','<div id="post-3_4"></div>'),
            ('vk.ru/group?w=wall-3_5','<div data-post-id="-3_4"></div>'),
            ('vk.com/wall-3_5','<div id="post-3_50"></div>'),
            ('t.me/s/group/5','<div data-post="group/4"></div>'),
            ('reddit.com/comments/c5','<shreddit-post permalink="/r/name/comments/c4/old/"></shreddit-post>'),
            ('youtube.com/watch?v=target','<link rel="canonical" href="/watch?v=other">'),
            ('instagram.com/p/target','<script type="application/ld+json">{"url":"/p/other/","headline":"other"}</script>'),
        ]
        for path,body in cases:
            with self.subTest(path=path):
                row = sources.candidate('https://'+path,'Поиск','test')
                self.assertEqual('',sources.parse_page(row,self.unrelated+body))
                self.assertEqual('Указанный пост не найден',row['pageStatus'])
                self.assertEqual('Без проверки',row['status'])
                self.assertEqual('Поиск',row['title'])
                self.assertFalse(row['date'] or row['description'])

    def test_matching_post_does_not_inherit_missing_fields(self):
        cases = [
            ('vk.com/wall-3_5','<div id="post-3_5"><div id="post-3_4"><span class="rel_date" time="1609459200"></span></div></div>'),
            ('t.me/s/group/5','<div data-post="group/5"></div>'),
            ('reddit.com/comments/c5','<shreddit-post id="t3_c5"></shreddit-post>'),
        ]
        for path,body in cases:
            with self.subTest(path=path):
                row = sources.candidate('https://'+path,'Поиск','test')
                self.assertEqual('',sources.parse_page(row,self.unrelated+body))
                self.assertEqual('',row['pageStatus'])
                self.assertFalse(row['date'] or row['description'])

    def test_thumbnail_match_preserves_page_warning(self):
        for path,body in [('vk.com/wall-3_5','<div id="post-3_4"></div>'),
                          ('t.me/group/5','<div data-post="group/4"></div>'),
                          ('reddit.com/comments/c5','<shreddit-post id="t3_c4"></shreddit-post>'),
                          ('example.org/article',ValueError())]:
            with self.subTest(path=path):
                source = sources.candidate('https://'+path,'Поиск','test','https://thumb.example/image')
                with patch.object(sources,'public_get',side_effect=[body,b'preview']) as get, \
                        patch.object(sources,'compare',return_value='Похожая копия'):
                    row = sources.enrich(source,None,'')
                get.assert_called_with('https://thumb.example/image',5_000_000)
                self.assertEqual('Похожая копия',row['status'])
                self.assertEqual('Миниатюра поиска',row['compared'])
                self.assertEqual('Страница недоступна' if isinstance(body,Exception) else 'Указанный пост не найден',row['pageStatus'])
                self.assertFalse(row['date'])

    def test_capture_tracks_last_successful_comparison(self):
        source = sources.candidate('https://example.org/post','','test','https://thumb.example/img')
        page = b'<meta property="og:image" content="https://example.org/photo">'
        for verdict,expected in [('Похожая копия',[b'page']),('Сходство не подтверждено',[b'page',b'thumb'])]:
            captured = []
            with patch.object(sources,'public_get',side_effect=[page,b'page',b'thumb']), \
                    patch.object(sources,'compare',side_effect=[verdict,'Похожая копия']):
                row = sources.enrich(source,None,'',capture=captured.append)
            self.assertEqual(expected,captured)
            self.assertEqual('Похожая копия',row['status'])
            self.assertEqual('Превью страницы' if len(captured)==1 else 'Миниатюра поиска',row['compared'])

    def test_multiple_reddit_posts(self):
        row = sources.candidate('https://reddit.com/r/a/comments/xyz/title/','','test')
        form = '<shreddit-post id="t3_{}" post-title="{}" created-timestamp="{}"></shreddit-post>'
        other = form.format('abc','Wrong','2018-01-01')
        sources.parse_page(row,other + form.format('xyz','Correct','2024-03-01'))
        self.assertEqual('Correct',row['title'])
        self.assertEqual('2024-03-01',row['date'])
        missing = sources.candidate('https://reddit.com/comments/xyz/','','test')
        self.assertFalse(sources.parse_page(missing,other))
        self.assertFalse(missing['date'])

    def test_vk_binding(self):
        row = sources.candidate('https://vk.ru/channel?w=wall-150_3','','test')
        sources.parse_page(row,'''
            <link rel="canonical" href="/channel">
            <div id="post-150_2"><span class="wall_post_text">Other</span></div>
            <div id="post-150_3"><span class="wall_post_text">Текст</span><span class="rel_date" time="1609459200"></span></div>''')
        self.assertEqual('Текст',row['description'])
        self.assertEqual('2021-01-01',row['date'])

    def test_vk_overlay_does_not_inherit_group_metadata(self):
        for query in ('w=wall-3_5','z=photo-1_2','z=photo-1_2%2Falbum-1_3'):
            for identification in ('<link rel="canonical" href="/group">',
                                   '<meta property="og:url" content="https://vk.ru/group">',
                                   '<link rel="canonical" href="">',''):
                with self.subTest(query=query,identification=identification):
                    row = sources.candidate('https://vk.com/group?'+query,'Поиск','test')
                    self.assertFalse(sources.parse_page(row,identification+self.unrelated))
                    self.assertEqual('Не удалось выделить пост',row['pageStatus'])
                    self.assertFalse(row['date'] or row.get('dateSource') or row['description'])
                    self.assertEqual('Поиск',row['title'])

    def test_vk_overlay_accepts_confirmed_publication(self):
        for query,tag in [('w=wall-3_5','<link rel="canonical" href="/wall-3_5">'),
                          ('z=photo-1_2','<meta property="og:url" content="https://vk.ru/photo-1_2">')]:
            row = sources.candidate('https://vk.com/group?'+query,'','test')
            preview = sources.parse_page(row,tag+'''
                <meta property="article:published_time" content="2021-06-20">
                <meta property="og:image" content="https://example.org/post.jpg">''')
            self.assertEqual('https://example.org/post.jpg',preview)
            self.assertEqual('2021-06-20',row['date'])
            self.assertEqual('',row['pageStatus'])

    def test_vk_overlay_scopes_linked_structured_data(self):
        row = sources.candidate('https://vk.com/group?z=photo-1_2','Поиск','test')
        preview = sources.parse_page(row,self.unrelated+'''
            <link rel="canonical" href="/group">
            <script type="application/ld+json">
            {"url":"/photo-1_2","datePublished":"2024-09-06","image":"https://example.org/photo.jpg"}
            </script>''')
        self.assertEqual('https://example.org/photo.jpg',preview)
        self.assertEqual('2024-09-06',row['date'])
        self.assertFalse(row['description'] or row['pageStatus'])

    def test_dates(self):
        row = sources.candidate('https://x.com/i/web/status/1685555555555555555','','test')
        sources.parse_page(row,'<meta property="article:published_time" content="2024-02-30">')
        self.assertEqual('из ID поста X',row['dateSource'])
        row = sources.candidate('https://www.youtube.com/watch?v=abc','','test')
        sources.parse_page(row,'<meta itemprop="uploadDate" content="2024-02-29">')
        self.assertEqual('2024-02-29',row['date'])

    def test_json_ld_graph(self):
        row = sources.candidate('https://instagram.com/p/test/','','test')
        preview = sources.parse_page(row,self.unrelated+'''<script type="application/ld+json">
            {"@graph":[{"@type":"Comment","datePublished":"2010-01-01"},
            {"url":"https://instagram.com/p/other/","datePublished":"2020-01-01"},
            {"url":"https://instagram.com/p/test/","datePublished":"2023-11-01",
            "image":[{"contentUrl":"https://example.com/img"}]}]}</script>''')
        self.assertEqual('https://example.com/img',preview)
        self.assertEqual('2023-11-01',row['date'])
        self.assertEqual('',row['description'])

    def test_conflicting_canonical_for_anonymous_reddit_post(self):
        row = sources.candidate('https://reddit.com/comments/xyz/','','test')
        preview = sources.parse_page(row,'''
            <link rel="canonical" href="/r/a/comments/abc/other/">
            <shreddit-post post-title="Wrong" created-timestamp="2021-03-08"></shreddit-post>''')
        self.assertEqual('',preview)
        self.assertEqual('Указанный пост не найден',row['pageStatus'])
        self.assertFalse(row['date'] or row['title'])

    def test_post_urls(self):
        for path in ('ok.ru/group/123/topic/456','threads.com/@abc/post/Y123','facebook.com/a/posts/123',
                     'flickr.com/photos/test/23','dzen.ru/a/aaa','foo.tumblr.com/post/123/test',
                     'tiktok.com/@name/photo/123','vk.com/photos?z=photo-123_5%2Fwall-1'):
            self.assertEqual('Публикация',sources.candidate('https://'+path,'','test')['kind'],path)
        for path in ('youtube.com/watch','reddit.com/r/test','t.me/channel','vk.com.fake.org/wall-123_456'):
            self.assertEqual('Сайт',sources.candidate('https://'+path,'','test')['kind'],path)


if __name__=='__main__':
    unittest.main(verbosity=2)
