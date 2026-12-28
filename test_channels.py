"""Offline tests for public feeds. No desktop, network or account access."""
import unittest
from unittest.mock import patch

import channels
import sources


class Feeds(unittest.TestCase):
    def setUp(self):
        mock = patch.object(sources, 'public_get')
        self.fetch = mock.start()
        self.addCleanup(mock.stop)

    def collect(self, body, url='https://example.org/news/feed.xml', limit=12):
        self.fetch.return_value = body.encode('utf-8')
        return channels.collect(url, limit)

    def test_telegram_album_and_scope(self):
        rows = self.collect('''
            <div data-post="testFeed/11">
              <span class="tgme_widget_message_text">Старый</span>
              <a class="tgme_widget_message_photo_wrap" style="background-image:url(https://img.example/old.jpg)"></a>
            </div>
            <div data-post="testFeed/12">
              <span class="tgme_widget_message_text">Новые <b>фото</b></span>
              <a class="tgme_widget_message_date"><time datetime="2026-02-03T11:00:00+00:00"></time></a>
              <img src="https://img.example/avatar.jpg">
              <a class="tgme_widget_message_photo_wrap" href="https://t.me/testFeed/12"
                 style="background-image: url('https://img.example/12.jpg?a=1&amp;b=2')"></a>
              <a class="tgme_widget_message_photo_wrap" href="/testfeed/13?single"
                 style="background-image:url(//img.example/13.jpg)"></a>
              <a class="tgme_widget_message_photo_wrap" href="/other/888"
                 style="background-image:url(https://img.example/unknown.jpg)"></a>
            </div>
            <div data-post="foreign/10"><a class="tgme_widget_message_photo_wrap"
                style="background-image:url(https://other.example/10.jpg)"></a></div>''',
            'https://t.me/testFeed', 2)
        self.fetch.assert_called_once_with('https://t.me/s/testFeed', 2_500_000)
        self.assertEqual(['https://t.me/testFeed/12', 'https://t.me/testFeed/13'], [r['url'] for r in rows])
        self.assertEqual(['https://img.example/12.jpg?a=1&b=2', 'https://img.example/13.jpg'], [r['thumb'] for r in rows])
        for row in rows:
            self.assertEqual('Telegram', row['engine'])
            self.assertEqual('Новые фото', row['description'])
            self.assertEqual('2026-02-03', row['date'])
            self.assertEqual('публикация в Telegram', row['dateSource'])
            self.assertEqual('Без проверки', row['status'])

    def test_telegram_empty_and_unavailable(self):
        self.assertEqual([], self.collect('<div data-post="abc/100">Text only</div>', 'https://t.me/s/abc'))
        with self.assertRaisesRegex(ValueError, 'Telegram'):
            self.collect('<html>Join this private channel</html>', 'https://t.me/s/abc')

    def test_rss_media_enclosure_inline_and_duplicate(self):
        rows = self.collect('''<rss version="2.0" xmlns:m="http://search.yahoo.com/mrss/"
                     xmlns:content="http://purl.org/rss/1.0/modules/content/"><channel>
            <item>
              <title>Серия</title><link>https://example.org/article/7</link>
              <pubDate>Sat, 24 May 2025 12:34:56 +0000</pubDate>
              <m:group><m:content medium="image" url="//img.example/first"/>
                <m:thumbnail url="//img.example/small"/></m:group>
              <enclosure type="image/jpeg" url="/second.jpg"/>
              <enclosure type="audio/mpeg" url="/podcast.mp3"/>
              <description><![CDATA[<b>Описание</b><img src="/second.jpg">]]></description>
              <content:encoded><![CDATA[<img src="gallery/third.jpg"><img src="/track" width="1">]]></content:encoded>
            </item>
            <item><link>/article/8</link><m:thumbnail url="https://img.example/first"/></item>
            <item><m:content type="image/png" url="https://img.example/no-article"/></item>
            </channel></rss>''')
        self.fetch.assert_called_once()
        self.assertEqual(['https://img.example/first', 'https://example.org/second.jpg',
                          'https://example.org/article/gallery/third.jpg', 'https://img.example/first'],
                         [r['thumb'] for r in rows])
        self.assertEqual(['https://example.org/article/7']*3+['https://example.org/article/8'], [r['url'] for r in rows])
        self.assertEqual('Описание', rows[0]['description'])
        self.assertEqual('2025-05-24', rows[0]['date'])
        self.assertEqual('публикация в RSS', rows[0]['dateSource'])
        self.assertEqual('', rows[-1]['date'])
        self.assertEqual('', rows[-1]['dateSource'])

    def test_atom_xhtml_link_and_content(self):
        rows = self.collect('''<feed xmlns="http://www.w3.org/2005/Atom" xml:base="https://blog.example/">
            <entry><title>One</title>
              <link rel="self" href="/wrong.xml"/>
              <link rel="alternate" href="posts/10"/>
              <link rel="enclosure" href="files/10.jpg" type="image/jpeg"/>
              <published>2025-03-10T10:00:00Z</published>
              <updated>2025-05-01T10:00:00Z</updated>
              <content type="xhtml"><div xmlns="http://www.w3.org/1999/xhtml">Caption<img src="/more.png"/></div></content>
            </entry>
            <entry><id>https://blog.example/story</id><content type="image/png" src="files/story.png"/>
              <updated>2026-01-01</updated></entry>
            </feed>''')
        self.assertEqual(['https://blog.example/files/10.jpg', 'https://blog.example/more.png',
                          'https://blog.example/files/story.png'], [r['thumb'] for r in rows])
        self.assertEqual('Atom', rows[0]['engine'])
        self.assertEqual('https://blog.example/posts/10', rows[0]['url'])
        self.assertEqual('2025-03-10', rows[0]['date'])
        self.assertEqual('Caption', rows[1]['description'])
        self.assertEqual('', rows[-1]['date'])

    def test_reddit_subreddit_links_and_thumbnails(self):
        body = '''<feed xmlns="http://www.w3.org/2005/Atom" xmlns:media="http://search.yahoo.com/mrss/">
            <entry><title>Public post</title>
              <link href="https://www.reddit.com/r/pics/comments/abc/title/"/>
              <published>2025-03-10T10:00:00Z</published>
              <media:thumbnail url="https://thumbs.redditmedia.com/small.jpg"/>
              <content type="html">&lt;a href="https://i.redd.it/f.jpg"&gt;[link]&lt;/a&gt;</content>
            </entry>
            <entry><link href="/r/pics/comments/xyz/"/>
              <media:thumbnail url="https://thumbs.redditmedia.com/x.jpg"/></entry>
            <entry><link href="/r/other/comments/wrong/"/>
              <media:thumbnail url="https://thumbs.redditmedia.com/wrong.jpg"/></entry>
            </feed>'''
        for url in ('r/pics', 'https://www.reddit.com/r/pics/', 'https://reddit.com/r/pics/.rss'):
            rows = self.collect(body, url)
            self.fetch.assert_called_with('https://www.reddit.com/r/pics/.rss', 2_500_000)
            self.assertEqual(['https://i.redd.it/f.jpg', 'https://thumbs.redditmedia.com/x.jpg'], [r['thumb'] for r in rows])
            self.assertEqual('Reddit', rows[0]['engine'])
            self.assertEqual('Reddit', rows[0]['platform'])

    def test_dangerous_urls_and_private_invites(self):
        for url in ('https://127.0.0.1/news.xml', 'http://rss.example/feed', 'https://test:secret@feed.example',
                    'https://t.me/+abcdef', 'https://t.me/channel/123', 'r/a/b', 'data:image/png;base64,AA'):
            with self.subTest(url=url), self.assertRaises(ValueError):
                channels.collect(url)
        for value in (0, -2, None, True):
            with self.assertRaises(ValueError):
                channels.collect('https://example.org/rss', value)
        self.fetch.assert_not_called()
        self.assertEqual([], self.collect('''<rss><channel><item><link>https://example.org/1</link>
            <description><![CDATA[<img src="http://bad.com/a"><img src="file:///secret">
            <img src="https://192.168.1.1/a"><img src="data:image/jpeg;base64,AA">]]></description>
            </item></channel></rss>'''))

    def test_invalid_feed_and_sanitized_errors(self):
        for body in ['<!DOCTYPE rss [<!ENTITY x "secret">]><rss><channel>&x;</channel></rss>',
                     '<html>secret</html>', '<rss>secret', '<rss/>']:
            with self.assertRaises(ValueError) as caught:
                self.collect(body)
            self.assertNotIn('secret', str(caught.exception))
        self.fetch.side_effect = RuntimeError('private request details')
        with self.assertRaises(ValueError) as caught:
            channels.collect('https://feed.example/rss?token=secret')
        self.assertNotIn('secret', str(caught.exception))
        self.assertNotIn('private', str(caught.exception))

    def test_limit_is_per_image(self):
        body = ('<rss><channel><item><link>https://example.org/1</link>' +
                ''.join(f'<enclosure type="image/jpeg" url="/{i}"/>' for i in range(45)) +
                '</item></channel></rss>')
        self.assertEqual(12, len(self.collect(body)))
        self.assertEqual(30, len(self.collect(body, limit=100)))


if __name__ == '__main__':
    unittest.main(verbosity=2)
