import { test } from 'node:test'
import assert from 'node:assert/strict'
import { classroom } from './classroom.js'
import { demo, summary, edit, confirmOne, bulk, approve, release, correct } from './model.js'

test('三人班沿用原始作答，陈屿改分仅影响本班草稿',()=>{
  const small=classroom(3), large=classroom()
  assert.deepEqual(small.roster,[
    {student:'S01',name:'林知夏',n:0},
    {student:'S02',name:'陈屿',n:1},
    {student:'S03',name:'许清禾',n:2}
  ])
  assert.deepEqual(small.rows,demo().rows)
  assert.deepEqual(large.rows.slice(0,12),small.rows)
  const r=small.rows.find(x=>x.id==='S02-Q1')
  edit(small,r.id,{...r,score:1,publicBasis:'列式正确得 1 分。'},'给列式分')
  assert.equal(summary(small.rows).total,19)
  assert.equal(summary(small.published).total,18)
  assert.equal(summary(large.rows).total,236)
  assert.equal(large.history.length,0)
  assert.deepEqual(classroom(3,true).rows,demo(true).rows)
})

test('32 人按每题满分人数 22、24、22、26 计分，未答 11 分从已答分母中扣除',()=>{
  const {rows,roster,published,version}=classroom()
  assert.equal(roster.length,32)
  assert.equal(new Set(rows.map(r=>r.id)).size,128)
  assert.deepEqual(summary(rows),{total:236,max:320,answered:124,answeredMax:309,
    lost:73,blankMax:11,points:128,people:32,rate:76.4})
  for(const [k,total,max] of [['K1',110,152],['K2',126,157]]){
    const s=summary(rows.filter(r=>r.k===k))
    assert.deepEqual([s.total,s.answeredMax],[total,max])
  }
  assert.equal(version,1)
  assert.equal(published.length,128)
  assert.ok(published.every(r=>r.ok))
  assert.deepEqual(rows.filter(r=>!r.ok).map(r=>r.id),
    ['S01-Q2','S02-Q1','S04-Q3a','S05-Q1','S06-Q3b','S07-Q3a','S08-Q2','S09-Q3a'])
  for(const r of rows){
    assert.ok(r.publicBasis.trim())
    assert.equal(r.initialCause,r.cause)
    assert.equal(r.changed,false)
    if(r.blank||!r.process)assert.equal(r.cause,'')
    else assert.ok(r.cause)
  }
})

test('32 人首次复核只能批量确认 94 项满分和 4 项未答，30 项失分均需逐条确认',()=>{
  const s=classroom(32,true)
  assert.equal(s.published,null)
  assert.equal(s.version,0)
  assert.ok(s.rows.every(r=>!r.ok))
  bulk(s)
  assert.equal(s.rows.filter(r=>r.ok).length,98)
  assert.ok(s.rows.filter(r=>!r.ok).every(r=>!r.blank&&r.score===0))
  const blank=s.rows.find(r=>r.id==='S22-Q3a')
  assert.throws(()=>edit(s,blank.id,{...blank,score:1,publicBasis:'给 1 分。'},'尝试加分'),/分数/)
  assert.throws(()=>approve(s))
  for(const r of s.rows.filter(r=>!r.ok))confirmOne(s,r.id)
  approve(s)
  release(s)
  assert.equal(s.version,1)
  assert.equal(summary(s.published).total,236)
})

test('32 人半分修订撤销整稿确认，发布后更正稿与旧版本隔离',()=>{
  const s=classroom(), v1=s.published
  for(const r of s.rows.filter(r=>!r.ok))confirmOne(s,r.id)
  approve(s)
  const r=s.rows.find(x=>x.id==='S07-Q3a')
  edit(s,r.id,{...r,score:1.5,publicBasis:'列式正确，得 1.5 分。'},'保留列式分')
  assert.equal(s.approved,false)
  assert.equal(r.ok,false)
  assert.equal(s.history[0].version,2)
  assert.equal(summary(s.rows.filter(x=>x.student==='S07')).total,8.5)
  assert.equal(summary(s.published).total,236)
  assert.throws(()=>release(s))
  confirmOne(s,r.id)
  approve(s)
  release(s)
  assert.equal(s.version,2)
  assert.equal(summary(s.published).total,237.5)
  assert.equal(summary(v1).total,236)
  assert.throws(()=>edit(s,r.id,{...r,advice:'再核算一次。'},'补充建议'))
  correct(s)
  assert.ok(s.rows.every(x=>!x.ok&&!x.changed))
  const revised=s.rows.find(x=>x.id===r.id)
  edit(s,revised.id,{...revised,score:2,publicBasis:'列式得 2 分。'},'更正列式分')
  assert.equal(summary(s.rows).total,238)
  assert.equal(summary(s.published).total,237.5)
  assert.equal(s.history[0].version,3)
})
