"""Offline review copy. Keep the public fields explicit and never embed active content."""
from base64 import b64decode
from copy import deepcopy
from html import escape
from datetime import datetime,timezone
from sources import valid

PAGE_FIELDS = ('title','domain','url','date','dateSource','platform','engine','manual',
               'status','compared','pageStatus','checkedUTC','previewSHA256','pageSHA256',
               'alignment','initialStatus','direct','localIndex','originEngine','indexedUTC','assetDate')
COPY_FIELDS = ('sha','status','alignment','initialStatus')
PHOTO_FIELDS = ('size','fmt','bytes','sha','phash')
CSS = """
*{box-sizing:border-box}
body{margin:0;background:#f3f5f2;color:#162624;font:16px/1.56 'Segoe UI',sans-serif}
main{max-width:1040px;margin:auto;padding:38px 5% 60px}
header{display:flex;justify-content:space-between;align-items:center;gap:10px;flex-wrap:wrap;border-bottom:2px solid #164237;padding-bottom:16px}
header b{font-size:26px;letter-spacing:-1px}
small,time,code{font:13px/1.6 Consolas,monospace;letter-spacing:.02em;color:#49635d}
h1,h2,h3{line-height:1.16;letter-spacing:-.035em;margin:0 0 15px}
h1{font-size:clamp(29px,4vw,45px);margin:25px 0 20px}
h2{margin:35px 0 14px;font-size:26px}
h3{font-size:20px;margin:8px 0}
a{color:#14644d;text-underline-offset:3px}
p{margin:8px 0 12px}
section,article,aside{background:white;border:1px solid #d4ded8;border-radius:16px;padding:22px;margin:13px 0}
aside{background:#e0f2da;border:0}
article,figure{break-inside:avoid}
.row{display:grid;grid-template-columns:repeat(auto-fit,minmax(min(280px,100%),1fr));gap:20px;align-items:center}
img{display:block;width:100%;max-height:440px;object-fit:contain;background:#142425;border-radius:10px}
figure{margin:0}figcaption{color:#426159;font-size:14px;margin-top:7px}
code{display:block;margin:6px 0}
main *{overflow-wrap:anywhere;min-width:0}
.note{white-space:pre-wrap}
.switch{display:flex;align-items:center;flex-wrap:wrap;gap:6px;margin:15px 0 20px;position:relative}
.switch input{position:absolute;opacity:0;width:1px;height:1px}
.switch label{padding:8px 13px;font-size:14px;cursor:pointer;background:#e8efeb;border-radius:9px}
.switch input:checked+label{background:#164237;color:white}
.switch input:focus-visible+label{outline:3px solid #bb7c17;outline-offset:2px}
.switch figure{display:none;width:100%;order:5;margin-top:5px}
.switch input:checked+label+figure{display:block}
.switch figure img{max-height:70vh}
@media print{.switch input,.switch label{display:none}.switch figure{display:block;width:48%}}
time{display:inline-block;min-width:105px}
footer{margin-top:32px;border-top:1px solid #ccd6d1;padding-top:18px;font-size:14px;color:#465f57}
@media print{body{background:white}main{padding:0}section,article,aside{padding:12px}a:after{content:' ' attr(href);font-size:11px;color:#293836}}
"""


def fields(row,names):
    return {k:row[k] for k in names if k in row}


def snapshot(job,full,note):
    """Called with job lock held. Image values are immutable strings or bytes."""
    photo=job.data['photo']
    images={'original':job.jpg}
    history=job.chronology()
    if not full:
        history.pop('captured',None)
    result=dict(format='sled-archive/1',started=job.data['started'],
                exported=datetime.now(timezone.utc).isoformat(timespec='seconds'),
                note=note,full=full,history=history,photo=photo if full else fields(photo,PHOTO_FIELDS),
                pages=[],comparisons=[])
    if job.data.get('directStats'):
        result['directStats']=job.data['directStats']
    if full:
        result.update(fields(job.data,('ai','model','ocr')))
    for kind,prefix,allowed,cache,identifier in [
            ('pages','post',PAGE_FIELDS,job.views,'previewId'),
            ('comparisons','copy',COPY_FIELDS,job.copies,'sha')]:
        for i,row in enumerate(job.data[kind],1):
            item=fields(row,allowed+(('description','name') if full else ()))
            uid=row.get(identifier)
            base=f'{prefix}-{i:02d}'
            if uid in cache:
                images[base]=cache[uid]
                item['image']=base
                if uid in job.maps:
                    images[base+'-aligned'],images[base+'-map']=job.maps[uid]
                    item['aligned']=base+'-aligned'
                    item['map']=base+'-map'
            result[kind].append(item)
    return deepcopy(result),images


def html_report(r):
    def e(value):
        return escape(str(value or ''),quote=True)
    def link(row,title):
        url=row.get('url','')
        return (f'<a rel="noreferrer noopener" href="{e(url)}">{e(title)}</a>'
                if valid(url) else e(title))
    def fig(key,label):
        return f'<figure><img src="images/{e(key)}.jpg" alt="{e(label)}"><figcaption>{e(label)}</figcaption></figure>'
    p,h=r['photo'],r['history']
    head=f"""<!doctype html><html lang="ru"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<meta name="referrer" content="no-referrer">
<meta http-equiv="Content-Security-Policy" content="default-src 'none'; img-src 'self'; style-src 'unsafe-inline'; base-uri 'none'; form-action 'none'">
<title>След · Проверка фотографии</title><style>{CSS}</style></head><body><main>
<header><b>След</b><small>ОТЧЁТ &nbsp; / &nbsp; {e(p['sha'][:12])}</small><small>{e(r['exported'])}</small></header>
<h1>Проверка фотографии</h1>
<section class="row">{fig('original','Копия для просмотра без исходных тегов')}
<div><small>ИСХОДНЫЙ ФАЙЛ</small><h3>{e(p.get('fmt'))} · {e(' × '.join(map(str,p['size'])))}</h3>
<p>Публикаций и страниц — {len(r['pages'])}<br>Локальных сравнений — {len(r['comparisons'])}</p>
<small>SHA-256 ОРИГИНАЛА</small><code>{e(p['sha'])}</code></div></section>"""
    out=[head]
    if r['note']:
        out.append('<aside><small>ЗАМЕТКА АВТОРА ОТЧЁТА</small><p class="note">'+e(r['note'])+'</p></aside>')
    if r['pages'] or h.get('claimed'):
        out.append('<h2>Хронология</h2><section>')
        if h.get('claimed'):
            out.append('<small>ПРОВЕРЯЕМАЯ ДАТА · '+e(h['claimed'])+'</small>')
        out.append('<h3>'+e(h['title'])+'</h3><p>'+e(h['summary'])+'</p>')
        for ev in h['events']:
            ref=ev['ref']
            out.append('<p><time>'+e(ev['date'])+'</time>'+link(r['pages'][ref-1],f"[{ref}] {ev['site']}")+'</p>')
        out.extend('<p>'+e(w)+'</p>' for w in h['warnings'])
        out.append('<p>'+e(h['caution'])+'</p></section>')
    for kind,title in [('comparisons','Сверка версий'),('pages','Источники')]:
        if not r[kind]:
            continue
        out.append('<h2>'+title+'</h2>')
        for i,row in enumerate(r[kind],1):
            caption=(link(row,row.get('title') or row.get('domain')) if kind=='pages'
                     else e(row.get('name') or 'Локальная копия'))
            out.append(f'<article><h3>[{i}] {caption}</h3>')
            out.append('<small>'+e(' · '.join(str(row[k]) for k in ('date','dateSource','engine','originEngine','compared') if row.get(k)))+'</small>')
            if row.get('localIndex'):
                out.append('<p>Из локальной коллекции. Сайт не запрашивался повторно.</p>')
            out.append('<p>'+e(row.get('status'))+' '+e(row.get('pageStatus'))+'</p>')
            if row.get('compared')=='Миниатюра поиска':
                out.append('<p>Связь миниатюры с самой публикацией не проверена.</p>')
            if 'map' in row:
                base=row['image']
                out.append('<div class="switch" role="radiogroup" aria-label="Сравнение изображений">')
                for j,(key,label,legend) in enumerate([
                    ('original','Оригинал','Исходный кадр для сравнения'),
                    (base,'Копия','Проверяемая версия до совмещения'),
                    (row['aligned'],'Совмещение','Копия в масштабе оригинала. За пределами общей области кадр затемнён.'),
                    (row['map'],'Карта различий','Цветом выделены заметные отличия в общей области. Переключайте слои стрелками клавиатуры.')]):
                    field=f'{base}-{j}'
                    checked=' checked' if j==3 else ''
                    out.append(f'<input type="radio" id="{field}" name="{base}"{checked}><label for="{field}">{label}</label>'+fig(key,legend))
                out.append('</div>')
            elif 'image' in row:
                out.append(fig(row['image'],'Сравниваемое изображение'))
            if m:=row.get('alignment'):
                out.append(f"<p>Перекрытие оригинала — {e(str(m['coverage']))}%. Отличия в общей области — {e(str(m['changed']))}%. Общих точек — {e(m['inliers'])}.</p>")
                if m['coverage']<30 or m['changed']>35 or m['inliers']<20:
                    out.append('<p>Для подтверждения сходства по геометрии этих данных недостаточно. Сверьте детали вручную.</p>')
            for key,label in [('checkedUTC','Проверено'),('sha','SHA-256 копии'),('pageSHA256','SHA-256 страницы'),('previewSHA256','SHA-256 превью')]:
                if row.get(key):
                    out.append('<code>'+label+' · '+e(row[key])+'</code>')
            out.append('</article>')
    for field,label in [('ocr','Распознанный текст'),('ai','Выводы ИИ · требуют проверки')]:
        if r.get(field):
            out.append('<h2>'+label+'</h2><section class="note">'+e(r[field])+'</section>')
    out.append('<footer>Изображения уменьшены. Различия могут быть вызваны обработкой цвета и сжатием. Карта не доказывает монтаж. Контрольные суммы служат для сверки содержимого и не удостоверяют автора или время съёмки. Структурированные данные сохранены в report.json.</footer></main></body></html>')
    return ''.join(out)


def pack(report,images):
    import dossier
    prepared={key:value if isinstance(value,bytes) else b64decode(value.split(',',1)[1],validate=True)
              for key,value in images.items()}
    return dossier.build(report,prepared,html_report(report))
