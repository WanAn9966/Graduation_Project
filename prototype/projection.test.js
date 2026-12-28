import {test} from 'node:test'
import assert from 'node:assert/strict'
import {projectReview} from './runtime/shapes.js'

function fixture(){
  const work={work_id:'W',title:'统计',course_code:'M',class_id:'C'}
  const points=[
    {point_id:'P1',question_id:'Q',concept_id:'K1',prompt:'题干一',standard:'2',max_score:'0.5'},
    {point_id:'P2',question_id:'Q',concept_id:'K2',prompt:'题干二',standard:'2',max_score:'1'}
  ]
  const submissions=[{sub_id:'01',student_code:'U1'},{sub_id:'02',student_code:'U2'}]
  const marks=submissions.flatMap(s=>points.map(p=>{
    const blank=p.point_id==='P2'
    return {...s,...p,status:blank?'blank':'answered',raw_value:blank?null:'0',process:null,
      score:s.sub_id==='01'&&!blank?'0.300':'0',basis:'评分依据',candidate:null,trace:{stop:blank?'blank':'no_process'}}
  }))
  const inputs={work_id:'W',snap_id:'99',concepts:{K1:'均值',K2:'中位数'},points,submissions,answers:marks}
  function report(earned,max_score,answered_max,lost,blank_max,point_coverage,people_coverage,rate){
    return {earned,max_score,answered_max,lost,blank_max,point_coverage,people_coverage,rate}
  }
  const a=report('0.300','0.5','0.5','0.2','0',[1,1],[1,1],'60.0')
  const b=report('0','0.5','0.5','0.5','0',[1,1],[1,1],'0.0')
  const blank=report('0','1','0','0','1',[0,1],[0,1],null)
  const classA=report('0.3','1','1','0.7','0',[2,2],[2,2],'30.0')
  const classBlank=report('0','2','0','0','2',[0,2],[0,2],null)
  const summary={
    ...report('0.3','3','1','0.7','2',[2,4],[2,2],'30.0'),
    by_concept:{K1:classA,K2:classBlank},
    by_student:{
      '01':{...report('0.3','1.5','0.5','0.2','1',[1,2],[1,1],'60.0'),by_concept:{K1:a,K2:blank}},
      '02':{...report('0','1.5','0.5','0.5','1',[1,2],[1,1],'0.0'),by_concept:{K1:b,K2:{...blank}}}
    }
  }
  return {work,inputs,source:{work_id:'W',snap_id:'99',marks,report:summary}}
}

function project(change=()=>{}){
  const {work,inputs,source}=fixture()
  change(source.report,source)
  return projectReview(work,inputs,source)
}

test('保留服务端的十进制分数、全部未答知识点的空比率和已答零分',()=>{
  const view=project()
  assert.equal(view.stat.total,'0.3')
  assert.equal(view.stat.rate,30)
  assert.equal(view.conceptStats[1].rate,null)
  assert.equal(view.conceptStats[1].people,0)
  assert.equal(view.people[1].stat.rate,0)
})

test('拒绝图表零满分、分值不守恒及超出边界的原始十进制分值',()=>{
  for(const corrupt of [
    r=>r.by_concept.K2.max_score='0',
    r=>r.by_student['01'].earned='0.50000000000000000001',
    r=>r.lost='0.69999999999999999999',
    r=>r.by_concept.K2.blank_max='1.99999999999999999999',
    r=>Object.assign(r.by_concept.K1,{max_score:'2',blank_max:'1'})
  ]){
    assert.throws(()=>project(corrupt),/工作区数据不完整/)
  }
})

test('拒绝不同统计范围的错误人数、作答点数和额外分组',()=>{
  for(const corrupt of [
    r=>r.by_concept.K1.people_coverage=[8,10],
    r=>r.by_student['02'].point_coverage=[2,2],
    r=>r.by_student['02'].by_concept.K2.point_coverage=[0,2],
    r=>r.by_student.unrelated=r.by_student['01'],
    r=>r.by_concept.unrelated=r.by_concept.K1
  ]){
    assert.throws(()=>project(corrupt),/工作区数据不完整/)
  }
})

test('拒绝超出精确百分比范围、额外精度和全空知识点的非空比率',()=>{
  for(const corrupt of [
    r=>r.rate='100.00000000000000001',
    r=>r.rate='30.00000000000000001',
    r=>r.by_concept.K2.rate='0'
  ]){
    assert.throws(()=>project(corrupt),/工作区数据不完整/)
  }
})

test('复核队列仅接受已知错因或显式空值',()=>{
  assert.equal(project().rows[0].cause,'')
  const known=project((_,s)=>{s.marks[0].candidate={category:'calculation_mismatch'}})
  assert.equal(known.rows[0].cause,'计算结果不符')
  for(const candidate of [{category:'invalid'},{category:'constructor'},false,undefined]){
    assert.throws(()=>project((_,s)=>{s.marks[0].candidate=candidate}),/错因类别无效/)
  }
})
