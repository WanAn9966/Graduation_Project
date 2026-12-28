import {test} from 'node:test'
import assert from 'node:assert/strict'
import {saveItem,confirmItems,publishDraft,confirmableBatch,checkReviewReceipt} from './runtime/commands.js'

test('修改通过正文绑定原始编号、稿件、修订及可重试的请求号',async()=>{
  const sent=[]
  const service={patch:(path,body)=>{sent.push([path,body]);return {draft_id:'81',rev:5}}}
  const change={sub_id:'A/1',point_id:'..',score:'1.00000000000000001',reason:'核对原答',public_basis:'步骤分'}
  assert.equal((await saveItem(service,'81',4,'same',change)).rev,5)
  assert.deepEqual(sent,[['/drafts/81/items',{...change,request_id:'same',expected_rev:4}]])
})

test('逐项、批量、整稿确认与显式发布分别请求，保留稳定版本',async()=>{
  const sent=[]
  const service={post:(path,body)=>sent.push([path,body])}
  const keys=[{sub_id:'B02',point_id:'Q1'}]
  await confirmItems(service,'81',4,'one','single',keys)
  await confirmItems(service,'81',4,'some','batch',keys)
  await confirmItems(service,'81',4,'all','all',[])
  await publishDraft(service,'81',4,'release')
  assert.deepEqual(sent.map(([path,b])=>[path,b.scope,b.expected_rev,b.request_id]),[
    ['/drafts/81/confirmations','single',4,'one'],
    ['/drafts/81/confirmations','batch',4,'some'],
    ['/drafts/81/confirmations','all',4,'all'],
    ['/drafts/81/publish',undefined,4,'release']
  ])
})

test('批准的批量只含尚未确认且未经改分的普通满分与未答项',()=>{
  const item={subId:'S',score:'1',max:'1',outcome:'skip',ok:false,blank:false,changed:false,everAdjusted:false}
  const rows=[item,{...item,blank:true,score:'0'}, {...item,score:'0',outcome:'rule'},
    {...item,everAdjusted:true},{...item,ok:true},{...item,changed:true},{...item,outcome:'manual'}]
    .map((r,i)=>({...r,pointId:String(i)}))
  assert.deepEqual(confirmableBatch(rows),rows.slice(0,2))
})


test('显式发布和确认的回执必须与请求稿件、修订、版本及评分项匹配',()=>{
  const target={draftId:'21',rev:3}
  const origin={work:{work_id:'W'},snapshot:{snap_id:'1'},draft:{run_id:'51'}}
  const correct={draft_id:'21',rev:3,work_id:'W',snap_id:'1',run_id:'51',release_no:2}
  assert.equal(checkReviewReceipt(correct,'publish',target,{},origin),correct)
  assert.throws(()=>checkReviewReceipt({...correct,release_no:undefined},'publish',target,{},origin))
  const key={sub_id:'B02',point_id:'Q1'}
  const receipt={draft_id:'21',rev:4,item:key,impact:{score:['0','1'],class_earned:['18','19']}}
  assert.equal(checkReviewReceipt(receipt,'save',target,key,origin),receipt)
  assert.throws(()=>checkReviewReceipt({...receipt,impact:{}},'save',target,key,origin))
  assert.throws(()=>checkReviewReceipt({draft_id:'21',rev:3,items:[{...key,point_id:'Q2'}]},
    'confirm',target,{scope:'single',items:[key]},origin))
})
