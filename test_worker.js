const assert=require('node:assert/strict')
let click, message
global.chrome={
 runtime:{onInstalled:{addListener(){}},connectNative:()=>({
   onMessage:{addListener(){}},onDisconnect:{addListener(){}},postMessage(m){message=m}
 })},
 contextMenus:{onClicked:{addListener(f){click=f}}}
}
require('./worker.js')
for (const [pageUrl,expected] of [
 ['https://www.youtube.com/watch?v=abcdefghijk&t=62&token=secret#foo','https://www.youtube.com/watch?v=abcdefghijk'],
 ['https://vk.com/group?w=wall-3_5&foo=bar','https://vk.com/group?w=wall-3_5'],
 ['https://vk.ru/group?z=photo-3_5%2Falbum123&track=1','https://vk.ru/group?z=photo-3_5'],
 ['https://m.facebook.com/story.php?id=48&story_fbid=94&from=foo','https://m.facebook.com/story.php?id=48&story_fbid=94'],
 ['https://notyoutube.com/watch?v=abcdefghijk','https://notyoutube.com/watch'],
 ['https://vk.com/g?w=wall-3_5%3Fsecret','https://vk.com/g'],
 ['https://user:pass@example.org/abcd',''],
 ['http://example.org','']
]){
 click({menuItemId:'sled',srcUrl:'https://example.org/a.jpg',pageUrl})
 assert.equal(message.page,expected)
}
console.log('8 browser cases passed')
