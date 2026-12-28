"""Reverse search and public post parsers. No browser profiles, cookies or login."""
import base64
import hashlib
import ipaddress
import json
import re
import socket
import time
from datetime import datetime,timezone
from urllib.parse import urlsplit, urljoin, parse_qs
import requests
import urllib3
from bs4 import BeautifulSoup
from photo import compare

ENGINES = {
    'Яндекс': ('https://yandex.com/images/search?rpt=imageview&cbir_page=sites','upfile'),
    'Google Lens': ('https://lens.google.com/v3/upload','encoded_image')
}
UA = 'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/143.0.0.0 Safari/537.36'
HEAD = {'User-Agent':UA,'Accept-Language':'ru,en;q=0.8'}


def valid(url):
    if not isinstance(url,str) or len(url)>=8192 or re.search(r'[\x00-\x20\\\x7f]',url):
        return False
    try:
        p = urlsplit(url)
        return bool(p.scheme=='https' and p.hostname and '.' in p.hostname
                    and p.port in (None,443) and not p.username and not p.password
                    and not re.search(r'[\s%@]',p.netloc))
    except (TypeError,ValueError):
        return False


def domain(url):
    return urlsplit(url).hostname.lower().removeprefix('www.')


def public_get(url, limit=2_500_000):
    # Connect to exactly the vetted address, preserving SNI and hostname checks.
    deadline = time.monotonic()+13
    for _ in range(4):
        if not valid(url) or time.monotonic()>deadline:
            raise ValueError()
        p = urlsplit(requests.utils.requote_uri(url))
        host = p.hostname.encode('idna').decode('ascii')
        ips = [a[4][0] for a in socket.getaddrinfo(host,443,socket.AF_INET,socket.SOCK_STREAM)]
        if not ips or not all(ipaddress.ip_address(ip).is_global and not ipaddress.ip_address(ip).is_multicast for ip in ips):
            raise ValueError()
        with urllib3.HTTPSConnectionPool(ips[0],port=443,server_hostname=host,assert_hostname=host,
                cert_reqs='CERT_REQUIRED',ca_certs=requests.certs.where(),timeout=5) as pool:
            path = (p.path or '/')+('?' + p.query if p.query else '')
            headers={**HEAD,'Host':host,'Accept-Encoding':'identity'}
            if host.endswith('.wikimedia.org'):
                headers['User-Agent']='SledPhoto/2.0 (Windows photo provenance utility)'
            with pool.urlopen('GET',path,headers=headers,
                              redirect=False,retries=False,preload_content=False,decode_content=False) as r:
                if r.status in (301,302,303,307,308):
                    url = urljoin(url,r.headers['Location'])
                    continue
                if r.status!=200 or int(r.headers.get('Content-Length',0))>limit:
                    raise ValueError()
                data = bytearray()
                for block in r.stream(32768,decode_content=False):
                    data.extend(block)
                    if len(data)>limit or time.monotonic()>deadline:
                        raise ValueError()
                return bytes(data)
    raise ValueError()


def platform(url):
    host = domain(url)
    for name,sites in [('Telegram',('t.me','telegram.me')),('VK',('vk.com','vk.ru')),
        ('Reddit',('reddit.com','redd.it')),('X',('x.com','twitter.com')),
        ('Pinterest',('pinterest.com','pin.it','pinterest.ru')),('Instagram',('instagram.com',)),
        ('YouTube',('youtube.com','youtu.be')),('Bluesky',('bsky.app',)),('TikTok',('tiktok.com',)),
        ('Одноклассники',('ok.ru','odnoklassniki.ru')),('Threads',('threads.net','threads.com')),
        ('Facebook',('facebook.com','fb.watch')),('Flickr',('flickr.com','flic.kr')),
        ('Дзен',('dzen.ru','zen.yandex.ru')),('Tumblr',('tumblr.com',))]:
        if any(host==s or host.endswith('.'+s) for s in sites):
            return name
    return host


POST_PATHS = {
    'Telegram':r'^/(?:s/)?[a-z0-9_]+/\d+/?$',
    'X':r'^/(?:i/web|[^/]+)/status(?:es)?/\d+(?:/|$)',
    'Reddit':r'^/(?:r/[^/]+/|user/[^/]+/)?comments/[a-z0-9]+(?:/|$)|^/gallery/[a-z0-9]+/?$',
    'VK':r'^/(?:wall|photo|video|clip)-?\d+_\d+(?:/|$)',
    'Pinterest':r'^/pin/(?:[^/]+--)?\d+/?$',
    'Instagram':r'^/(?:[^/]+/)?(?:p|reel|tv)/[\w-]+/?$',
    'TikTok':r'^/@[^/]+/(?:video|photo)/\d+/?$',
    'Bluesky':r'^/profile/[^/]+/post/[\w-]+/?$',
    'YouTube':r'^/(?:shorts|live|post|embed)/[\w-]+/?$',
    'Одноклассники':r'/(?:topic|status|photo|video)/\d+(?:/|$)',
    'Facebook':r'/(?:posts|videos|reel)/[\w-]+(?:/|$)',
    'Threads':r'^/@[^/]+/post/[\w-]+/?$',
    'Flickr':r'^/photos/[^/]+/\d+(?:/|$)',
    'Дзен':r'^/(?:a|video/watch|shorts)/[\w-]+/?$',
    'Tumblr':r'^/(?:post/|[^/]+/)\d+(?:/|$)',
}


def vk_overlay_id(query):
    for value in query.get('w',[]) + query.get('z',[]):
        path = '/'+value.lstrip('/')
        if re.match(POST_PATHS['VK'],path):
            return path.split('/')[1]
    return ''


def is_post(site,url):
    p = urlsplit(url)
    q = parse_qs(p.query)
    if site=='VK':
        return bool(vk_overlay_id(q) or re.match(POST_PATHS[site],p.path))
    if site=='YouTube':
        if domain(url)=='youtu.be':
            return bool(re.fullmatch(r'/[\w-]+/?',p.path))
        if p.path=='/watch':
            return bool(q.get('v'))
    if site=='Facebook' and p.path in ('/photo.php','/photo/','/permalink.php','/story.php'):
        return bool(q.get('fbid') or q.get('story_fbid'))
    return site in POST_PATHS and bool(re.search(POST_PATHS[site],p.path,re.I))


def candidate(url,title,engine,thumb=''):
    site = platform(url)
    row = dict(url=url.split('#')[0],domain=domain(url),platform=site,title=str(title or '').strip()[:230],
                engine=engine,thumb=thumb or '',status='Без проверки',pageStatus='',date='',description='',
                kind='Публикация' if is_post(site,url) else 'Сайт')
    if site=='X' and row['kind']=='Публикация':
        m = re.search(r'/status(?:es)?/(\d{16,20})(?:/|$)',urlsplit(url).path)
        if m:
            dt = datetime.fromtimestamp(((int(m[1])>>22)+1288834974657)/1000,timezone.utc)
            if 2011<=dt.year and dt<=datetime.now(timezone.utc):
                row.update(date=dt.date().isoformat(),dateSource='из ID поста X')
    return row


def iso_date(value):
    if isinstance(value,str) and re.match(r'^\d{4}-\d{2}-\d{2}(?:[T ]|$)',value):
        try:
            return datetime.fromisoformat(value.replace('Z','+00:00')).date().isoformat()
        except ValueError:
            pass
    return ''


def commons_search(sha1hex):
    """Look up the current file revision by digest without transferring any image."""
    if not isinstance(sha1hex,str) or not re.fullmatch('[a-fA-F0-9]{40}',sha1hex):
        return dict(message='Некорректный SHA-1 файла',link=''),[]
    digest = sha1hex.lower()
    params = dict(action='query',list='allimages',aisha1=digest,aiprop='sha1|timestamp|url',
                  format='json',formatversion=2,ailimit=14)
    invalid = dict(message='Не удалось проверить ответ Commons',link='')
    with requests.Session() as s:
        s.trust_env = False
        r = s.get('https://commons.wikimedia.org/w/api.php',params=params,timeout=(5,10),
                  headers={'User-Agent':'SledPhoto/2.0 (Windows photo provenance utility)'},
                  allow_redirects=False)
        r.raise_for_status()
        if r.status_code!=200:
            return invalid,[]
        try:
            payload = r.json()
            if 'error' in payload or 'warnings' in payload:
                return invalid,[]
            items = payload['query']['allimages']
        except (KeyError,TypeError,ValueError,RecursionError):
            return invalid,[]
    if not isinstance(items,list):
        return invalid,[]
    found = {}
    for item in items[:14]:
        if not isinstance(item,dict) or str(item.get('sha1')).lower()!=digest:
            continue
        page = item.get('descriptionurl')
        if not valid(page) or urlsplit(page).hostname!='commons.wikimedia.org' or not urlsplit(page).path.startswith('/wiki/File:'):
            continue
        row = candidate(page,item.get('title') or item.get('name'),'Wikimedia Commons')
        row.update(platform='Wikimedia Commons',kind='Файл',status='Совпадает SHA-1',
                   compared='SHA-1 файла',date=iso_date(item.get('timestamp')))
        if row['date']:
            row['dateSource']='загрузка на Commons'
        found[row['url']] = row
    if items and not found:
        return invalid,[]
    rows = list(found.values())
    return dict(message=f'Совпадений SHA-1 · {len(rows)}',link=rows[0]['url'] if rows else ''),rows


def lens_images(soup):
    """Extract deferred thumbnails by ID, without evaluating any JavaScript."""
    images = {}
    for tag in soup.find_all('script'):
        script = tag.string or ''
        if 'google.ldi' in script:
            for key,value in re.findall(r"""['"](dimg_[\w-]+)['"]\s*:\s*['"]([^'"]+)['"]""",script):
                images[key] = value.replace(r'\u003d','=').replace(r'\u0026','&').replace(r'\/','/')
        if '_setImagesSrc' in script:
            data = re.search(r"""\bs\s*=\s*['"](data:image/[\w.+-]+;base64,[^'"]+)['"]""",script)
            ids = re.search(r'\bii\s*=\s*\[([^\]]+)\]',script)
            if data and ids and len(data[1])<1500000:
                thumb = data[1].replace(r'\x3d','=')
                for key in re.findall(r"""['"]([\w-]+)['"]""",ids[1]):
                    images.setdefault(key,thumb)
    return images


def yandex_sites(soup):
    for node in soup.select('[data-state]'):
        try:
            state = json.loads(node['data-state'])['initialState']['cbirSites']['sites']
            if isinstance(state,list):
                return state
        except (ValueError,KeyError,TypeError,RecursionError):
            continue
    return None


def parse_results(engine,html):
    soup = html if isinstance(html,BeautifulSoup) else BeautifulSoup(html,'html.parser')
    found = {}
    if engine=='Яндекс':
        for item in yandex_sites(soup) or []:
            if not isinstance(item,dict) or not valid(item.get('url')):
                continue
            thumb = item.get('thumb')
            if isinstance(thumb,dict):
                thumb = thumb.get('url')
            thumb = thumb if isinstance(thumb,str) else ''
            row = candidate(item['url'],item.get('title'),engine,'https:'+thumb if thumb.startswith('//') else thumb)
            found.setdefault(row['url'],row)
    else:
        images = lens_images(soup)
        for a in soup.select('a.LBcIee[href],a.ngTNl[href],a[href^="/url?"],a[href^="https://"]:has(h3)'):
            url = a['href']
            if url.startswith('/url?') or (valid(url) and domain(url)=='google.com' and urlsplit(url).path=='/url'):
                q = parse_qs(urlsplit(url).query)
                url = (q.get('url') or q.get('q') or [''])[0]
            if not valid(url) or domain(url) in ('google.com','support.google.com','accounts.google.com','policies.google.com','lens.google.com'):
                continue
            card = a.find_parent(class_=['YxbOwd','vEWxFf']) or a
            title = (card.select_one('.Yt787,h3,.ZhosBf') or a).get_text(' ',strip=True)
            im = card.select_one('.q07dbf img,.zVq10e img') or a.find('img')
            thumb = ''
            if im:
                thumb = images.get(im.get('data-iid') or im.get('id')) or im.get('data-src') or im.get('src') or ''
                if thumb.startswith('//'):
                    thumb = 'https:'+thumb
            row = candidate(url,title,engine,thumb)
            prev = found.setdefault(row['url'],row)
            if not prev['thumb']:
                prev['thumb'] = thumb
    return list(found.values())[:14]


def lens_exact(soup,session):
    for a in soup.select('a[href*="udm=48"]'):
        url = urljoin('https://www.google.com',a['href'])
        if not valid(url) or domain(url)!='google.com' or urlsplit(url).path!='/search':
            continue
        if parse_qs(urlsplit(url).query).get('udm')!=['48']:
            continue
        try:
            response = session.get(url,timeout=(3,5),allow_redirects=False)
            if response.status_code==200:
                return parse_results('Google Lens',response.content.decode('utf8','replace'))
        except (requests.RequestException,ValueError,RecursionError):
            pass
        break
    return []


def search(engine,jpg):
    url,field = ENGINES[engine]
    hosts = ('yandex.com','yandex.ru','yandex.uz') if engine=='Яндекс' else ('google.com','lens.google.com','consent.google.com')
    with requests.Session() as s:
        s.trust_env = False
        s.headers.update(HEAD)
        files = {field:('image.jpg',jpg,'image/jpeg')}
        for _ in range(6):
            form = {'prg':'1'} if files and engine=='Яндекс' else None
            r = s.request('POST' if files else 'GET',url,files=files,data=form,timeout=(6,12),allow_redirects=False)
            if not r.is_redirect:
                break
            redirect = urljoin(url,r.headers['Location'])
            if not valid(redirect) or domain(redirect) not in hosts:
                return dict(message='Требуется браузер',link=''),[]
            url,files = redirect,None
        link = r.url if files is None and not r.is_redirect and valid(r.url) else ''
        if r.status_code in (403,429) or re.search(r'showcaptcha|/sorry/|consent\.google',r.url):
            return dict(message='Нужна проверка в браузере',link=link),[]
        if r.is_redirect:
            return dict(message='Слишком много перенаправлений',link=''),[]
        r.raise_for_status()
        tree = BeautifulSoup(r.content.decode('utf-8','replace'),'html.parser')
        if tree.select_one('form#captcha-form, form[action*="checkcaptcha"], .CheckboxCaptcha, .SmartCaptcha'):
            return dict(message='Нужна проверка в браузере',link=link),[]
        results = parse_results(engine,tree)
        if engine=='Google Lens':
            if not results and tree.select_one('a[href*="/httpservice/retry/enablejs"]'):
                return dict(message='Google требует JavaScript. Откройте поиск в браузере',link=link),[]
            exact = lens_exact(tree,s)
            if exact:
                by_url = {row['url']:row for row in exact}
                for row in results:
                    by_url.setdefault(row['url'],row)
                results = list(by_url.values())[:14]
        elif not results and yandex_sites(tree)==[]:
            return dict(message='Ответ получен · список сайтов пуст',link=link),[]
        return dict(message=f'Страниц найдено · {len(results)}' if results else 'Не удалось извлечь страницы',link=link),results


def structured_posts(doc):
    for tag in doc.select('script[type="application/ld+json"]')[:12]:
        try:
            value = json.loads(tag.string or '')
        except (ValueError,RecursionError):
            continue
        for root in value if isinstance(value,list) else [value]:
            if not isinstance(root,dict):
                continue
            graph = root.get('@graph',[])
            for obj in [root,root.get('mainEntity')] + (graph[:100] if isinstance(graph,list) else []):
                if not isinstance(obj,dict):
                    continue
                if obj.get('@type') in ('Person','Organization','WebSite','BreadcrumbList','Comment','ItemList'):
                    continue
                if obj.get('datePublished') or obj.get('uploadDate') or obj.get('headline'):
                    yield obj


def post_id(site,url):
    """Normalize alternative paths to the same publication, retaining IDs in queries."""
    parsed = urlsplit(url)
    path = parsed.path.rstrip('/')
    query = parse_qs(parsed.query)
    if site=='Telegram':
        return path.removeprefix('/s/').lstrip('/').lower()
    if site=='VK':
        return vk_overlay_id(query) or path.lstrip('/').split('/')[0]
    if site=='Reddit':
        match = re.search(r'/(?:comments|gallery)/([a-z0-9]+)(?:/|$)',path,re.I)
        if match:
            return match[1].lower()
    if site=='YouTube':
        if path=='/watch':
            return query.get('v',[''])[0]
        if domain(url)=='youtu.be' or path.startswith(('/shorts/','/embed/','/live/')):
            return path.split('/')[-1]
    if site=='X':
        match = re.search(r'/status(?:es)?/(\d+)(?:/|$)',path)
        if match:
            return match[1]
    if site=='Facebook':
        for param in ('fbid','story_fbid'):
            if query.get(param):
                return query[param][0]
    return path


def post_scope(row,doc,wanted):
    """Limit all extraction (including metadata) to the matched post on feeds."""
    site = row['platform']
    if site=='Telegram':
        blocks = doc.select('[data-post]')
        def matches(el):
            return el['data-post'].strip('/').lower()==wanted
        if not blocks and (urlsplit(row['url']).path.startswith('/s/') or len(doc.select('.tgme_widget_message_text'))>1):
            row['pageStatus']='Не удалось выделить пост'
            return None
    elif site=='VK' and wanted.startswith('wall'):
        blocks = doc.find_all(id=re.compile(r'^post-?\d+_\d+$')) + doc.find_all(attrs={'data-post-id':re.compile(r'^-?\d+_\d+$')})
        def matches(el):
            return (el.get('data-post-id') or el.get('id','').removeprefix('post'))==wanted[4:]
    elif site=='Reddit':
        blocks = doc.select('shreddit-post')
        def matches(el):
            key = (el.get('id') or el.get('thingid') or '').removeprefix('t3_')
            link = el.get('permalink')
            if link:
                key = post_id('Reddit',link)
            return key.lower()==wanted or (not key and len(blocks)==1)
    else:
        return doc
    if not blocks:
        return doc
    target = next((el for el in blocks if matches(el)),None)
    if target is None:
        row['pageStatus']='Указанный пост не найден'
        return None
    # Exclude nested recommendations or quoted posts from the selected block.
    for el in blocks:
        if el is not target and any(ancestor is target for ancestor in el.parents) and not matches(el):
            el.extract()
    return target


def parse_page(row,html):
    doc = BeautifulSoup(html,'html.parser')
    p = row['platform']
    row['pageStatus']=''
    wanted = post_id(p,row['url']) if row['kind']=='Публикация' else ''
    require_linked_post = False
    if wanted:
        root = doc
        doc = post_scope(row,doc,wanted)
        if doc is None:
            return ''
        anonymous = p=='Reddit' and doc.name=='shreddit-post' and not any(doc.get(k) for k in ('id','thingid','permalink'))
        if doc is root or anonymous:
            # VK may serve the underlying community for a post opened in an overlay.
            # A group URL or a missing canonical URL cannot authenticate its metadata.
            vk_overlay = p=='VK' and vk_overlay_id(parse_qs(urlsplit(row['url']).query))
            identified = False
            for tag in root.select('meta[property="og:url"][content],link[rel="canonical"][href]'):
                href = (tag.get('content') or tag.get('href') or '').strip()
                if not href or href.startswith('#'):
                    continue
                link = urljoin(row['url'],href)
                if not valid(link) or platform(link)!=p or not is_post(p,link):
                    if vk_overlay:
                        require_linked_post = True
                    continue
                if post_id(p,link)!=wanted:
                    row['pageStatus']='Указанный пост не найден'
                    return ''
                identified = True
            if vk_overlay and not identified:
                require_linked_post = True
    elif p=='Telegram' and doc.select_one('[data-post]'):
        row['pageStatus']='Не удалось выделить пост'
        return ''
    def prop(*keys):
        for k in keys:
            tag = doc.find('meta',attrs={'property':k}) or doc.find('meta',attrs={'name':k}) or doc.find('meta',attrs={'itemprop':k})
            if tag and tag.get('content'):
                return tag['content'].strip()
        return ''
    date = prop('article:published_time','datePublished','date','og:published_time')
    title = prop('og:title','twitter:title') or (doc.title.get_text(' ',strip=True) if doc.title else '')
    desc = prop('og:description','twitter:description','description')
    image = prop('og:image:secure_url','og:image','og:image:url','twitter:image','twitter:image:src','thumbnailUrl')
    if p=='Telegram':
        body = doc.select_one('.tgme_widget_message_text')
        pic = doc.select_one('.tgme_widget_message_photo_wrap')
        if body:
            desc = body.get_text(' ',strip=True)
        if pic:
            m = re.search(r'url\([\'"]?([^\'")]+)',pic.get('style',''))
            if m:
                image = m.group(1)
        tag = doc.select_one('.tgme_widget_message_date time[datetime]') or doc.select_one('time[datetime]')
        if tag:
            date = tag['datetime']
    elif p=='Reddit' and doc.name=='shreddit-post':
        title = doc.get('post-title') or title
        date = doc.get('created-timestamp') or date
        media = doc.get('content-href')
        if valid(media) and (domain(media)=='i.redd.it' or doc.get('post-type')=='image'):
            image = media
    elif p=='YouTube':
        date = prop('datePublished','uploadDate') or date
    elif p=='VK' and wanted.startswith('wall') and doc.name!='[document]':
        text = doc.select_one('.wall_post_text')
        if text:
            desc = text.get_text(' ',strip=True)
        stamp = doc.select_one('.post_date [time],.rel_date[time]')
        if stamp and re.fullmatch('[0-9]{9,10}',stamp['time']):
            date = datetime.fromtimestamp(int(stamp['time']),timezone.utc).isoformat()
    posts = list(structured_posts(doc))
    if wanted:
        linked = []
        unbound = []
        for obj in posts:
            uri = obj.get('url') or obj.get('@id') or obj.get('mainEntityOfPage')
            if isinstance(uri,dict):
                uri = uri.get('@id') or uri.get('url')
            if not isinstance(uri,str) or uri.startswith('#'):
                unbound.append(obj)
                continue
            uri = urljoin(row['url'],uri)
            if valid(uri) and platform(uri)==p and is_post(p,uri):
                linked.append((post_id(p,uri),obj))
        if linked:
            posts = [obj for key,obj in linked if key==wanted]
            if not posts and doc.name=='[document]':
                row['pageStatus']='Указанный пост не найден'
                return ''
            if posts and doc.name=='[document]' and (require_linked_post or len(posts)<len(linked)):
                date = title = image = desc = ''
        elif require_linked_post:
            row['pageStatus']='Не удалось выделить пост'
            return ''
        else:
            posts = unbound if len(posts)==1 else []
    for obj in posts:
        date = iso_date(date) or iso_date(obj.get('datePublished')) or iso_date(obj.get('uploadDate'))
        title = title or obj.get('headline') or obj.get('name')
        image = image or obj.get('thumbnailUrl') or obj.get('image')
        desc = desc or obj.get('description') or obj.get('articleBody')
        break
    if isinstance(image,list):
        image = image[0] if image else ''
    if isinstance(image,dict):
        image = image.get('contentUrl') or image.get('url')
    if iso_date(date):
        row.update(date=iso_date(date),dateSource='данные страницы')
    row.update(title=str(title or row['title'])[:230],description=str(desc or '')[:350])
    return urljoin(row['url'],image) if isinstance(image,str) and image else ''


def enrich(source,ref,sha,capture=None,second_pass=None):
    row = source.copy()
    thumb = row.pop('thumb','')
    if row.get('compared')=='SHA-1 файла':
        return row
    url = row['url']
    if row['platform']=='Telegram' and re.fullmatch(r'/(?:s/)?[\w]+/\d+/?',urlsplit(url).path):
        url = url.split('?')[0].replace('/s/','/',1).rstrip('/')+'?embed=1'
    preview = ''
    try:
        html = public_get(url)
        row.update(pageSHA256=hashlib.sha256(html.encode() if isinstance(html,str) else html).hexdigest(),
                   checkedUTC=datetime.now(timezone.utc).isoformat(timespec='seconds'))
    except Exception:
        row['pageStatus'] = 'Страница недоступна'
    else:
        try:
            preview = parse_page(row,html)
        except Exception:
            row['pageStatus'] = 'Не удалось разобрать страницу'
    for link,label in [(preview,'Превью страницы'),(thumb,'Миниатюра поиска')]:
        try:
            if valid(link):
                raw = public_get(link,5_000_000)
            elif link.startswith('data:image/') and len(link)<1500000:
                raw = base64.b64decode(link.split(',',1)[1],validate=True)
            else:
                continue
            row.update(status=compare(ref,raw,sha),compared=label,previewSHA256=hashlib.sha256(raw).hexdigest())
            if second_pass and label=='Превью страницы' and row['status'].startswith('Сходство'):
                second_pass(raw,row)
            if capture:
                try:
                    capture(raw)
                except Exception:
                    # A thumbnail rendering error must not alter a completed comparison.
                    pass
            if not row['status'].startswith('Сходство'):
                break
        except Exception:
            continue
    return row
