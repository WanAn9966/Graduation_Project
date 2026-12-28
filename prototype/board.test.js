import {test} from 'node:test'
import assert from 'node:assert/strict'
import {edit} from './model.js'
import {classroom,demoPeople} from './runtime/demo.js'
import {gradebook,meanScore,scoreShare} from './board-model.js'

test('成绩分布统计同分人数，选择分数只过滤名单和矩阵图例',()=>{
  const list=demoPeople(classroom(3))
  const all=gradebook(list,'all',null)
  assert.deepEqual(all.bins.map(b=>b.score),[0,1,2,3,4,5,6,7,8,9,10])
  assert.deepEqual(all.bins.filter(b=>b.count),[{score:5,count:2},{score:8,count:1}])
  assert.deepEqual(all.counts,[7,2,3])
  const filtered=gradebook(list,'all',5)
  assert.deepEqual(filtered.bins,all.bins)
  assert.deepEqual(filtered.roster.map(p=>p.student),['S02','S03'])
  assert.deepEqual(filtered.counts,[4,1,3])
})

test('半分修订单列分档，保留题目编号与原作业总分',()=>{
  const state=classroom(3)
  const r=state.rows.find(r=>r.id==='S02-Q1')
  edit(state,r.id,{...r,score:0.5,publicBasis:'列式得半分'},'复核列式')
  const result=gradebook(demoPeople(state),'K1',5.5)
  assert.deepEqual(result.bins.filter(b=>b.count),[{score:5,count:1},{score:5.5,count:1},{score:8,count:1}])
  assert.deepEqual(result.counts,[1,1,0])
  assert.equal(result.roster.length,1)
  const [p]=result.roster
  assert.deepEqual(p.visible.map(r=>r.id),['S02-Q1','S02-Q3a'])
  assert.deepEqual([p.total,p.stat.total,p.stat.answeredMax],[5.5,3.5,5])
})

test('按知识点筛选保留未答的学生，无已答分母时没有得分率',()=>{
  const filtered=gradebook(demoPeople(classroom(3)),'K1',5)
  assert.deepEqual(filtered.counts,[1,1,2])
  const p=filtered.roster.find(p=>p.student==='S03')
  assert.deepEqual([p.stat.answeredMax,p.stat.rate],[0,null])
  assert.deepEqual(p.visible.map(r=>r.id),['S03-Q1','S03-Q3a'])
})

test('正式看板按服务端总分合并 0.1 + 0.2 和 0.3，知识点筛选保留未答和已答零分',()=>{
  const stat={total:'0.3',max:'0.6',answered:3,answeredMax:'0.6',lost:'0.3',blankMax:'0',points:3,people:1,rate:50}
  const partial={...stat,answered:2,answeredMax:'0.3',lost:'0',blankMax:'0.3',rate:100}
  const blank={total:'0',max:'0.3',answered:0,answeredMax:'0',lost:'0',blankMax:'0.3',points:1,people:0,rate:null}
  const full={...blank,total:'0.3',answered:1,answeredMax:'0.3',blankMax:'0',people:1,rate:100}
  const list=[
    {student:'甲',stat:partial,byConcept:{k1:{...full,points:2,answered:2},k2:blank},rows:[
      {q:'A',k:'k1',score:'0.1',max:'0.1',blank:false},
      {q:'B',k:'k1',score:'0.2',max:'0.2',blank:false},
      {q:'C',k:'k2',score:'0',max:'0.3',blank:true}
    ]},
    {student:'乙',stat,byConcept:{k1:{...full,total:'0',lost:'0.3',rate:0,points:2,answered:2},k2:full},rows:[
      {q:'A',k:'k1',score:'0',max:'0.1',blank:false},
      {q:'B',k:'k1',score:'0',max:'0.2',blank:false},
      {q:'C',k:'k2',score:'0.3',max:'0.3',blank:false}
    ]}
  ]
  const all=gradebook(list,'all',null)
  assert.deepEqual(all.bins,[{score:'0.3',count:2}])
  assert.deepEqual(all.counts,[3,2,1])
  const result=gradebook(list,'k2','0.3')
  assert.deepEqual(result.roster.map(p=>p.stat),[blank,full])
  assert.deepEqual(result.counts,[1,0,1])
  assert.equal(gradebook(list,'k1','0.3').roster[1].stat.rate,0)
})

test('正式分档只列实际分数，超大满分和浮点精度外的相邻分数仍按数值排序',()=>{
  const max='1'+'0'.repeat(320)
  const list=[max,'10','2.0000000000000001','2','0'].map(total=>({
    student:total,stat:{total,max},rows:[{q:'A',k:'k',score:total,max,blank:false}]
  }))
  const result=gradebook(list,'all','2')
  assert.deepEqual(result.bins.map(b=>b.score),['0','2','2.0000000000000001','10',max])
  assert.deepEqual(result.roster.map(p=>p.student),['2'])
  assert.deepEqual(result.counts,[0,1,0])
})

test('班级均分按服务端总分取两位小数，不先舍入成浮点数',()=>{
  assert.equal(meanScore('2.01',2),'1.01')
  assert.equal(meanScore('18014398509481986',2),'9007199254740993.00')
  assert.equal(meanScore(236,32),'7.38')
})

test('图表按满分缩放，超大与极小十进制分值都产生有限比例',()=>{
  const zeros='0'.repeat(350)
  assert.equal(scoreShare('2'+zeros,'8'+zeros),0.25)
  assert.equal(scoreShare('0.'+zeros+'1','0.'+zeros+'2'),0.5)
  assert.equal(scoreShare('0','0.1'),0)
  assert.equal(scoreShare('0.2','1'),0.2)
  assert.equal(scoreShare(5.5,10),0.55)
})
