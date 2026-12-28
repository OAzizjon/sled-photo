// Exercise the actual event handlers with local fakes. Never start a browser or network request.
const fs=require('node:fs'),vm=require('node:vm'),assert=require('node:assert/strict')
const sink={classList:{add(){},remove(){},toggle(){}},getContext(){return {}}}
const events={}, calls=[]
const document={
 querySelector(q){return q==='dialog[open]'?null:sink},
 addEventListener(k,f){events[k]=f}
}
const env=vm.createContext({document,location:{hash:'#test'},history:{replaceState(){}},
 sessionStorage:{setItem(){}},clearTimeout(){},fetch(path){calls.push(path);return new Promise(()=>{})}})
vm.runInContext(fs.readFileSync(__dirname+'/app.js','utf8'),env)
const files=[{size:12,name:'test.jpg'}]
for(const [mode,button,expected] of [
 ['home','protect','/private'],['home','upload','/upload'],['home','','/upload'],
 ['local','','/private'],['local','mask','/private'],['bench','','/compare'],['online','compare','/compare']
]){
 const init=mode==='home'?'undefined':'{id:1,online:'+(mode==='online')+'}'
 for(const kind of ['drop','paste']){
  vm.runInContext("comparing=false;job="+init+";tab='"+(mode==='bench'?'bench':'summary')+"'",env)
  const e={target:{closest(){return button?{dataset:{act:button}}:null}},dataTransfer:{files},clipboardData:{files},preventDefault(){}}
  calls.length=0
  if(kind==='drop')document.ondrop(e)
  else events.paste(e)
  assert.deepEqual(calls,[expected],kind+' '+mode+' '+button)
 }
}
console.log('14 input routes passed')
const hash='3e'.repeat(32)
for(const [valid,expected,ok] of [[true,'',true],[true,hash.toUpperCase(),true],[true,'0'.repeat(64),false],[false,hash,false],[false,'',false],[true,'bad',false]]){
 env.digestTest={valid,sha:hash}
 env.expected=expected
 assert.equal(vm.runInContext('verifyReceipt(digestTest,expected)[0]',env),ok)
}
console.log('6 archive receipt checks passed')
const controls={}
document.querySelector=q=>controls[q]??={dataset:{}}
function showStatus(shortcuts){
 env.statusFixture={keys:shortcuts,running:true,pending:false}
 vm.runInContext('showKeys(statusFixture)',env)
}
showStatus({S:{shortcut:'Ctrl+Alt+S'},F:{shortcut:'Ctrl+Alt+F'}})
assert.equal(controls['#quick'].dataset.state,'on')
showStatus({S:{shortcut:'Ctrl+Shift+Alt+S'},F:{shortcut:'Ctrl+Shift+Alt+F'}})
assert.match(controls['#keyInfo'].textContent,/Оба сочетания/)
showStatus({S:{error:1409,fallback_error:1409},F:{shortcut:'Ctrl+Alt+F'}})
assert.equal(controls['#keyS'].textContent,'Занято')
env.fetch=async()=>{throw Error('offline')}
vm.runInContext('refreshKeys()',env).then(()=>{
 assert.equal(controls['#quick'].dataset.state,'off')
 assert.doesNotMatch(controls['.screenHint'].innerHTML,/Ctrl/)
 assert.match(controls['#keyF'].textContent,/Не подтверждено/)
 console.log('4 shortcut status cases passed')
}).catch(e=>{console.error(e);process.exitCode=1})
