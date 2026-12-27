import { test } from 'node:test'
import assert from 'node:assert/strict'
import expected from '../docs/superpowers/specs/examples/descriptive-statistics/expected.json' with { type: 'json' }
import { demo, summary, edit, release, correct, approve, bulk, confirmOne, original, decimalKey } from './model.js'

test('规范小数保留有效末位，正负零相等',()=>{
  assert.equal(decimalKey('-000.00'),decimalKey('+0'))
  assert.equal(decimalKey('-003.200'),'-3.2')
  const tiny='0.'+'0'.repeat(40000)+'1'
  assert.equal(decimalKey(tiny+'00'),tiny)
})

test('模拟初判与补练按十进制原文比较，不把近似数判对',()=>{
  const grade=raw_value=>original({student_code:'S03'},{point_id:'Q1',status:'answered',raw_value})
  for(const value of ['5','5.00','+005.00']){
    const r=grade(value)
    assert.equal(r.score,2)
    assert.equal(r.value,value)
  }
  for(const value of ['5.0000000000000001','4.9999999999999999','-5','0']){
    assert.equal(grade(value).score,0)
  }
})
test('模拟初判拒绝非普通十进制和非字符串作答',()=>{
  for(const raw_value of ['5e0','0x5',' 5 ','5\n','',null,5]){
    assert.throws(()=>original({student_code:'S03'},{point_id:'Q1',status:'answered',raw_value}))
  }
})

test('已答分母、覆盖与未答分值与 v0.2 手算一致', () => {
  const {rows} = demo()
  assert.equal(summary(rows).total,18)
  assert.ok(demo().published.every(r=>r.ok))
  for(const [key,c] of Object.entries(expected.concepts)){
    const s=summary(rows.filter(r=>r.k===key))
    assert.deepEqual([s.total,s.answeredMax],c.score)
    assert.deepEqual([s.people,s.answered,s.lost,s.blankMax],[c.people[0],c.points[0],c.lost,c.blank_max])
  }
  assert.equal(summary(rows.filter(r=>r.student==='S03' && r.k==='K1')).rate,null)
})
test('改分预览、新旧版隔离、重新确认', () => {
  const state=demo()
  const r=state.rows.find(r=>r.id==='S02-Q1')
  const ok=()=>state.rows.forEach(x=>confirmOne(state,x.id))
  ok(); approve(state)
  edit(state,r.id,{...r,score:1,publicBasis:'列式正确给 1 分'},'允许列式分')
  assert.equal(state.approved,false)
  assert.equal(r.ok,false)
  assert.throws(()=>release(state))
  assert.equal(summary(state.rows).total,19)
  assert.equal(summary(state.published).total,18)
  assert.equal(state.history.length,1)
  ok();approve(state);release(state)
  assert.equal(state.version,2)
  assert.equal(summary(state.published).total,19)
  assert.throws(()=>edit(state,r.id,r,'不可修改'))
  correct(state)
  assert.equal(state.rows.filter(x=>x.ok).length,0)
  assert.equal(state.version,2)
  assert.equal(state.rows.find(x=>x.id==='S02-Q1').changed,false)
  assert.equal(state.rows.find(x=>x.id==='S02-Q1').score,1)
  assert.equal(state.published.every(x=>x.ok),true)
})
test('初次体验只有十个普通项可批量确认，未答不可加分',()=>{
  const s=demo(true)
  assert.equal(s.published,null)
  bulk(s)
  assert.equal(s.rows.filter(r=>r.ok).length,10)
  const b=s.rows.find(x=>x.blank)
  assert.throws(()=>edit(s,b.id,{...b,score:1},'改分'))
  assert.throws(()=>approve(s))
})
test('改到满分后发布，更正稿仍须单独确认该项',()=>{
  const s=demo()
  const r=s.rows.find(x=>x.id==='S02-Q1')
  edit(s,r.id,{...r,score:2,publicBasis:'按获准规则给满分'},'复核列式')
  s.rows.forEach(x=>confirmOne(s,x.id))
  approve(s);release(s);correct(s)
  bulk(s)
  assert.equal(s.rows.find(x=>x.id===r.id).changed,false)
  assert.deepEqual(s.rows.filter(x=>!x.ok).map(x=>x.id),['S01-Q2','S02-Q1'])
  confirmOne(s,'S01-Q2')
  assert.throws(()=>approve(s))
  confirmOne(s,r.id)
  approve(s)
})
test('满分项扣分后恢复原分，后续改评语也不能清除改分记录',()=>{
  const s=demo()
  const r=s.rows.find(x=>x.id==='S01-Q1')
  edit(s,r.id,{...r,score:1,publicBasis:'缺少过程扣 1 分'},'复核过程')
  edit(s,r.id,{...r,score:2,publicBasis:'本题只核对结果，恢复满分'},'纠正扣分')
  edit(s,r.id,{...r,advice:'继续保持'},'精简评语')
  s.rows.forEach(x=>confirmOne(s,x.id))
  approve(s);release(s);correct(s)
  bulk(s)
  assert.deepEqual(s.rows.filter(x=>!x.ok).map(x=>x.id),['S01-Q1','S01-Q2','S02-Q1'])
})
test('修改建议撤销确认，满分时去除错因；无理由和越界均拦截',()=>{
  const s=demo()
  const r=s.rows.find(x=>x.id==='S01-Q2')
  confirmOne(s,r.id)
  assert.throws(()=>edit(s,r.id,{...r,score:3},'改分'))
  assert.throws(()=>edit(s,r.id,{...r,advice:'更多练习'},''))
  edit(s,r.id,{...r,advice:'更多练习'},'补充')
  assert.equal(r.ok,false)
  assert.equal(r.score,0)
  edit(s,r.id,{...r,score:2,publicBasis:'复核认可'},'改分')
  assert.equal(r.cause,'')
  assert.equal(summary(s.rows).total,20)
})
