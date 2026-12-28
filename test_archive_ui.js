// Exercise the export and verification flow with in-memory controls, never a desktop.
const assert=require('node:assert/strict'),fs=require('node:fs'),vm=require('node:vm')
const {webcrypto,createHash}=require('node:crypto')
const html=fs.readFileSync(__dirname+'/index.html','utf8')
const elements={},calls=[],downloads=[]
const document={
 querySelector(s){
  return elements[s]??={value:'',dataset:{},getContext(){return {}},showModal(){this.open=true}}
 },
 addEventListener(){},
 createElement(tag){assert.equal(tag,'a');return {click(){downloads.push(this.download)}}}
}
const blob=new Blob(['demo data'])
const hash=createHash('sha256').update('demo data').digest('hex')
const ctx=vm.createContext({document,crypto:webcrypto,URL,location:{hash:'#session'},
 sessionStorage:{setItem(){}},history:{replaceState(){}},clearTimeout(){},setTimeout(){},
 fetch:async(path,opts)=>{
  if(['/state','/quick-status'].includes(path))return new Promise(()=>{})
  assert.equal(opts.headers['X-Sled'],'session')
  assert.equal(opts.headers['X-Job'],'case-1')
  calls.push([path,opts.body])
  if(path==='/dossier')return {ok:true,blob:async()=>blob}
  if(path==='/verify-archive')return {ok:true,json:async()=>({valid:true,sha:hash})}
  throw Error(path)
 }
})
const run=code=>vm.runInContext(code,ctx)
run(fs.readFileSync(__dirname+'/app.js','utf8'))
const get=id=>{
 assert.ok(html.includes('id="'+id+'"'),id)
 return document.querySelector('#'+id)
}
async function exercise(){
 get('includePrivate').checked=true
 run("job={id:'case-1',pages:[{}],comparisons:[{},{}]};openArchive()")
 assert.equal(get('includePrivate').checked,false)
 get('archiveNote').value='Демо'
 await run('makeArchive()')
 assert.deepEqual(JSON.parse(calls[0][1]),{note:'Демо',full:false})
 assert.deepEqual(downloads,['sled-'+hash.slice(0,12)+'.zip'])
 assert.match(get('archiveMessage').innerHTML,new RegExp(hash))
 get('checkArchive').open=true
 const input=get('archiveFile')
 input.files=[blob]
 await input.onchange({target:input})
 assert.equal(calls[1][0],'/verify-archive')
 assert.equal(calls[1][1],blob)
 assert.match(get('checkResult').innerHTML,/Внутренние суммы/)
 get('knownDigest').value='0'.repeat(64)
 get('knownDigest').oninput()
 assert.match(get('checkResult').innerHTML,/отличается/)
 get('knownDigest').value=hash
 get('knownDigest').oninput()
 assert.match(get('checkResult').innerHTML,/Совпадают/)
 input.files=[{size:49*1024*1024}]
 await input.onchange({target:input})
 assert.equal(calls.length,2)
 assert.match(get('checkResult').textContent,/48 МБ/)
 assert.ok(run('alignmentWarning({coverage:99,changed:95,inliers:100})'))
 assert.ok(!run('alignmentWarning({coverage:51,changed:2,inliers:152})'))
 console.log('Archive export, digest verification and size limit passed')
}
exercise().catch(e=>{console.error(e);process.exitCode=1})
