"""Read one public Telegram page or RSS/Atom feed. No image fetches or account state."""
from email.utils import parsedate_to_datetime
import ipaddress
import re
from urllib.parse import urljoin, urlsplit
from xml.etree import ElementTree as ET

from bs4 import BeautifulSoup

import sources


_MAX_BYTES = 2_500_000
_MAX_ROWS = 30
_CHANNEL = re.compile(r'/(?:s/)?([a-z][a-z0-9_]{2,31})/?', re.I | re.ASCII)
_SUB = re.compile(r'/?r/([a-z0-9_]{2,30})(?:/(new|hot|top|rising))?/?(?:\.rss)?/?', re.I | re.ASCII)
_TELEGRAM = ('t.me', 'telegram.me')
_REDDIT = ('reddit.com', 'old.reddit.com', 'new.reddit.com', 'm.reddit.com')
_BACKGROUND = re.compile(r"""background-image\s*:\s*url\(\s*['"]?([^'")\s]+)""", re.I)
_IMAGE = re.compile(r'\.(?:jpe?g|png|webp|gif|avif|bmp|tiff?)$', re.I)
_XML_BASE = '{http://www.w3.org/XML/1998/namespace}base'
_BAD_URL = 'Укажите HTTPS-адрес публичной ленты, канала Telegram или сообщества r/название.'
_BAD_FEED = 'Вместо публичной ленты получен неподдерживаемый ответ. Проверьте ссылку на RSS или Atom.'
_BAD_CHANNEL = 'Не удалось открыть публичные публикации Telegram. Проверьте адрес и доступность канала.'


def _https(value, base=''):
    """Filter unusable links. public_get separately checks actual DNS addresses on every hop."""
    if not isinstance(value, str) or not value.strip() or value.strip().startswith('#'):
        return ''
    try:
        url = urljoin(base, value.strip()).split('#', 1)[0]
        if not sources.valid(url):
            return ''
        host = urlsplit(url).hostname.rstrip('.')
        if host.endswith(('.localhost', '.local', '.internal')):
            return ''
        try:
            ip = ipaddress.ip_address(host)
        except ValueError:
            return url
        return url if ip.is_global and not ip.is_multicast else ''
    except (TypeError, ValueError):
        return ''


def _target(value):
    if not isinstance(value, str):
        raise ValueError(_BAD_URL)
    value = value.strip()
    sub = _SUB.fullmatch(value)
    if not sub:
        url = _https(value)
        if not url:
            raise ValueError(_BAD_URL)
        host, path = sources.domain(url), urlsplit(url).path
        if host in _TELEGRAM:
            name = _CHANNEL.fullmatch(path)
            if not name or name[1].lower() in ('joinchat', 'share', 'addstickers', 'login'):
                raise ValueError('Нужна ссылка на открытый канал Telegram, например https://t.me/s/telegram.')
            return 'https://t.me/s/' + name[1], name[1], ''
        if host not in _REDDIT:
            return url, '', ''
        sub = _SUB.fullmatch(path)
        if not sub:
            raise ValueError('Укажите сообщество Reddit в виде r/название.')
    suffix = '/' + sub[2].lower() if sub[2] else ''
    return 'https://www.reddit.com/r/' + sub[1] + suffix + '/.rss', '', sub[1]


def _candidate(page, image, title, engine, date, source, description):
    row = sources.candidate(page, title or sources.domain(page), engine, image)
    row.update(kind='Публикация', description=' '.join(description.split())[:350],
               date=date, dateSource=source if date else '')
    return row


def _telegram(data, channel):
    doc = BeautifulSoup(data.decode('utf-8', 'replace'), 'html.parser')
    pattern = re.compile(re.escape(channel) + r'/([0-9]+)', re.I | re.ASCII)
    found = False
    # Public Telegram pages list older posts first. Keep image order inside each album.
    for block in reversed(doc.select('[data-post]')[-200:]):
        match = pattern.fullmatch(block.get('data-post', ''))
        if not match or block.find_parent(attrs={'data-post': True}):
            continue
        found = True
        body = block.select_one('.tgme_widget_message_text')
        desc = body.get_text(' ', strip=True) if body else ''
        when = block.select_one('.tgme_widget_message_date time[datetime]') or block.select_one('time[datetime]')
        date = sources.iso_date(when.get('datetime')) if when else ''
        for photo in block.select('.tgme_widget_message_photo_wrap'):
            if photo.find_parent(attrs={'data-post': True}) is not block:
                continue
            style = _BACKGROUND.search(photo.get('style', ''))
            image = _https(style[1] if style else photo.get('src'), 'https://t.me/')
            if not image:
                continue
            # Telegram albums have a single text/date, but each tile may have its own post URL.
            post_id = match[1]
            if photo.has_attr('href'):
                href = _https(photo['href'], 'https://t.me/')
                if not href or sources.domain(href) not in _TELEGRAM:
                    continue
                linked = pattern.fullmatch(urlsplit(href).path.removeprefix('/s/').strip('/'))
                if not linked:
                    continue
                post_id = linked[1]
            page = f'https://t.me/{channel}/{post_id}'
            yield _candidate(page, image, f'@{channel} · {post_id}', 'Telegram', date,
                             'публикация в Telegram', desc)
    if not found:
        raise ValueError(_BAD_CHANNEL)


def _name(node):
    return node.tag.rsplit('}', 1)[-1].lower()


def _text(node):
    return ' '.join(''.join(node.itertext()).split())


def _date(value):
    if not value:
        return ''
    date = sources.iso_date(value)
    if date:
        return date
    try:
        return parsedate_to_datetime(value).date().isoformat()
    except (ValueError, TypeError, OverflowError):
        return ''


def _article(entry, base):
    fallback = ''
    for node in entry:
        key = _name(node)
        if key == 'link' and node.get('rel', 'alternate') == 'alternate':
            page = _https(node.get('href') or node.text, _https(node.get(_XML_BASE), base) or base)
            if page:
                return page
        if key in ('guid', 'id') and node.get('isPermaLink', 'true').lower() != 'false':
            fallback = _https(node.text)
    return fallback


def _media(entry, base, page, reddit):
    files, inline, thumbnails = [], [], []
    description = ''
    for node in entry.iter():
        key = _name(node)
        kind = node.get('type', '').split(';')[0].lower()
        if key in ('content', 'enclosure', 'thumbnail') or (key == 'link' and node.get('rel') == 'enclosure'):
            url = _https(node.get('url') or node.get('href') or node.get('src'), _https(node.get(_XML_BASE), base) or base)
            if not url:
                continue
            if key == 'thumbnail':
                thumbnails.append(url)
            elif kind.startswith('image/') or node.get('medium') == 'image' or (
                    not kind and node.get('medium') is None and _IMAGE.search(urlsplit(url).path)):
                files.append(url)
    for node in entry:
        if _name(node) not in ('description', 'encoded', 'summary', 'content'):
            continue
        if node.get('url') or node.get('src'):
            continue
        # Inline XHTML and escaped HTML are both common in Atom feeds.
        for child in node.iter():
            if _name(child) == 'img':
                inline.append(_https(child.get('src'), page))
        fragment = _text(node)[:100_000]
        if '<' not in fragment:
            description = description or fragment
            continue
        doc = BeautifulSoup(fragment, 'html.parser')
        description = description or doc.get_text(' ', strip=True)
        for img in doc.select('img[src]'):
            if img.get('width') not in ('0', '1') and img.get('height') not in ('0', '1'):
                inline.append(_https(img['src'], page))
        if reddit:
            for link in doc.select('a[href]'):
                url = _https(link['href'], page)
                if url and sources.domain(url) == 'i.redd.it' and _IMAGE.search(urlsplit(url).path):
                    files.append(url)
    inline = [url for url in inline if url]
    images = files if reddit and files else files + inline
    return description, images or thumbnails


def _feed(data, url, subreddit):
    # ElementTree handles namespace URIs. Reject DTDs before any entity expansion.
    if b'<!DOCTYPE' in data.replace(b'\0', b'').upper():
        raise ValueError(_BAD_FEED)
    try:
        root = ET.fromstring(data)
    except (ET.ParseError, ValueError, LookupError):
        raise ValueError(_BAD_FEED) from None
    base = _https(root.get(_XML_BASE), url) or url
    if _name(root) == 'feed':
        container, tag, kind = root, 'entry', 'Atom'
    elif _name(root) in ('rss', 'rdf'):
        container = root if _name(root) == 'rdf' else next((el for el in root if _name(el) == 'channel'), None)
        if container is None:
            raise ValueError(_BAD_FEED)
        tag, kind = 'item', 'RSS'
    else:
        raise ValueError(_BAD_FEED)
    if container is not root:
        base = _https(container.get(_XML_BASE), base) or base
    entries = (node for node in container if _name(node) == tag)
    for i, entry in enumerate(entries):
        if i >= 200:
            break
        entry_base = _https(entry.get(_XML_BASE), base) or base
        page = _article(entry, entry_base)
        if not page:
            continue
        if subreddit and (sources.domain(page) not in _REDDIT or not re.match(
                r'^/r/' + re.escape(subreddit) + r'/comments/[a-z0-9]+(?:/|$)', urlsplit(page).path, re.I)):
            continue
        title = next((_text(el) for el in entry if _name(el) == 'title'), '')
        date = next((_date(_text(el)) for el in entry if _name(el) in ('pubdate', 'published', 'date')), '')
        desc, images = _media(entry, entry_base, page, bool(subreddit))
        for image in images:
            yield _candidate(page, image, title, 'Reddit' if subreddit else kind, date,
                             'публикация в ' + kind, desc)


def collect(url: str, limit: int = 12) -> list[dict]:
    """Return up to 30 image/publication pairs in feed order. No pagination or media downloads."""
    if type(limit) is not int or limit < 1:
        raise ValueError('Укажите положительное число изображений.')
    address, channel, subreddit = _target(url)
    try:
        data = sources.public_get(address, _MAX_BYTES)
    except Exception:
        raise ValueError('Публичная лента недоступна. Проверьте адрес и доступ к сайту.') from None
    if not isinstance(data, bytes) or len(data) > _MAX_BYTES:
        raise ValueError(_BAD_FEED)
    rows, seen = [], set()
    try:
        entries = _telegram(data, channel) if channel else _feed(data, address, subreddit)
        for row in entries:
            key = row['url'], row['thumb']
            if key in seen:
                continue
            seen.add(key)
            rows.append(row)
            if len(rows) >= min(limit, _MAX_ROWS):
                break
    except ValueError as exc:
        if str(exc) in (_BAD_FEED, _BAD_CHANNEL):
            raise
        raise ValueError(_BAD_FEED) from None
    except Exception:
        raise ValueError(_BAD_FEED) from None
    return rows
