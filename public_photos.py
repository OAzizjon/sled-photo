"""Two public catalogues. GET requests contain only the chosen text, never photo bytes."""
import json
import re
from urllib.parse import urlencode, urlsplit
from sources import public_get, valid, iso_date, candidate, domain

PROVIDERS={'flickr':'Flickr','nasa':'NASA Images'}


def _flickr(query,limit):
    tags=','.join(re.findall(r'[\w-]+',query)[:6])
    if not tags:
        raise ValueError('Введите хотя бы одну метку Flickr.')
    url='https://www.flickr.com/services/feeds/photos_public.gne?'+urlencode(
        {'tags':tags,'tagmode':'all','format':'json','nojsoncallback':1})
    payload=json.loads(public_get(url))
    items=payload['items']
    if not isinstance(items,list):
        raise TypeError()
    for item in items[:30]:
        if not isinstance(item,dict) or not isinstance(item.get('media'),dict):
            continue
        page=item.get('link')
        thumb=item['media'].get('m')
        if not (valid(page) and valid(thumb) and domain(page)=='flickr.com'
                and domain(thumb).endswith('.staticflickr.com')):
            continue
        match=re.fullmatch(r'/photos/[^/]+/(\d+)/?',urlsplit(page).path)
        if not match or not urlsplit(thumb).path.split('/')[-1].startswith(match[1]+'_'):
            continue
        row=candidate(page,item.get('title'),'Flickr',thumb)
        stamp=iso_date(item.get('published'))
        row.update(apiId=match[1],apiProvider='flickr',date=stamp,dateSource='публикация Flickr' if stamp else '')
        yield row


def _nasa(query,limit):
    url='https://images-api.nasa.gov/search?'+urlencode(
        {'q':query,'media_type':'image','page_size':limit})
    items=json.loads(public_get(url))['collection']['items']
    if not isinstance(items,list):
        raise TypeError()
    for item in items[:30]:
        if not isinstance(item,dict) or not isinstance(item.get('data'),list) or not item['data']:
            continue
        asset=item['data'][0]
        if not isinstance(asset,dict) or asset.get('media_type')!='image':
            continue
        key=asset.get('nasa_id')
        if not isinstance(key,str) or not re.fullmatch(r'[a-zA-Z0-9_.-]{2,100}',key):
            continue
        for link in item.get('links') or []:
            if not isinstance(link,dict) or link.get('render')!='image':
                continue
            thumb=link.get('href')
            if not (valid(thumb) and domain(thumb)=='images-assets.nasa.gov'
                    and urlsplit(thumb).path.startswith('/image/'+key+'/')):
                continue
            row=candidate('https://images.nasa.gov/details/'+key,asset.get('title') or key,'NASA Images',thumb)
            # Media creation is not publication. Never use it in the publication chronology.
            row.update(apiId=key,apiProvider='nasa',assetDate=iso_date(asset.get('date_created')),
                       description=str(asset.get('description') or '')[:350])
            yield row
            break


def collect(provider,query,limit=8):
    if provider not in PROVIDERS or not isinstance(query,str) or not 1<=len(query.strip())<=120:
        raise ValueError('Выберите каталог и введите запрос до 120 символов.')
    limit=min(max(1,limit),24)
    rows={}
    try:
        for item in (_flickr if provider=='flickr' else _nasa)(query.strip(),limit):
            rows.setdefault(item['url'],item)
            if len(rows)>=limit:
                break
    except Exception:
        raise ValueError('Каталог не ответил или изменил формат данных.') from None
    return list(rows.values())
