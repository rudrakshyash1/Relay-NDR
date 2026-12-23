const {test}=require('node:test')
const assert=require('node:assert/strict')
const vm=require('node:vm')
const html=require('node:fs').readFileSync(__dirname+'/index.html','utf8')
const code=html.slice(html.indexOf('const riskWeights='),html.indexOf('const views='))
function fixture(){
 const fields={}
 const node=(tag,text='',cls='')=>({tag,text,cls,style:{},children:[],
  append(...nodes){this.children.push(...nodes)},replaceChildren(...nodes){this.children=nodes}})
 const $=id=>fields[id]??=node('div')
 $('attempt').value='first';$('issue').value='other'
 const ctx={node,$,data:[],navigate(...args){ctx.destination=args}}
 vm.runInNewContext(code,ctx)
 return ctx
}
const sample={id:'1',awb:'A',brand:'Test',created:10,reason:'ADDRESS_ISSUE',state:'Open',replied:true}
test('all scenario combinations produce bounded scores and actionable advice',()=>{
 const {riskScore}=fixture()
 for(const issue of ['address','cash','availability','refusal','other']){
  for(const retry of [true,false]){
   const base=riskScore(issue,retry,false,false)
   const silent=riskScore(issue,retry,true,false)
   const aged=riskScore(issue,retry,true,true)
   assert(base.score>=0&&base.score<silent.score&&aged.score<=100)
   assert(retry?aged.score>silent.score:aged.score===silent.score)
   assert(base.advice.length>10)
  }
 }
 assert.match(riskScore('refusal',true,true,true).advice,/consent/)
})
test('rank active shipments only, without using identity or text',()=>{
 const {rankRetries}=fixture()
 const rows=['Open','Resolved','Stopped','Closed'].map(state=>({...sample,state}))
 rows.push({...sample,id:'2',state:'Human',replied:false},{...sample,outcome:'rto'})
 const ranked=rankRetries(rows,86410)
 assert.equal(ranked.length,2)
 assert.equal(ranked[0].x.id,'2')
 assert.equal(ranked[0].band,'High')
 const earlier=rankRetries([{...sample,brand:'Other',lang:'ta',text:'changed'}],86409)
 assert(earlier[0].score<ranked[1].score)
 assert.equal(earlier[0].score,rankRetries([sample],86409)[0].score)
})
test('filters and case review navigate without changing shipment data',()=>{
 const ctx=fixture(),{$}=ctx
 ctx.data=[Object.freeze({...sample,created:Date.now()/1000})]
 ctx.renderRisk()
 const row=$('riskRows').children[0]
 row.children.at(-1).onclick()
 assert.deepEqual(ctx.destination,['Inbox','','','1'])
 $('riskFilter').value='Low';$('riskFilter').onchange()
 assert.match($('riskRows').children[0].text,/No cases/)
 $('attempt').value='retry';$('issue').value='address';$('aged').checked=true
 ctx.forecast()
 assert.match($('forecast').children[0].text,/High/)
 $('resetRisk').onclick()
 assert.match($('forecast').children[0].text,/Low/)
 assert.equal($('ageField').hidden,true)
})
