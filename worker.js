const sessions = new Set()
chrome.runtime.onInstalled.addListener(() => {
  chrome.contextMenus.removeAll(() => chrome.contextMenus.create({
    id:'sled', title:'Отследить фото', contexts:['image']
  }))
})
function error(message) {
  chrome.notifications.create({
    type:'basic',iconUrl:'logo.png',title:'След · не удалось открыть фото',message
  })
}
function publicPage(value){
  try {
    const u=new URL(value), q=new URLSearchParams()
    if(u.protocol!=='https:'||u.username||u.password||u.port)return ''
    const site=h=>u.hostname===h||u.hostname.endsWith('.'+h)
    if(site('youtube.com')&&u.pathname==='/watch'){
      const video=u.searchParams.get('v')||''
      if(/^[\w-]{11}$/.test(video))q.set('v',video)
    }
    if(site('vk.com')||site('vk.ru')){
      for(const k of ['w','z']){
        const id=(u.searchParams.get(k)||'').split('/')[0]
        if(/^(wall|photo|video|clip)-?\d+_\d+$/.test(id))q.set(k,id)
      }
    }
    if(site('facebook.com')&&/^\/(photo\.php|photo\/|story\.php|permalink\.php)$/.test(u.pathname)){
      for(const k of ['id','story_fbid','fbid']){
        const id=u.searchParams.get(k)||''
        if(/^\d{1,24}$/.test(id))q.set(k,id)
      }
    }
    return u.origin+u.pathname+(q.size?'?'+q:'')
  } catch { return '' }
}
chrome.contextMenus.onClicked.addListener(info=>{
  if(info.menuItemId!=='sled') return
  const src=info.srcUrl || ''
  if(!/^(https:\/\/|data:image\/)/i.test(src) || src.length>11000000){
    error('Сохраните картинку и откройте через Проводник. Поддерживаются открытые HTTPS-изображения.')
    return
  }
  const page=publicPage(info.pageUrl)
  const port=chrome.runtime.connectNative('local.sled.photo')
  sessions.add(port)
  let started=false
  port.onMessage.addListener(m=>{started=m.ok})
  port.onDisconnect.addListener(()=>{
    const problem=chrome.runtime.lastError
    sessions.delete(port)
    if(!started) error('Запустите Install.cmd в своём профиле Windows и откройте Browser.pyw для настройки расширения.')
  })
  port.postMessage({src,page})
})
