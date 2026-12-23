// Run with node --test test_assist.cjs. No network, model or additional npm packages required.
const {test}=require('node:test')
const assert=require('node:assert/strict')
const fs=require('node:fs')
const vm=require('node:vm')
const html=fs.readFileSync(__dirname+'/index.html','utf8')
const source=html.slice(html.indexOf('const toneExamples='),html.indexOf('async function refresh()'))
function element(tag,text='',cls=''){
 return {tag,textContent:text,cls,children:[],append(...nodes){this.children.push(...nodes)},
  replaceChildren(){this.children=[]},focus(){this.focused=true}}
}
function fixture(){
 const elements={assist:element('div'),msg:{...element('input'),value:''}}
 const ctx={node:element,$:id=>elements[id],cid:'1',state:'Human',busy:false,confirm:()=>false}
 vm.runInNewContext(source,ctx)
 return {...ctx,msg:elements.msg}
}
const x={id:'1',lang:'en',state:'Human',reason:'ADDRESS_ISSUE'}
const turns=[{role:'Customer',text:'This is frustrating, please connect me to an operator.'}]
test('tone examples, negation, mixed signals and abstention',()=>{
 const {sentiment}=fixture()
 for(const [text,label] of [
  ['I am NOT satisfied','Negative'],['disapointed','Negative'],['This is frustrating','Negative'],
  ['Thanks but my delivery was very late','Mixed'],['no thanks','Neutral'],['not angry','Unclear'],
  ['😊','Positive'],['Tomorrow afternoon please','Neutral'],['123456','Unclear'],
  ['shukriya','Positive'],['बहुत देर','Negative'],['நன்றி','Positive'],['not happy','Negative']
 ])assert.equal(sentiment(text),label,text)
})
test('review only, no automatic send and no overwriting an existing draft',()=>{
 const f=fixture()
 f.assist(x,turns)
 const use=f.$('assist').children.find(el=>el.textContent==='Use draft')
 assert.equal(f.msg.value,'')
 use.onclick()
 assert.match(f.msg.value,/sorry/)
 f.msg.value='My reply'
 use.onclick()
 assert.equal(f.msg.value,'My reply')
 f.assist(x,[...turns,{role:'Desk',text:'Already answered'}])
 assert(!f.$('assist').children.some(el=>el.tag==='button'))
})
test('closed, opted-out and waiting conversations',()=>{
 const f=fixture()
 for(const state of ['Closed','Stopped','Resolved'])assert.equal(f.suggestion('hello',{...x,state},'Neutral'),'')
 for(const text of ['Please stop','unsubscribe','do not contact me','message band karo'])assert.equal(f.suggestion(text,x,'Neutral'),'')
 f.assist({...x,state:'Open'},turns)
 assert.equal(f.$('assist').children.find(el=>el.tag==='button').disabled,true)
 f.assist(x,[])
 assert.equal(f.$('assist').hidden,true)
})
test('device model output is limited to sentiment labels',async()=>{
 const src=source+'\n;offerReview'
 for(const value of ['Positive','malicious text']){
  let destroyed=false
  const offer=vm.runInNewContext(src,{node:element,LanguageModel:{
   availability:async()=>'available',create:async()=>({prompt:async()=>value,destroy(){destroyed=true}})
  }})
  const line=element('div')
  await offer(line,'hello',0)
  await line.children[0].onclick()
  assert.equal(line.children[0].textContent,'Device AI · '+(value==='Positive'?value:'Unclear'))
  assert(destroyed)
 }
})
