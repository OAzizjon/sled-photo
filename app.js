'use strict'
const $=s=>document.querySelector(s), main=$('#main')
const token=location.hash.slice(1)||sessionStorage.getItem('token')
sessionStorage.setItem('token',token)
history.replaceState(null,'','/')
let state={}, job, tab='summary', preview='', comparison='', action='upload', timer, stamp='', notice, waiting=false
let masking=false, masks=[], pendingMask=false
let copies=new Map(), views={}, selected='', comparing=false
const linkedEvidence=x=>!x.pageStatus&&['Превью страницы','SHA-1 файла'].includes(x.compared)
const match=x=>/^(Похожая|Идентичный|Возможно|Совпадает SHA)/.test(x.status)
const esc=v=>String(v??'').replace(/[&<>"']/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]))
const link=(url,text,cls='')=>'<a target="_blank" rel="noopener noreferrer" class="'+cls+'" href="'+esc(url)+'">'+esc(text)+'</a>'
function toast(text){
  clearTimeout(notice)
  $('#toast').textContent=text
  $('#toast').hidden=false
  notice=setTimeout(()=>$('#toast').hidden=true,4400)
}
async function api(path,body='',name=''){
  const r=await fetch('/'+path,{method:'POST',body,headers:{'X-Sled':token,'X-Job':job?.id||'','X-Name':encodeURIComponent(name)}})
  if(r.ok && path==='dossier')return r.blob()
  if(r.ok && path==='image') return URL.createObjectURL(await r.blob())
  if(!r.ok && r.status===403) throw Error('Сессия недоступна. Откройте приложение ещё раз.')
  const data=await r.json()
  if(!r.ok) throw Error(data.error||'Ошибка обработки')
  return data
}
const paths={
history:'M3 11a9 9 0 1 1 2.4 7M3 5v6h6m3-4v5l3 2',
open:'M4 7V5a2 2 0 0 1 2-2h3m6 0h3a2 2 0 0 1 2 2v2m0 10v2a2 2 0 0 1-2 2h-3M9 21H6a2 2 0 0 1-2-2v-2M8 12l4-4 4 4m-4-4v9',
link:'M10 13a5 5 0 0 0 7 .5l3-3a5 5 0 0 0-7-7l-2 2M14 11a5 5 0 0 0-7-.5l-3 3a5 5 0 0 0 7 7l2-2',
compare:'M12 2v20M9 5H4a2 2 0 0 0-2 2v10a2 2 0 0 0 2 2h5m6 0h5a2 2 0 0 0 2-2V7a2 2 0 0 0-2-2h-5',
arrow:'M5 12h14m-6-6 6 6-6 6',
crop:'M6 2v14a2 2 0 0 0 2 2h14M2 6h14a2 2 0 0 1 2 2v14',
globe:'M22 12A10 10 0 1 1 2 12a10 10 0 1 1 20 0M2 12h20M12 2c-5 4-5 16 0 20 5-4 5-16 0-20Z',
spark:'M10 4Q9 12 2 13q7 1 8 9 1-8 8-9-7-1-8-9ZM18 2v6m-3-3h6',
lock:'M7 10V7a5 5 0 0 1 10 0v3M5 10h14v11H5ZM12 14v3',
more:'M7 17 17 7M7 7h10v10',
scope:'M3 8V3h5m8 0h5v5m0 8v5h-5m-8 0H3v-5M7 12a5 5 0 1 0 10 0 5 5 0 1 0-10 0ZM3 12h2m14 0h2'
}
function icon(k,n=19){return '<svg aria-hidden="true" width="'+n+'" height="'+n+'" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.75" stroke-linejoin="round" stroke-linecap="round"><path d="'+paths[k]+'"/></svg>'}
let quickKeys=null,quickTimer,quickSeq=0
function screenHint(){
 const key=quickKeys?.S?.shortcut
 return key?'Выделить на экране &nbsp; '+key.split('+').map(x=>'<kbd>'+esc(x)+'</kbd>').join(' + '):'Настроить выделение экрана'
}
function showKeys({keys,pending,running}){
 quickKeys=keys
 const n=['S','F'].filter(k=>keys?.[k]?.shortcut).length
 const extra=['S','F'].filter(k=>keys?.[k]?.shortcut?.includes('Shift')).length
 const text=pending?'Завершите настройку в окне Windows.':
  n===2?(extra===2?'Оба сочетания заняты. Используйте варианты с Shift.':extra?'Одно из сочетаний занято. Используйте вариант с Shift.':'Обе команды зарегистрированы. Окно «Следа» можно закрыть.'):
  n===1?'Доступна одна команда. Для второй используйте меню значка рядом с часами.':
  running?'Нет подтверждения от Windows. Повторите настройку.':
  'Включите значок рядом с часами, чтобы пользоваться сочетаниями из других программ. Команды будут доступны при входе в Windows.'
 $('#quick').dataset.state=pending?'wait':n===2?'on':'off'
 $('#quick').title='Горячие клавиши · '+text
 $('#keyInfo').textContent=text
 for(const k of ['S','F']){
  const item=keys?.[k]
  $('#key'+k).textContent=item?.shortcut?.split('+').join(' + ')||
    ({1409:'Занято',32767:'Не удалось проверить'}[item?.fallback_error||item?.error]||(item?'Ошибка '+(item.fallback_error||item.error):'Не подтверждено'))
 }
 $('#setupKeys').disabled=pending
 $('#setupKeys').textContent=pending?'Идёт настройка…':running?'Изменить настройки':'Включить в Windows'
 const hint=$('.screenHint')
 if(hint)hint.innerHTML=screenHint()
}
async function refreshKeys(setup=false){
 clearTimeout(quickTimer)
 const seq=++quickSeq
 if(setup)$('#setupKeys').disabled=true
 try{
  const data=await api(setup?'quick-setup':'quick-status')
  if(seq!==quickSeq)return
  showKeys(data)
  if(data.pending)quickTimer=setTimeout(()=>refreshKeys(),900)
 }catch(e){
  if(seq!==quickSeq)return
  showKeys({keys:null,pending:false,running:false})
  $('#quick').title=$('#keyInfo').textContent='Не удалось проверить сочетания. Откройте Hotkeys.cmd в папке программы.'
  $('#setupKeys').disabled=false
 }
}
function home(){
 const net=state.online, ai=net&&state.key&&state.autoAI
 return `<div class="home">
 <div class="intro">
 <div class="micro"><i></i> ПРОВЕРКА ИЗОБРАЖЕНИЙ</div>
 <h1>История кадра<span>.</span></h1>
 <p>Найдите публикации, сверьте даты и посмотрите, что изменилось в копиях.</p>
 <div class="drop" data-act="upload">
 <div class="dropmark">${icon('open',32)}</div>
 <div class="dropcopy"><b>Перетащите фото сюда</b><small>или вставьте из буфера &nbsp;<kbd>Ctrl</kbd> + <kbd>V</kbd></small></div>
 <div class="pick"><button class="primary" data-act="upload">Выбрать фото ${icon('arrow')}</button>
 <button data-act="link">${icon('link')} По ссылке</button></div>
 <div class="limits">JPG, PNG, HEIC, WEBP и другие &nbsp;·&nbsp; до 48 МБ</div></div>
 <div class="safeActions"><button data-act="protect" class="protect">${icon('lock',16)} Скрыть детали</button>
 <button class="screenHint" data-act="help">${screenHint()}</button></div></div>
 <button class="sample" data-act="sample" aria-label="Показать пример без отправки в сеть">
 <img src="/demo.png" alt="Красный дом у фьорда">
 <div class="framecap"><span>ПРИМЕР · БЕЗ СЕТИ</span>${icon('scope',23)}</div>
 <div class="focus"><span></span></div>
 <div class="democap"><div><small>СНИМОК ИИ &nbsp;/&nbsp; СВЕРКА КОПИЙ</small><strong>Что изменилось в кадре?</strong>
 <span>Показать пример ${icon('arrow',17)}</span></div></div>
 </button></div>
 <div class="strip">
 <div class="optrow"><button class="opt" data-act="network" ${state.localWindow?'disabled':''} role="switch" aria-checked="${net}">${icon('globe',23)}<span>Поиск в интернете<small>${state.localWindow?'В этом окне автопоиск отключён':'Яндекс, Lens и Commons'}</small></span><b></b></button>
 <button class="opt" data-act="${state.key?'autoAI':'settings'}" role="switch" aria-checked="${!!ai}" ${net?'':'disabled'}>${icon('spark',23)}<span>Анализ с ИИ<small>${!state.key?'Подключить OpenRouter':'OpenRouter · бесплатно'}</small></span><b></b></button></div>
 <div class="privacy">${icon('lock',15)} ${net?'Поисковики получат JPEG без EXIF, Commons — SHA-1.'+(ai?' ИИ получит кадр, текст и выбранные данные.':''):'Анализ на компьютере. Для фото по ссылке загружается оригинал.'}</div></div>`
}
function stats(p){
 let same=job.pages.filter(x=>linkedEvidence(x)&&/^(Идентичный|Совпадает SHA)/.test(x.status)).length
 let likely=job.pages.filter(x=>linkedEvidence(x)&&/^(Похожая|Возможно)/.test(x.status)).length
 const num=(k,v,t)=>'<button data-act="'+k+'"><strong>'+v+'</strong><small>'+t+'</small></button>'
 return '<div class="nums">'+num('sources',job.online||job.pages.length?job.pages.length:'—','Страницы')+num('sources',job.online||job.pages.length?same:'—','По хешу')+num('sources',job.online||job.pages.length?likely:'—','Похожи')+num('meta',Object.keys(p.meta).length,'Теги')+'</div>'+
 (!job.online?'<div class="cta"><span>Снимок проверен локально</span><button data-act="search" '+(job.busy?'disabled':'')+'>Поиск в сети '+icon('arrow',16)+'</button></div>':'')
}
function aiText(text){
 return esc(text).replace(/\[(\d+)\]/g,(a,b)=>job.pages[Number(b)-1]?link(job.pages[Number(b)-1].url,a):a)
}
function lensControls(){
 return '<div class="pairActions"><button data-act="crop">'+icon('crop',16)+' Искать фрагмент</button><button data-act="download" title="Скачать копию без EXIF">JPEG ↓</button></div><button class="protect" data-act="mask">'+icon('lock',15)+' Закрыть детали на копии</button>'
}

function pair(label,value){
  return '<div class="pair"><span>'+esc(label)+'</span><strong>'+esc(value)+'</strong></div>'
}
function photoCard(p){
  const size=(p.bytes>1048576?(p.bytes/1048576).toFixed(1)+' МБ':Math.ceil(p.bytes/1024)+' КБ')
  return `<aside class="card shot"><button data-act="zoom" class="preview" title="Увеличить"><img src="${preview}" alt="Выбранное фото"><span>⤢</span></button>
  <div class="color">${p.palette.map(c=>'<span style="background:'+c+'" title="'+c+'"></span>').join('')}</div>
  <div class="facts"><h3>${esc(p.name)}</h3><p>${p.fmt} &nbsp; · &nbsp; ${p.size.join(' × ')} &nbsp; · &nbsp; ${size}</p>
  <div class="hash">pHash &nbsp; ${esc(p.phash)}</div>
  <button class="full" data-act="compare" ${job.busy?'disabled':''}>${icon("compare",17)} Сравнить копии</button>
  ${comparison?'<div class="note">'+esc(comparison)+'</div>':''}
  ${lensControls()}</div></aside>`
}
function overview(p){
 const field=k=>Object.entries(p.meta).find(([key])=>key.endsWith(' · '+k))?.[1]
 const camera=[field('Make'),field('Model')].filter(Boolean).join(' ')
 const date=field('DateTimeOriginal'), gps=p.gps, matches=job.pages.filter(x=>/^(Похожая|Идентичный|Возможно|Совпадает SHA)/.test(x.status))
 return `${dateSummary()}<section class="card"><h2>Что известно о снимке</h2>
 ${pair('Камера',camera||'Не указана')}${pair('Дата съёмки',date||'Нет в EXIF')}
 ${pair('Программа',field('Software')||'Не указана')}
 ${gps?'<div class="pair"><span>Координаты GPS</span>'+link('https://www.openstreetmap.org/?mlat='+gps[0]+'&mlon='+gps[1]+'#map=15/'+gps.join('/'),gps.join(', ')+' ↗')+'</div>':pair('Координаты GPS','Нет полных данных')}
 ${pair('Похожие картинки, включая миниатюры',job.pages.some(x=>x.compared)?matches.length+' из '+job.pages.filter(x=>x.compared).length+' проверенных':(!job.online?'Поиск отключён':job.busy?'Идёт проверка':'Нет доступных превью'))}

 ${p.notes.map(n=>'<p>'+esc(n)+'</p>').join('')}
 <p>Теги можно изменить. Отсутствие EXIF само по себе ничего не говорит о подлинности.</p></section>
 <section class="card ai"><h2>✧ &nbsp;Разбор с ИИ</h2>
 ${job.ai?'<div class="prose">'+aiText(job.ai)+'</div><p>'+esc(job.model)+' · Проверьте выводы по источникам.</p>':'<p>'+esc(job.model||(job.busy?'После сбора данных здесь появится результат.':'Для разбора в OpenRouter будет отправлена копия фото с выдержками из отчёта.'))+'</p>'}
 ${!job.busy?(state.key?'<button data-act="ai">'+(job.ai?'Повторить анализ':'Отправить в OpenRouter')+'</button>':'<button data-act="settings">Подключить OpenRouter</button>'):''}</section>`
}
function resultCard(x,i){
 const img=views[x.previewId]
 const photo=img?'<button class="thumb" data-act="inspect" data-i="'+i+'" title="Сравнить с оригиналом"><img alt="Проверенное изображение" src="'+img+'"><span>'+icon('compare',15)+' Сверить</span></button>':''
 return '<article id="page-'+i+'" class="result" data-site="'+esc(x.platform)+'"><div><small>['+(i+1)+'] &nbsp; '+esc([x.manual?'Вручную':'',x.platform,x.kind,x.date,x.dateSource].filter(Boolean).join(' · '))+'</small><h3>'+link(x.url,(x.title||x.domain)+' ↗')+'</h3>'+
 (x.description?'<p>'+esc(x.description)+'</p>':'')+
 (x.pageStatus?'<div class="alert">'+esc(x.pageStatus)+'</div>':'')+
 '<strong class="'+(match(x)&&linkedEvidence(x)?'hit':'')+'">'+esc(x.status)+'</strong><p>'+esc([x.compared,x.engine].filter(Boolean).join(' · '))+'</p>'+
 alignmentLine(x)+(x.checkedUTC?'<details><summary>Данные проверки</summary><small>'+esc(x.checkedUTC)+'</small><div class="hash">SHA-256 · HTML<br>'+esc(x.pageSHA256)+'</div>'+(x.previewSHA256?'<div class="hash">SHA-256 · превью<br>'+esc(x.previewSHA256)+'</div>':'')+'</details>':'')+
 (x.compared==='Миниатюра поиска'?'<small>Связь картинки со страницей не проверена.</small>':'')+'</div>'+photo+'</article>'
}
function alignmentLine(x){
 return x.alignment?'<p class="alignmentLine">'+esc(metricText(x.alignment))+'</p>':''
}
function sources(){
 const pages=job.pages
 return `<section class="card"><div class="flex"><h2>Источники</h2><div class="push"></div>
 <button data-act="addPost" ${job.busy?'disabled':''}>＋ Добавить публикацию</button>
 <button data-act="search" ${job.busy?'disabled':''}>${job.online?'Повторить':'Искать в интернете'}</button></div>
 ${Object.entries(job.engines).map(([name,e])=>`<div class="engine"><div><b>${esc(name)}</b><p>${esc(e.message)}</p></div><div class="push"></div>${e.link?link(e.link,'Выдача ↗'):''}${name==='Wikimedia Commons'?'':'<button data-act="'+(name==='Яндекс'?'ya':'lens')+'" class="plain">Загрузить ещё раз ↗</button>'}</div>`).join('')}
 <p>Повторная загрузка отправляет в выбранный сервис JPEG без EXIF. Выдача может требовать CAPTCHA. Отсутствие результатов не доказывает уникальность снимка.</p></section>
 ${pages.length?`<section class="card"><h2>Найденные страницы</h2><p>Дата относится к странице или посту. Сравниваются яркость, контуры, отражение и кадрирование. Сходство композиции не гарантирует совпадение деталей. Превью может отличаться от фото в публикации.</p>
 <select id="filter" aria-label="Площадка"><option value="">Все площадки</option>${[...new Set(pages.map(x=>x.platform))].map(p=>'<option>'+esc(p)+'</option>').join('')}</select>
 ${pages.map(resultCard).join('')}</section>`:''}`
}
function details(p){
 return `<section class="card"><h2>Метаданные · ${Object.keys(p.meta).length}</h2>
 <p>${esc(p.reader)} · Доступные теги и свойства контейнера</p><input type="search" id="filterMeta" placeholder="Найти тег или значение">
 <div id="tags">${Object.entries(p.meta).map(([k,v])=>pair(k,v)).join('')}</div>
 <h3>SHA-256</h3><div class="hash">${p.sha}</div><h3>Визуальный отпечаток</h3><div class="hash">${p.phash}</div>
 <p>Одинаковый SHA-256 позволяет проверить совпадение файлов. Визуальный отпечаток помогает сопоставить копии после сжатия.</p></section>`
}
function textPane(){
 return `<section class="card"><h2>Текст на снимке</h2><p>Windows OCR · русская и английская версии могут различаться. Сверьте цифры и буквы с оригиналом.</p>
 <div class="prose">${esc(job.ocr||(job.busy?'Распознаю…':'Текст не найден'))}</div>
 <p>Выделите фразу для поиска по открытым страницам</p>
 <input id="phrase" type="search" placeholder="Введите или вставьте фразу">
 <div class="queries" id="targets"></div></section>`
}
function display(){
 $('#mode').innerHTML='<i></i>'+(job?.online?'Поиск в сети':job?'Без поиска':state.online?'Автопоиск':'Локально')+(job?.sentAI?' · Запрос ИИ':state.key&&state.autoAI&&state.online&&!job?' · ИИ':'')
 document.body.classList.toggle('welcome',!job)
 if(!job) return main.innerHTML=home()
 if(job.error) return main.innerHTML='<div class="wait"><p>'+esc(job.error)+'</p><button data-act="reset">Выбрать другое фото</button></div>'
 if(!job.photo) return main.innerHTML='<div class="wait"><i class="pulse"></i> Читаю файл…</div>'
 const p=job.photo
 main.innerHTML=`<div class="tools flex"><button data-act="reset" ${job.busy?'disabled':''}>＋ Новое фото</button>
 <div class="push"></div><div class="status" role="status"><i class="${job.busy?'pulse':''}"></i>${esc(job.stage)}</div>
 <button data-act="print" ${job.busy?'disabled':''}>Печать / PDF</button><button data-act="export" ${job.busy?'disabled':''}>JSON ↓</button>
 <button class="primary" data-act="archive" ${job.busy?'disabled':''}>Сохранить проверку ${icon('arrow',15)}</button></div>
 <div class="layout">${photoCard(p)}<div class="results">
 <nav>${Object.entries({summary:'Обзор',sources:'Источники '+job.pages.length,history:'Хронология',bench:'Сверка',meta:'Данные',text:'Текст'}).map(([k,v])=>'<button data-act="'+k+'" class="'+(tab===k?'active':'')+'">'+v+'</button>').join('')}</nav>
 <div id="panel">${tab==="summary"?stats(p):""}${({summary:overview,sources,history:timeline,meta:details,text:textPane,bench})[tab](p)}</div>
 </div></div>`
}
async function poll(force=false){
 clearTimeout(timer)
 if(waiting){timer=setTimeout(()=>poll(true),450);return}
 waiting=true
 try {
  const next=await api('state')
  state=next
  if(job?.id!==next.job?.id){
    $('#archiveNote').value=''
    tab='summary';comparison='';copies.clear();aligned.clear();views={};selected=''
    if(preview) URL.revokeObjectURL(preview)
    preview=''
  }
  job=next.job
  if(job?.photo&&!preview) preview=await api('image')
  const required=job?.pages.filter(x=>x.previewId).map(x=>x.previewId)||[]
  if(!required.length) views={}
  else if(required.some(id=>!views[id]))views=await api('views')
  const s=[required.join(','),job?.id,job?.stage,job?.busy,state.online,state.key,state.autoAI,job?.pages?.length,job?.comparisons?.length,job?.history?.claimed].join('|')
  if(force||stamp!==s){
   const active=document.activeElement?.id
   const saved=active&&['filterMeta','phrase','filter'].includes(active)?document.activeElement.value:null
   stamp=s
   display()
   if(pendingMask&&job&&!job.busy){
    pendingMask=false
    if(job.photo&&!job.error&&!job.online)await cropOpen(true)
   }
   if(saved!==null&&$('#'+active)){
    const el=$('#'+active);el.value=saved;el.focus();el.dispatchEvent(new Event('input',{bubbles:true}))
   }
  }
 } catch(e){toast('Связь прервана. Откройте «След» ещё раз.')}
 finally{waiting=false;timer=setTimeout(()=>poll(),job?.busy?650:20000)}
}
async function send(file,how){
 if(!file) return
 if(file.size>48*1024*1024) return toast('Размер файла превышает 48 МБ')
 try{
  const out=await api(how==='protect'?'private':how,file,file.name)
  pendingMask=how==='protect'
  if(out.result) comparison=file.name+' · '+out.result
  await poll(true)
 }catch(e){toast(e.message)}
}
function archivePrivacy(){
 $('#archivePrivacy').textContent=$('#includePrivate').checked?
 'Полный отчёт может содержать точные координаты GPS и другие личные данные. Проверьте его перед передачей.':
 'Снимки, ссылки и заметка будут видны получателю. Имена локальных файлов, исходные теги, OCR и ответ ИИ исключены.'
}
$('#includePrivate').onchange=archivePrivacy
function openArchive(){
 if(comparing)return toast('Сверка ещё идёт')
 $('#includePrivate').checked=false
 archivePrivacy()
 $('#archiveFacts').textContent='Страниц · '+job.pages.length+'    /    Копий · '+job.comparisons.length+'\nВ архив войдут превью и до пяти последних открытых карт различий.'
 $('#archiveMessage').textContent=''
 $('#archive').showModal()
}
function receipt(target,good,text,hash){
 target.innerHTML='<div class="finding '+(good?'':'earlier')+'"><b>'+esc(text)+'</b><small>SHA-256 архива</small><code>'+esc(hash)+'</code></div>'
}
async function makeArchive(){
 const button=$('[data-act=makeArchive]'), target=$('#archiveMessage')
 button.disabled=true
 target.textContent='Собираю отчёт…'
 try{
  const blob=await api('dossier',JSON.stringify({note:$('#archiveNote').value,full:$('#includePrivate').checked}))
  const hash=Array.from(new Uint8Array(await crypto.subtle.digest('SHA-256',await blob.arrayBuffer())),b=>b.toString(16).padStart(2,'0')).join('')
  const url=URL.createObjectURL(blob)
  download(url,'sled-'+hash.slice(0,12)+'.zip')
  setTimeout(()=>URL.revokeObjectURL(url),30000)
  receipt(target,true,'Архив готов. Передайте этот код отдельно.',hash)
 }catch(err){target.textContent=err.message}
 finally{button.disabled=false}
}
function verifyReceipt(data,expected){
 const digest=expected.trim().toLowerCase()
 if(digest&&!/^[a-f0-9]{64}$/.test(digest))return [false,'Нужны 64 символа SHA-256 от отправителя.']
 if(!data.valid)return [false,'Архив повреждён или имеет другой формат.']
 if(digest&&digest!==data.sha)return [false,'SHA-256 отличается от указанного. Это другая версия файла.']
 return [true,digest?'Совпадают и SHA-256, и содержимое.':'Внутренние суммы совпадают. Внешний код не указан.']
}
let archiveCheck=null
function renderVerification(){
 if(archiveCheck)receipt($('#checkResult'),...verifyReceipt(archiveCheck,$('#knownDigest').value),archiveCheck.sha)
}
$('#knownDigest').oninput=renderVerification
$('#checkArchive').onclose=()=>{archiveCheck=null;$('#archiveFile').value=''}
$('#archiveFile').onchange=async e=>{
 const file=e.target.files[0]
 if(!file)return
 const result=$('#checkResult'),button=$('[data-act=chooseArchive]')
 archiveCheck=null
 if(file.size>48*1024*1024){result.textContent='Лимит архива — 48 МБ';return}
 button.disabled=true
 result.textContent='Сверяю содержимое…'
 try{
  const data=await api('verify-archive',file)
  if($('#checkArchive').open&&$('#archiveFile').files[0]===file){archiveCheck=data;renderVerification()}
 }catch(err){result.textContent=err.message}
 finally{button.disabled=false}
}
function download(url,name){
 const a=document.createElement('a')
 a.href=url;a.download=name;a.click()
}
async function webSearch(ya,blob=null){
 const data=blob||await (await fetch(preview)).blob()
 const form=document.createElement('form'), file=document.createElement('input')
 form.method='post';form.enctype='multipart/form-data';form.target='_blank';form.rel='noopener noreferrer'
 form.action=ya?'https://yandex.com/images/search?rpt=imageview&cbir_page=sites':'https://lens.google.com/v3/upload'
 file.type='file';file.name=ya?'upfile':'encoded_image'
 const dt=new DataTransfer()
 dt.items.add(new File([data],'image.jpg',{type:'image/jpeg'}))
 file.files=dt.files
 form.hidden=true;form.append(file);document.body.append(form);form.submit();form.remove()
}
document.addEventListener('click',async e=>{
 const act=e.target.closest('[data-act]')?.dataset.act
 if(!act) return
 try{
  if(['summary','meta','sources','text','bench','history'].includes(act)){tab=act;display();if(innerWidth<800)$('#panel').scrollIntoView({block:'start'})}
  if(comparing&&['reset','upload','compare','search','ai'].includes(act))return toast('Сверка ещё идёт')
  if(act==='network'||act==='autoAI'){
   await api('prefs',JSON.stringify({online:act==='network'?!state.online:state.online,autoAI:act==='autoAI'?!state.autoAI:state.autoAI}))
   await poll(true)
  }
  if(act==='help'){$('#help').showModal();await refreshKeys()}
  if(act==='setupKeys')await refreshKeys(true)
  if(act==='link'){$('#addressError').textContent='';$('#address').showModal()}
  if(act==='sample')await runDemo()
  if(act==='addPost'){$('#postError').textContent='';$('#post').showModal()}
  if(act==='align')await alignView(e.target.closest('.viewer'))
  if(act==='layer'||act==='heat')setLayer(e.target.closest('.viewer'),act==='heat')
  if(act==='mask'&&job.busy)return toast('Дождитесь завершения анализа')
  if(act==='crop'||act==='mask')await cropOpen(act==='mask')
  if(act==='undo'){masks.pop();paint()}
  if(act==='useMask'||act==='saveMask')await useMask(act==='saveMask')
  if(act==='restore')restoreBox()
  if(act==='cutYa'||act==='cutLens')await cutSearch(act==='cutYa')
  if(act==='settings'){
   $('#online').disabled=!!state.localWindow
   $('#autoAI').checked=state.autoAI;$('#online').checked=state.online;$('#api').value='';$('#forget').checked=false
   $('#forgetLabel').hidden=!state.key
   $('#prefError').textContent=''
   $('#keyinfo').textContent=state.key?'Ключ подключён. Оставьте поле пустым, чтобы сохранить его.':'Вставьте свой ключ OpenRouter. Поиск работает и без ключа.'
   $('#settings').showModal()
  }
  if(act==='close') e.target.closest('dialog').close()
  if(act==='zoom'){$('#zoom img').src=preview;$('#zoom').showModal()}
  if(['upload','compare','protect'].includes(act)){action=act;$('#open').multiple=act==='compare';$('#open').value='';$('#open').click()}
  if(['ai','search','reset'].includes(act)){await api(act);await poll(true)}
  if(act==='print') printReport()
  if(act==='archive')openArchive()
  if(act==='makeArchive')await makeArchive()
  if(act==='verify'){$('#checkResult').textContent='';$('#knownDigest').value='';$('#checkArchive').showModal()}
  if(act==='chooseArchive'){$('#archiveFile').value='';$('#archiveFile').click()}
  if(act==='inspect'){
   const i=Number(e.target.closest('button').dataset.i),x=job.pages[i]
   $('#evidenceBody').innerHTML='<p>'+esc([x.domain,x.compared,x.status].join(' · '))+'</p>'+curtain(views[x.previewId],x.previewId)
   $('#evidence').showModal()
  }
  if(act==='choose'){
   selected=e.target.closest('button').dataset.sha
   const row=job.comparisons.find(x=>x.sha===selected)
   comparison=row.name+' · '+row.status
   display()
   $('#panel').scrollIntoView({block:'start'})
  }
  if(act==='diff'){
   const parent=e.target.closest('.viewer'),on=parent.querySelector('.duo').classList.toggle('diff')
   e.target.textContent=on?'Вернуть шторку':'Показать разницу'
   parent.querySelector('input').disabled=on
  }
  if(act==='download') download(preview,'sled-clean.jpg')
  if(act==='export'){
   const blob=new Blob([JSON.stringify({...job,engines:Object.fromEntries(Object.entries(job.engines).map(([name,v])=>[name,v.message]))},null,2)],{type:'application/json'})
   const url=URL.createObjectURL(blob)
   download(url,'sled-'+job.photo.sha.slice(0,10)+'.json')
   setTimeout(()=>URL.revokeObjectURL(url),10000)
   toast('Отчёт содержит все прочитанные теги, включая GPS при наличии.')
  }
  if(['ya','lens'].includes(act)) await webSearch(act==='ya')
 }catch(e){toast(e.message)}
})
$('#options').onsubmit=async e=>{
 e.preventDefault()
 try{
  await api('prefs',JSON.stringify({autoAI:$('#autoAI').checked,online:$('#online').checked,key:$('#api').value,forget:$('#forget').checked}))
  $('#settings').close()
  await poll(true)
  toast('Настройки сохранены. Авторежим применяется к следующему снимку.')
 }catch(err){$('#prefError').textContent=err.message}
}
$('#settings').onclose=()=>$('#api').value=''
$('#open').onchange=e=>receive([...e.target.files],action)
async function receive(files,how=tab==='bench'?'compare':'upload'){
 if(!files.length)return
 if(job?.busy||comparing)return toast('Дождитесь завершения проверки')
 if(how!=='compare')return files.length===1?send(files[0],how):toast('Откройте одно основное фото, затем выберите копии на вкладке «Сверка»')
 if(files.length>30)return toast('Выберите не больше 30 файлов')
 const id=job?.id
 comparing=true
 try{
  for(const [index,file] of files.entries()){
   if(job?.id!==id)break
   try {
    if(file.size>48*1024*1024)throw Error('Лимит 48 МБ')
    if(files.length>1)toast('Сверяю '+(index+1)+' из '+files.length)
    const r=await api('compare',file,file.name)
    selected=r.sha
    copies.delete(selected)
    if(r.view)copies.set(selected,r.view)
    if(copies.size>30)copies.delete(copies.keys().next().value)
    comparison=file.name+' · '+r.result
    tab='bench'
   } catch(err){toast(file.name+' · '+err.message)}
  }
  await poll(true)
  if(files.length>1)toast('Сверка завершена')
 }finally{comparing=false}
}
document.addEventListener('input',e=>{
 const value=e.target.value
 if(e.target.classList.contains('split'))e.target.closest('.viewer').querySelector('.duo').style.setProperty('--cut',value+'%')
 if(e.target.id==='filterMeta') document.querySelectorAll('#tags .pair').forEach(el=>el.hidden=!el.textContent.toLowerCase().includes(value.toLowerCase()))
 if(e.target.id==='filter') document.querySelectorAll('article[data-site]').forEach(el=>el.hidden=value&&el.dataset.site!==value)
 if(e.target.id==='phrase'){
  const sites={'Все сайты':'','VK':'vk.com','Telegram':'t.me','X':'x.com','Reddit':'reddit.com','Pinterest':'pinterest.com','Instagram':'instagram.com','TikTok':'tiktok.com','YouTube':'youtube.com'}
  $('#targets').innerHTML=value.trim()?Object.entries(sites).map(([k,v])=>link('https://www.google.com/search?q='+encodeURIComponent('"'+value.trim()+'"'+(v?' site:'+v:'')),k+' ↗')).join(''):''
 }
})
document.addEventListener('selectionchange',()=>{
 const selected=getSelection()
 if(selected.toString().trim()&&selected.anchorNode?.parentElement?.closest('#panel .prose')&&$('#phrase')){
  $('#phrase').value=selected.toString().trim().slice(0,250)
  $('#phrase').dispatchEvent(new Event('input',{bubbles:true}))
 }
})
function inputRoute(target){
 const act=target?.closest?.('[data-act]')?.dataset.act
 if(act==='protect'||act==='mask')return 'protect'
 if(tab==='bench'||act==='compare')return 'compare'
 return job&&!job.online?'private':'upload'
}
document.addEventListener('paste',e=>{
 if(!document.querySelector('dialog[open]')&&e.clipboardData.files[0]){
  e.preventDefault()
  receive([...e.clipboardData.files],inputRoute(e.target))
 }
})
document.ondragover=e=>{
 e.preventDefault()
 if(document.querySelector('dialog[open]'))return
 const how=inputRoute(e.target)
 main.classList.toggle('comparing',how==='compare')
 main.classList.toggle('protected',how==='protect'||how==='private')
 main.classList.add('over')
}
document.ondragleave=()=>main.classList.remove('over')
document.ondrop=e=>{
 e.preventDefault()
 main.classList.remove('over')
 if(!document.querySelector('dialog[open]'))receive([...e.dataTransfer.files],inputRoute(e.target))
}

let aligned=new Map(), demoRun=false
function metricText(m){
 return 'Перекрытие '+m.coverage+'% · Различия '+m.changed+'% · Точек '+m.inliers
}
function alignmentWarning(m){
 if(m.changed>35)return 'Совпала часть контуров, но в общей области слишком много отличий. Сходство по геометрии не подтверждено.'
 if(m.coverage<30||m.inliers<20)return 'Для вывода о сходстве недостаточно площади или общих точек. Сверьте детали вручную.'
 return ''
}
function curtain(src,id){
 const result=aligned.get(id)
 const msg=result?.reason
 const frame=result?.aligned
 const key=esc(id)
 return `<div class="viewer" data-key="${key}">
 <div class="viewActions">${frame?'<button data-act="layer" aria-pressed="true">Совмещено</button><button data-act="heat" aria-pressed="false">Карта различий</button>':
  '<button data-act="align" class="primary" '+(job.busy?'disabled':'')+'>'+icon('scope',17)+' Совместить</button><button data-act="diff">Показать разницу</button>'}</div>
 <div class="duo"><img class="original" alt="Оригинал" src="${preview}"><img class="candidate" alt="Сравниваемая копия" src="${frame||src}"></div>
 <div class="sliderRow"><small>Копия</small><input class="split" type="range" min="0" max="100" value="50" aria-label="Граница сравнения"><small>Оригинал</small></div>
 ${frame?`${alignmentWarning(result)?'<p class="alert">'+alignmentWarning(result)+'</p>':''}<div class="metrics">${[[result.coverage+'%','Площадь оригинала'],[result.changed+'%','Различия в общей части'],[result.inliers,'Общие точки']].map(([v,l])=>'<div><b>'+v+'</b><small>'+l+'</small></div>').join('')}</div>
 <p>На карте цветом отмечена заметная разница в общей области. Тёмное поле за её пределами исключено. Сжатие и освещение тоже влияют на результат.</p>`:
 '<p>'+(msg?esc(msg)+' ':'')+'До совмещения копия растянута на весь кадр. В режиме разницы отличия светлее.</p>'}
 </div>`
}
function setLayer(el,heat){
 const data=aligned.get(el.dataset.key)
 if(!data?.aligned)return
 const duo=el.querySelector('.duo')
 duo.querySelector('.candidate').src=heat?data.heatmap:data.aligned
 duo.classList.toggle('heat',heat)
 el.querySelector('.sliderRow').hidden=heat
 el.querySelector('[data-act=heat]').setAttribute('aria-pressed',String(heat))
 el.querySelector('[data-act=layer]').setAttribute('aria-pressed',String(!heat))
}
async function alignView(el,heat=true){
 const id=el.dataset.key, original=job.id
 const btn=el.querySelector('[data-act=align]')
 btn.disabled=true;btn.textContent='Совмещаю…'
 try{
  const result=await api('align',id)
  if(job?.id!==original)return
  aligned.set(id,result)
  if(aligned.size>5)aligned.delete(aligned.keys().next().value)
  const item=[...job.pages,...job.comparisons].find(x=>x.previewId===id||x.sha===id)
  if(result.aligned&&item){
    const {coverage,changed,inliers}=result
    item.alignment={coverage,changed,inliers}
  }
  const parent=el.parentNode
  if(!parent||!el.isConnected)return
  el.outerHTML=curtain(el.querySelector('.candidate').src,id)
  if(result.aligned)setLayer(parent.querySelector('.viewer'),heat)
 }catch(err){
  btn.disabled=false;btn.textContent='Совместить'
  const p=el.querySelector('p')
  p.textContent=err.message
 }
}
async function runDemo(){
 if(demoRun||job)return
 demoRun=true
 try{
  await api('sample')
  await poll(true)
  for(let i=0;i<65&&(!job||job.busy);i++){
   await new Promise(resolve=>setTimeout(resolve,350))
   if(i%4===3)await poll()
  }
  if(job?.busy||job?.photo?.name!=='Фьорд · пример ИИ.png')return
  const img=new Image()
  img.src=preview
  await img.decode()
  const c=document.createElement('canvas')
  c.width=940;c.height=630
  const g=c.getContext('2d')
  g.drawImage(img,210,135,1050,704,0,0,940,630)
  g.fillStyle='#102337';g.fillRect(50,48,300,74)
  g.fillStyle='#fff';g.font='bold 35px Segoe UI';g.fillText('ДЕМО • 2025',82,98)
  const blob=await new Promise(resolve=>c.toBlob(resolve,'image/jpeg',.86))
  if(!blob)return
  await receive([new File([blob],'Пример · кадрирование и надпись.jpg')],'compare')
  const el=$('.viewer')
  if(el)await alignView(el)
 }finally{demoRun=false}
}
function bench(p){
 const items=job.comparisons||[], img=copies.get(selected)
 const view=img?curtain(img,selected):''
 return '<section class="card"><h2>Сверка версий</h2><p>Перетащите сюда до 30 копий или вставьте из буфера. Они останутся на компьютере. Совпадение файла проверяется по SHA-256.</p>'+view+'<button data-act="compare">Выбрать копии</button>'+
 items.slice().reverse().map(x=>'<article>'+(copies.has(x.sha)?'<button class="choose" data-act="choose" data-sha="'+x.sha+'" aria-pressed="'+(x.sha===selected)+'">'+esc(x.name)+' '+icon('compare')+'</button>':'<h3>'+esc(x.name)+'</h3>')+'<p>'+esc(x.status)+'</p>'+alignmentLine(x)+'<div class="hash">'+esc(x.sha)+'</div></article>').join('')+'</section>'
}
function dateSummary(){
 const h=job.history
 if(!h)return ''
 const first=h.events[0]
 return '<button class="summaryLink" data-act="history">'+icon('history',23)+'<span><b>'+esc(h.claimed?h.title:first?'Самая ранняя найденная дата · '+first.date:'Проверить дату публикации')+'</b><small>'+esc(first?('Публикаций с датой · '+h.events.length+'   /   Сайтов · '+h.sites):'Сопоставить подпись к фото с датами на сайтах')+'</small></span>'+icon('arrow')+'</button>'
}
function timeline(){
 const h=job.history
 if(!h)return ''
 const row=ev=>{
  const page=job.pages[ev.ref-1]
  const proof={sha256:'SHA-256 файла',sha1:'SHA-1 файла',preview:'Сходство превью'}[ev.evidence]
  return '<article class="event '+ev.relation+'"><time>'+esc(ev.date)+'</time><div>'+link(page.url,'['+ev.ref+'] '+ev.site+' ↗')+'<small>'+esc([proof,page.dateSource].filter(Boolean).join(' · '))+'</small>'+
   (page.previewId?'<button class="plain" data-act="inspect" data-i="'+(ev.ref-1)+'">Сверить кадр</button>':'')+'</div></article>'
 }
 return `<section class="card"><div class="micro">ХРОНОЛОГИЯ</div><h2>Когда появился снимок?</h2>
 <form id="claimForm"><label for="claimed">Предполагаемая дата первой публикации</label>
 <div class="inlineField"><input id="claimed" maxlength="24" autocomplete="off" placeholder="ДД.ММ.ГГГГ или год" value="${esc(h.claimed)}">
 <button class="primary" ${job.busy?'disabled':''}>Проверить</button></div></form>
 <div class="finding ${h.verdict}"><b>${esc(h.title)}</b>${h.claimed?' · '+esc(h.claimed):''}<p>${esc(h.summary)}</p></div>
 ${h.events.map(row).join('')}
 ${h.warnings.map(w=>'<p class="warning">'+esc(w)+'</p>').join('')}
 ${h.events.length?'<p>'+esc(h.caution)+'</p>':''}
 <button data-act="addPost" ${job.busy?'disabled':''}>＋ Добавить публикацию</button>
 </section>`
}
document.addEventListener('submit',async e=>{
 const id=e.target.id
 if(!['claimForm','postForm'].includes(id))return
 e.preventDefault()
 const page=id==='postForm', btn=e.target.querySelector('button.primary')
 btn.disabled=true
 try{
  if(page){
   $('#postError').textContent='Проверяю страницу и её превью…'
   const url=$('#postUrl').value.trim().split('#')[0]
   await api('page',url)
   $('#post').close()
   $('#postUrl').value=''
   tab='sources'
   await poll(true)
   const i=job.pages.findIndex(x=>x.url===url)
   const el=$('#page-'+i)
   if(el){el.scrollIntoView({block:'center'});el.classList.add('fresh')}
  }else{
   job.history=await api('claim',$('#claimed').value)
   display()
  }
 }catch(err){
  if(page)$('#postError').textContent=err.message
  else toast(err.message)
 }finally{btn.disabled=false}
})
function printReport(){
 const pane=document.createElement('div')
 pane.id='paper'
 pane.innerHTML='<h1>След · отчёт</h1><p>'+esc(job.started)+' · '+esc(job.photo.name)+'</p><img class="paperPhoto" src="'+preview+'">'+overview(job.photo)+timeline(job.photo)+sources()+bench(job.photo)+details(job.photo)+textPane()
 pane.querySelectorAll('.choose').forEach(b=>b.replaceWith(b.textContent))
 pane.querySelectorAll('button,select,input,.viewer,form,details').forEach(n=>n.remove())
 pane.querySelectorAll('article a').forEach(a=>{a.after(document.createElement('br'),a.href)})
 document.body.append(pane)
 window.print()
 pane.remove()
}
let cutImage,box,anchor
const canvas=$('#canvas'),ctx=canvas.getContext('2d')
function paint(){
 const [x,y,w,h]=box
 ctx.drawImage(cutImage,0,0)
 if(masking){
  ctx.fillStyle='#161719'
  for(const r of masks)ctx.fillRect(...r)
  if(anchor)ctx.fillRect(...box)
  $('#maskBar [data-act="undo"]').disabled=!masks.length
  $('#maskBar [data-act="saveMask"]').disabled=!masks.length
  $('#maskBar [data-act="useMask"]').disabled=!masks.length||job.busy
  return
 }
 ctx.fillStyle='rgba(0,0,0,.58)'
 ctx.fillRect(0,0,canvas.width,canvas.height)
 if(w>0&&h>0)ctx.drawImage(cutImage,x,y,w,h,x,y,w,h)
 ctx.strokeStyle='#ff8553'
 ctx.lineWidth=Math.max(2,canvas.width/340)
 ctx.strokeRect(x,y,w,h)
}
function restoreBox(){
 const {width:w,height:h}=canvas
 box=[Math.round(.2*w),Math.round(.2*h),Math.round(.6*w),Math.round(.6*h)]
 paint()
}
async function cropOpen(redact=false){
 masking=redact
 masks=[]
 anchor=null
 $('#maskBar').hidden=!masking
 $('#cropBar').hidden=masking
 $('#cutTitle').textContent=masking?'Скрыть детали':'Поиск по фрагменту'
 $('#cutHelp').textContent=masking?'Закройте нужные области с небольшим запасом. Копия заменит снимок в этом окне. Для поиска потребуется отдельное нажатие.': 'Выделите вывеску, предмет или деталь. Сервис получит только выделенную область.'
 if(masking&&(job.online||job.sentAI))$('#cutHelp').textContent+=' Предыдущие отправки это не отменит.'
 cutImage=new Image()
 cutImage.src=preview
 await cutImage.decode()
 canvas.width=cutImage.naturalWidth
 canvas.height=cutImage.naturalHeight
 restoreBox()
 $('#cut').showModal()
}
function point(e){
 const r=canvas.getBoundingClientRect()
 return [Math.round(Math.max(0,Math.min(1,(e.clientX-r.left)/r.width))*canvas.width),Math.round(Math.max(0,Math.min(1,(e.clientY-r.top)/r.height))*canvas.height)]
}
canvas.onpointerdown=e=>{anchor=point(e);box=[...anchor,0,0];canvas.setPointerCapture(e.pointerId)}
canvas.onpointermove=e=>{
 if(!anchor)return
 const [x,y]=point(e),[u,v]=anchor
 box=[Math.min(x,u),Math.min(y,v),Math.abs(x-u),Math.abs(y-v)]
 paint()
}
canvas.onpointerup=e=>{
 if(!anchor)return
 canvas.onpointermove(e)
 anchor=null
 if(masking){if(box[2]&&box[3])masks.push(box);paint()}
 else if(box[2]<8||box[3]<8)restoreBox()
}
canvas.onpointercancel=()=>{anchor=null;restoreBox()}
async function useMask(save){
 if(!masks.length||anchor)return
 const blob=await new Promise(resolve=>canvas.toBlob(resolve,'image/jpeg',.96))
 if(!blob)throw Error('Не удалось создать копию')
 if(save){
  const url=URL.createObjectURL(blob)
  download(url,'sled-private.jpg')
  setTimeout(()=>URL.revokeObjectURL(url),10000)
 }else{
  await api('private',blob,'Скрытые детали · копия.jpg')
  $('#cut').close()
  await poll(true)
 }
}
$('#cut').onclose=()=>{canvas.width=canvas.height=1;cutImage=null;masks=[];anchor=null}
$('#evidence').onclose=()=>$('#evidenceBody').replaceChildren()
$('#zoom').onclose=()=>$('#zoom img').removeAttribute('src')
async function cutSearch(ya){
 const out=document.createElement('canvas'),[x,y,w,h]=box
 out.width=w;out.height=h
 out.getContext('2d').drawImage(cutImage,x,y,w,h,0,0,w,h)
 const blob=await new Promise(resolve=>out.toBlob(resolve,'image/jpeg',.95))
 if(!blob)throw Error('Выделите фрагмент побольше')
 await webSearch(ya,blob)
 $('#cut').close()
}
$('#webform').onsubmit=async e=>{
 e.preventDefault()
 try{await api('address',$('#remote').value);$('#address').close();$('#remote').value='';await poll(true)}
 catch(err){$('#addressError').textContent=err.message}
}
document.addEventListener('keydown',e=>{
 if(document.querySelector('dialog[open]')||!(e.ctrlKey||e.metaKey))return
 if(e.code==='KeyO'){e.preventDefault();if(!job?.busy){action=inputRoute(document.activeElement);$('#open').multiple=action==='compare';$('#open').value='';$('#open').click()}}
 if(e.code==='KeyP'&&job?.photo){e.preventDefault();if(!job.busy)printReport()}
})
poll()
refreshKeys()
if(typeof window!=='undefined')window.addEventListener('focus',()=>refreshKeys())
