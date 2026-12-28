"""Offline chronology checks using the same source records as the application."""
from copy import deepcopy
from datetime import date, timedelta
import json
import unittest
from unittest.mock import patch

from history_check import assess
from sources import candidate, parse_page


def row(stamp, url='https://example.org/post', **changes):
    item = candidate(url, 'Фото', 'Яндекс')
    item.update(date=stamp, status='Похожая копия', compared='Превью страницы')
    item.update(changes)
    return item


class HistoryTests(unittest.TestCase):
    def setUp(self):
        guard = patch('socket.getaddrinfo', side_effect=AssertionError('offline test'))
        guard.start()
        self.addCleanup(guard.stop)

    def test_no_results_cannot_establish_origin(self):
        for claim in ('', '2018'):
            result = assess([], claim)
            self.assertEqual(result['verdict'], 'empty')
            self.assertEqual(result['sites'], 0)
            self.assertIn('не установлены', result['caution'])
            self.assertEqual(result['events'], [])

    def test_timeline_does_not_invent_a_claim_from_exif(self):
        pages = [row('2020-01'), row('2019-12-12', 'https://other.org/file')]
        original = deepcopy(pages)
        result = assess(pages, captured='2020:01:31 12:30:00')
        self.assertEqual(result['verdict'], 'timeline')
        self.assertEqual(result['captured'], '2020-01-31')
        self.assertEqual(result['claimed'], '')
        self.assertEqual(result['conflicts'], [2])
        self.assertEqual([e['ref'] for e in result['events']], [2, 1])
        self.assertEqual({e['relation'] for e in result['events']}, {'unknown'})
        self.assertEqual(json.loads(json.dumps(result)), result)
        self.assertEqual(pages, original)

    def test_partial_dates_are_closed_periods(self):
        for stamp, claim, expected in [
            ('2019', '2020-01', 'earlier'), ('2019-12-31', '2020', 'earlier'),
            ('2020', '2020-12-31', 'overlap'), ('2020-01-01', '2020', 'overlap'),
            ('2020-02', '2020-02-29', 'overlap'), ('2020-02', '2020-03-01', 'earlier'),
            ('2020-03-01', '2020-02', 'later'), ('2020-03', '2019', 'later'),
            ('2020-02-29', '29.02.2020', 'overlap'),
            ('2020-02-29T23:50:10.503-10:00', '2020-03-01T00:00:00Z', 'earlier'),
        ]:
            with self.subTest(stamp=stamp, claim=claim):
                result = assess([row(stamp)], claim)
                self.assertEqual(result['verdict'], expected)
                self.assertEqual(result['events'][0]['relation'], expected)
                self.assertEqual(result['earlier'], [1] if expected == 'earlier' else [])

    def test_reject_bad_or_future_dates(self):
        tomorrow = (date.today() + timedelta(days=1)).isoformat()
        for value in ('0000', '1970-01-01', '2018-00', '2018-13', '2021-02-29', '2021-02-28junk',
                      '2020-05-31T25:30Z', '2021-01-01T12:55+03:95', tomorrow, '9'*1000):
            with self.subTest(value=value):
                result = assess([row(value)], '2020')
                self.assertEqual(result['verdict'], 'empty')
                self.assertTrue(result['warnings'])
                result = assess([row('2018')], value)
                self.assertEqual(result['verdict'], 'invalid')
                self.assertFalse(result['earlier'])
                self.assertEqual(result['events'][0]['relation'], 'unknown')
        self.assertEqual(assess([row(date.today().isoformat())])['verdict'], 'timeline')

    def test_ignore_invalid_exif_and_allow_one_day(self):
        pages = [row('2019-12-31'), row('2019-12-30', 'https://second.org/p')]
        for value in ('2020:01:01 02:00:00', '2020', '2020-01'):
            result = assess(pages, '2020', value)
            self.assertEqual(result['conflicts'], [2])
            self.assertEqual(result['earlier'], [2, 1])
        result = assess(pages, '2020', '0000:00:00 00:00:00')
        self.assertFalse(result['captured'])
        self.assertFalse(result['conflicts'])
        self.assertTrue(result['warnings'])

    def test_cannot_borrow_date_from_thumbnail_or_page_error(self):
        result = assess([
            row('2016', compared='Миниатюра поиска', status='Идентичный файл'),
            row('2015', pageStatus='Указанный пост не найден'),
            row('', status='Идентичный файл'),
            row('2017', compared='Миниатюра поиска', pageStatus='Страница недоступна'),
            row('2014', status='Сходство не подтверждено'),
            row('2013', compared=''),
            row('2021', status='Возможно, отражение'),
        ], '2020', '2019')
        self.assertEqual(result['thumbnails'], [1, 4])
        self.assertEqual(result['verdict'], 'later')
        self.assertFalse(result['conflicts'])
        self.assertEqual(result['events'][0]['refs'], [7])

    def test_common_file_and_preview_statuses(self):
        items = [
            row('2017', 'https://commons.wikimedia.org/wiki/File:Test.jpg',
                compared='SHA-1 файла', status='Совпадает SHA-1', dateSource='загрузка на Commons'),
            row('2018', 'https://example.org/p', status='Идентичный файл'),
            row('2019', 'https://example.org/q', status='Похожая копия · кадрирование'),
            row('2000', 'https://other.org/wiki/File:Test.jpg', compared='SHA-1 файла', status='Совпадает SHA-1'),
            row('2001', 'https://other.org/p', compared='Превью страницы', status='Совпадает SHA-1'),
        ]
        result = assess(items, '2019')
        self.assertEqual(result['earlier'], [1, 2])
        self.assertEqual(result['earlierSites'], 2)
        self.assertEqual([e['evidence'] for e in result['events']], ['sha1', 'sha256', 'preview'])

    def test_site_count_is_separate_from_link_count(self):
        result = assess([
            row('2017', 'https://www.site.co.uk/post/?id=1&utm_medium=social#part'),
            row('2017-02', 'https://site.co.uk/post?fbclid=123&id=1', engine='Google Lens'),
            row('2018', 'https://site.co.uk/post?id=2'),
            row('2019', 'https://news.site.co.uk/article'),
            row('2020', 'https://elsewhere.co.uk/story'),
        ], '2020')
        self.assertEqual(result['sites'], 2)
        self.assertEqual(result['earlierSites'], 1)
        self.assertEqual(result['earlier'], [2, 3, 4])
        self.assertEqual(result['events'][0]['refs'], [1, 2])
        self.assertEqual(result['events'][0]['date'], '2017-02')

    def test_post_aliases(self):
        for left, right in [
            ('t.me/s/channel/42?single', 'telegram.me/Channel/42'),
            ('x.com/p/status/123456', 'twitter.com/p/status/123456/photo/1'),
            ('vk.com/group?w=wall-13_56', 'vk.ru/wall-13_56'),
            ('youtube.com/watch?v=test1&t=20', 'youtu.be/test1'),
            ('reddit.com/r/example/comments/abcd/title', 'old.reddit.com/gallery/abcd'),
        ]:
            with self.subTest(left=left):
                pages = [row('2018', 'https://'+url) for url in (left, right)]
                result = assess(pages, '2020')
                self.assertEqual(result['sites'], 1)
                self.assertEqual(result['earlier'], [1])
                self.assertEqual(result['events'][0]['refs'], [1, 2])

    def test_conflicting_dates_for_same_link_are_not_cherry_picked(self):
        pages = [row('2012'), row('2019'), row('2020-03', 'https://other.org/post')]
        result = assess(pages, '2018')
        self.assertEqual(result['verdict'], 'later')
        self.assertEqual(result['events'][0]['ref'], 3)
        self.assertIn('[1], [2]', result['warnings'][0])

    def test_raw_source_metadata_cannot_supply_a_match(self):
        page = candidate('https://t.me/s/news/42', '', 'Google Lens')
        parse_page(page, '<div data-post="news/42"><time datetime="2018-10-31T00:03:01Z"></time></div>')
        self.assertEqual(assess([page], '2019')['verdict'], 'empty')
        page.update(compared='Превью страницы', status='Похожая копия')
        result = assess([page], '2019')
        self.assertEqual(result['verdict'], 'earlier')
        self.assertEqual(result['events'][0]['date'], '2018-10-31')

    def test_reject_non_links_or_unusable_values(self):
        pages = [None, {}, row(None), row('2018', status=None)]
        for url in ('', 'javascript:alert(1)', 'https://u:p@example.org/', 'https://a.b/a b', None):
            item = row('2019')
            item['url'] = url
            pages.append(item)
        self.assertEqual(assess(pages, '2020')['events'], [])


if __name__ == '__main__':
    unittest.main()
