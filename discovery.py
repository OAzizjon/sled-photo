"""Bounded direct search. No reverse upload, browser profiles, AI or implicit saving."""
from concurrent.futures import ThreadPoolExecutor, wait, FIRST_COMPLETED
from datetime import datetime,timezone
import hashlib
import re
import secrets
import time

import channels
import public_photos
from local_index import Index
from sources import valid, domain, public_get
from photo import compare

PROVIDERS=dict(public_photos.PROVIDERS)
MEDIA='Вложение публикации'
MAX_NETWORK=24
MAX_ROWS=36
SIZE=5_000_000


def _options(opts):
    if not isinstance(opts,dict) or type(opts.get('save',False)) is not bool:
        raise ValueError('Проверьте параметры поиска')
    mode=opts.get('mode')
    if mode=='local' and not opts.get('save') and set(opts)<= {'mode','save'}:
        return mode,[('Локальная коллекция','')]
    if mode=='text':
        query=opts.get('query')
        providers=opts.get('providers')
        if (not isinstance(query,str) or not 1<=len(query.strip())<=120 or
                not isinstance(providers,list) or not 1<=len(providers)<=len(PROVIDERS)
                or not all(isinstance(p,str) and p in PROVIDERS for p in providers)):
            raise ValueError('Введите фразу и выберите источник')
        return mode,[(p,query.strip()) for p in dict.fromkeys(providers)]
    if mode=='feeds':
        addresses=opts.get('feeds')
        if (not isinstance(addresses,list) or not 1<=len(addresses)<=3 or
                not all(isinstance(s,str) and 1<=len(s.strip())<=1024 for s in addresses)):
            raise ValueError('Укажите до трёх публичных лент, каждую с новой строки')
        items=[]
        for url in dict.fromkeys(x.strip() for x in addresses):
            if not valid(url) and not re.fullmatch(r'/?r/[A-Za-z0-9_]{2,30}/?',url):
                raise ValueError('Нужен HTTPS-адрес ленты или r/название')
            label=domain(url) if valid(url) else 'Reddit'
            items.append((f'{len(items)+1} · {label}',url))
        return mode,items
    raise ValueError('Выберите режим поиска')


def _collect(mode,source,value,limit):
    if mode=='feeds':
        rows=channels.collect(value,limit=limit)
    else:
        rows=public_photos.collect(source,value,limit=limit)
    pairs=[]
    seen=set()
    for row in rows[:limit]:
        page,thumb=row.get('url'),row.get('thumb')
        if not valid(page) or not valid(thumb) or (page,thumb) in seen:
            continue
        seen.add((page,thumb))
        record=dict(row,compared=MEDIA)
        # A generic syndication feed may cite a third-party page which has a
        # different date. Do not transfer that claim to the linked page.
        if (mode=='feeds' and row.get('engine') in ('RSS','Atom') and
                (not valid(value) or domain(page)!=domain(value))):
            record.update(date='',dateSource='',pageStatus='Другая площадка. Дата ленты исключена из хронологии.')
        pairs.append((record,None))
    return pairs


def _score(row):
    if row.get('pageStatus'):
        return 0
    if row.get('compared')=='Миниатюра поиска':
        return 0
    status=row.get('status','')
    if status.startswith(('Идентичный файл','Совпадает SHA-1')):
        return 3
    return 2 if status.startswith(('Похожая копия','Возможно, отражение')) else 1


def _evaluate(job,row,raw):
    import sled
    if not raw or len(raw)>SIZE:
        return None
    sha=job.data['photo']['sha']
    local=row.get('localIndex')
    digest=row['previewSHA256'] if local else hashlib.sha256(raw).hexdigest()
    status='Идентичный файл' if sha==digest else compare(job.ref,raw,'' if local else sha)
    if status=='Превью слишком большое':
        return None
    view=sled.preview_image(raw)
    if not view:
        return None
    item={k:row[k] for k in ('url','domain','platform','engine','date','dateSource','title','description',
          'kind','compared','pageStatus','originEngine','localIndex','indexedUTC','apiId','assetDate') if k in row}
    item.update(status=status,previewSHA256=digest,direct=True,
                checkedUTC=row.get('checkedUTC') or datetime.now(timezone.utc).isoformat(timespec='seconds'))
    sled.refine_match(job.jpg,view,item)
    item['previewId']=secrets.token_hex(6)
    return item,view


def merge(job):
    """Keep direct matches on repeat searches. Never attach one page's date to another."""
    regular=[row for row in job.data['pages'] if not row.get('direct')]
    known={row['url']:row for row in regular}
    selected=[]
    for row,view in job.direct_rows.values():
        previous=known.get(row['url'])
        if previous and (_score(previous)>=_score(row) or previous.get('manual')):
            continue
        known[row['url']]=row
        selected.append(row)
        job.views[row['previewId']]=view
    regular=[row for row in regular if known[row['url']] is row]
    rows=sorted(selected,key=_score,reverse=True)+regular
    live={row.get('previewId') for row in rows}
    job.views={k:v for k,v in job.views.items() if k in live}
    job.set(pages=rows)


def _retrieve(url):
    return public_get(url,SIZE)


def run(job,opts,index_path):
    import sled
    mode,targets=_options(opts)
    save=opts.get('save',False)
    start=time.monotonic()
    index=Index(index_path)
    metrics=[dict(name=PROVIDERS.get(source,source),found=0,checked=0,matched=0,failed=0,
                  saved=0,saveErrors=0,error='',ms=0) for source,_ in targets]
    stop=job.cancel_direct
    groups=[[] for _ in targets]
    per=min(12,MAX_NETWORK//len(targets))
    def progress(stage):
        job.set(stage=stage,directStats=[m.copy() for m in metrics],directMode=mode)
    progress('Читаю коллекцию' if mode=='local' else 'Получаю публикации')
    pool=ThreadPoolExecutor(max_workers=4,thread_name_prefix='direct')
    results={}
    timeout=False
    def finished(pending,deadline):
        nonlocal timeout
        while pending and not stop.is_set():
            if time.monotonic()>deadline:
                timeout=True
                return
            done,_=wait(pending,timeout=.18,return_when=FIRST_COMPLETED)
            for f in done:
                yield f,pending.pop(f)
    try:
        requests={}
        for i,(source,value) in enumerate(targets):
            f=(pool.submit(index.find,job.jpg,per,job.data['photo']['sha']) if mode=='local' else
               pool.submit(_collect,mode,source,value,per))
            requests[f]=i
        for future,i in finished(requests,start+19):
            stat=metrics[i]
            stat['ms']=round((time.monotonic()-start)*1000)
            try:
                groups[i]=future.result()
                stat['found']=len(groups[i])
            except Exception:
                stat['error']='Не удалось прочитать коллекцию' if mode=='local' else 'Источник недоступен или формат не поддерживается'
            progress('Получаю публикации')
        for i in requests.values():
            metrics[i]['error']='Прервано' if stop.is_set() else 'Истекло время ожидания'
        if not stop.is_set():
            # Round-robin across providers. One in-memory transfer per unique image.
            media={}
            jobs={}
            for n in range(max(map(len,groups),default=0)):
                for i,group in enumerate(groups):
                    if n>=len(group):
                        continue
                    row,cached=group[n]
                    if cached is None:
                        url=row['thumb']
                        if url not in media:
                            media[url]=pool.submit(_retrieve,url)
                        future=media[url]
                    else:
                        future=pool.submit(bytes,cached)
                    jobs.setdefault(future,[]).append((i,row))
            total=sum(map(len,groups))
            count=0
            progress(f'Сверяю изображения · 0 из {total}')
            for f,items in finished(jobs,start+58):
                for i,row in items:
                    if stop.is_set():
                        break
                    stat=metrics[i]
                    try:
                        raw=f.result()
                        pair=_evaluate(job,row,raw)
                        if not pair:
                            raise ValueError()
                    except Exception:
                        stat['failed']+=1
                    else:
                        item,view=pair
                        stat['checked']+=1
                        stat['matched']+=int(_score(item)>=2)
                        if save and not stop.is_set():
                            try:
                                saved=index.add(dict(item,thumb=row['thumb']),raw)
                                stat['saved']+=int(bool(saved))
                                stat['saveErrors']+=int(not saved)
                            except Exception:
                                stat['saveErrors']+=1
                        previous=results.get(item['url'])
                        if previous is None or _score(item)>_score(previous[0]):
                            results[item['url']]=(item,view)
                    count+=1
                    progress(f'Сверяю изображения · {count} из {total}')
            if timeout:
                for items in jobs.values():
                    for i,_ in items:
                        metrics[i]['failed']+=1
    finally:
        pool.shutdown(wait=False,cancel_futures=True)
    with sled.LOCK:
        for url,pair in results.items():
            old=job.direct_rows.get(url)
            if old and pair[0].get('localIndex') and not old[0].get('localIndex'):
                continue
            job.direct_rows[url]=pair
        # Keep recent ties first. Preserve exact matches before weaker candidates.
        ordered=sorted(reversed(list(job.direct_rows.items())),key=lambda x:_score(x[1][0]),reverse=True)[:MAX_ROWS]
        job.direct_rows=dict(reversed(ordered))
        if results:
            merge(job)
            job.set(ai='',model='')
        job.set(directStats=metrics,directMode=mode,directElapsed=round(time.monotonic()-start,1),
                stage='Остановлено' if stop.is_set() else 'Частичная проверка' if timeout else 'Прямой поиск завершён')
