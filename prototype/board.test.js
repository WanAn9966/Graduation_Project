import {test} from 'node:test'
import assert from 'node:assert/strict'
import {demo,edit,students} from './model.js'
import {gradebook} from './board-model.js'

function people({rows}){
  return students.map(student=>({student,rows:rows.filter(r=>r.student===student)}))
}

test('成绩分布统计同分人数，选择分数只过滤名单和矩阵图例',()=>{
  const list=people(demo())
  const all=gradebook(list,'all',null)
  assert.deepEqual(all.bins.filter(b=>b.count),[{score:5,count:2},{score:8,count:1}])
  assert.deepEqual(all.counts,[7,2,3])
  const filtered=gradebook(list,'all',5)
  assert.deepEqual(filtered.bins,all.bins)
  assert.deepEqual(filtered.roster.map(p=>p.student),['S02','S03'])
  assert.deepEqual(filtered.counts,[4,1,3])
})

test('半分修订单列分档，保留题目编号与原作业总分',()=>{
  const state=demo()
  const r=state.rows.find(r=>r.id==='S02-Q1')
  edit(state,r.id,{...r,score:0.5,publicBasis:'列式得半分'},'复核列式')
  const result=gradebook(people(state),'K1',5.5)
  assert.deepEqual(result.bins.filter(b=>b.count),[{score:5,count:1},{score:5.5,count:1},{score:8,count:1}])
  assert.deepEqual(result.counts,[1,1,0])
  assert.equal(result.roster.length,1)
  const [p]=result.roster
  assert.deepEqual(p.visible.map(r=>r.id),['S02-Q1','S02-Q3a'])
  assert.deepEqual([p.total,p.stat.total,p.stat.answeredMax],[5.5,3.5,5])
})

test('按知识点筛选保留未答的学生，无已答分母时没有得分率',()=>{
  const filtered=gradebook(people(demo()),'K1',5)
  assert.deepEqual(filtered.counts,[1,1,2])
  const p=filtered.roster.find(p=>p.student==='S03')
  assert.deepEqual([p.stat.answeredMax,p.stat.rate],[0,null])
  assert.deepEqual(p.visible.map(r=>r.id),['S03-Q1','S03-Q3a'])
})
