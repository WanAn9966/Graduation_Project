import {test} from 'node:test'
import assert from 'node:assert/strict'
import {projectReview} from './runtime/shapes.js'
import {loadWorkspace, followRun, createSelection} from './runtime/workspace.js'

const work={work_id:'W',class_id:'C',course_code:'math',title:'作业'}
const inputs={
  work_id:'W',snap_id:'9007199254740995',concepts:{all:'概念甲'},
  points:['p-1','all'].map(point_id=>({
    point_id,question_id:'q',concept_id:'all',prompt:'题干',standard:'2',max_score:'1'
  })),
  submissions:[{sub_id:'01',student_code:'U7'}],
  answers:['all','p-1'].map(point_id=>({
    sub_id:'01',point_id,status:'answered',raw_value:'2.0',process:null
  }))
}
const metrics={
  earned:'0.30',max_score:'2',answered_max:'2',lost:'1.70',blank_max:'0',
  people_coverage:[1,1],point_coverage:[2,2],rate:'15.0'
}
const report={...metrics,by_concept:{all:metrics}}
const draft={
  draft_id:'301',run_id:'22',work_id:'W',snap_id:inputs.snap_id,state:'reviewing',rev:3,events:[],
  report:{...report,by_student:{'01':report}},
  items:inputs.answers.map((a,i)=>({
    ...a,student_code:'U7',score:i?'0.10':'0.2',max_score:'1',initial_score:'1',
    question_id:'q',concept_id:'all',basis:'原判',public_basis:'复核依据',diagnosis:null,
    advice:null,item_rev:3,ok_rev:i?3:null,ever_adjusted:true,trace:{stop:'full_mark'},outcome:'skip'
  }))
}

test('以快照顺序按两个编号关联，优先显示服务端统计和原始十进制文本',()=>{
  const view=projectReview(work,inputs,draft)
  assert.equal(view.stat.total,'0.3')
  assert.equal(view.people.length,1)
  assert.equal(view.people[0].stat.total,'0.3')
  assert.deepEqual(view.rows.map(row=>[row.pointId,row.score,row.ok]),[['p-1','0.1',true],['all','0.2',false]])
  assert.equal(view.rows[0].value,'2.0')
  assert.notEqual(view.rows[1].k,'all')
  assert.notEqual(view.rows[1].q,'all')
  assert.equal(view.catalog.concepts[view.rows[0].k],'概念甲')
})

test('缺字段、跨快照、越界数值和重复定位都阻止呈现',()=>{
  for(const change of [
    d=>delete d.items[0].score, d=>d.items[1].score='NaN',
    d=>d.items[0].point_id='p-1', d=>d.snap_id='8', d=>delete d.report.by_student['01'],
    d=>d.items[1].score='3',d=>d.report.earned='1e999'
  ]){
    const value=structuredClone(draft)
    change(value)
    assert.throws(()=>projectReview(work,inputs,value))
  }
})

test('工作区只取当前快照、已建稿及其来源，保留超大字符串编号',async()=>{
  const data=new Map([
    ['/works/W/workspace',{work,snapshot:{snap_id:inputs.snap_id,work_id:'W',points:2,submissions:1,answers:2},
      latest_run:null,active_draft:{draft_id:'301',run_id:'22',rev:3,state:'reviewing'},
      capabilities:{can_adjust:true,can_import:true}}],
    ['/snapshots/'+inputs.snap_id+'/review-inputs',inputs],
    ['/drafts/301',draft]
  ])
  const state=await loadWorkspace({get:path=>{assert(data.has(path),path);return data.get(path)}},'W')
  assert.equal(state.activeDraftId,'301')
  assert.equal(state.canSwitchIdentity,false)
  assert.equal(state.points.length,2)
  assert.equal(state.view.rows.length,2)
})

test('运行成功或失败后立即停止轮询',async()=>{
  for(const terminal of ['failed','succeeded']){
    const replies=['queued','running',terminal]
    const seen=[]
    await followRun({get:path=>{
      assert.equal(path,'/runs/8')
      assert(replies.length)
      return {run_id:'8',snap_id:'7',state:replies.shift(),total:2,done:0}
    }},'8',{onStep:run=>seen.push(run.state),interval:0})
    assert.deepEqual(seen,['queued','running',terminal])
  }
})

test('教师切换作业后，延迟送达的旧作业不得覆盖当前工作区',async()=>{
  const select=createSelection()
  const applied=[]
  let release
  const old=select.run(()=>new Promise(resolve=>{release=resolve}),item=>applied.push(item))
  await select.run(async()=>'new',item=>applied.push(item))
  release('old')
  await old
  assert.deepEqual(applied,['new'])
})


test('同一快照有复核稿时可以查看新运行，稿件保持原来的分数',async()=>{
  const full={...metrics,earned:'2',lost:'0',rate:'100.0'}
  const fullReport={...full,by_concept:{all:full}}
  const newer={...draft,run_id:'23',state:'succeeded',done:2,total:2,
    marks:draft.items.map(i=>({...i,score:'1',candidate:null})),
    report:{...fullReport,by_student:{'01':fullReport}}}
  delete newer.draft_id
  const values=new Map([
    ['/works/W/workspace',{work,snapshot:{snap_id:inputs.snap_id,work_id:'W',points:2,submissions:1,answers:2},
      latest_run:{run_id:'23',snap_id:inputs.snap_id,state:'succeeded',total:2,done:2},
      active_draft:{draft_id:'301',run_id:'22',rev:3,state:'reviewing'},capabilities:{can_import:true,can_adjust:true}}],
    ['/snapshots/'+inputs.snap_id+'/review-inputs',inputs],['/drafts/301',draft],['/runs/23',newer]
  ])
  const data=await loadWorkspace({get:p=>values.get(p)},'W')
  assert.equal(data.view.stat.total,'0.3')
  assert.equal(data.runView.stat.total,'2')
  assert.equal(data.run.run_id,'23')
})

test('终止轮询后到达的任务状态不能写回',async()=>{
  const controller=new AbortController()
  const seen=[]
  const pending=followRun({get:async()=>{
    controller.abort()
    return {run_id:'1',state:'succeeded',snap_id:'1',done:1,total:1}
  }},'1',{signal:controller.signal,onStep:r=>seen.push(r)})
  await assert.rejects(pending,{name:'AbortError'})
  assert.deepEqual(seen,[])
})


test('服务端明细使用十进制原值判定是否越界，不能被 Number 舍入',()=>{
  const changed=structuredClone(draft)
  changed.items[0].score='1.00000000000000001'
  assert.throws(()=>projectReview(work,inputs,changed))
})

test('缺少一人的反馈或错误的原答定位不能生成教学视图',()=>{
  const wrong=structuredClone(draft)
  wrong.items[0].raw_value='6'
  assert.throws(()=>projectReview(work,inputs,wrong))
  const incomplete=structuredClone(draft)
  delete incomplete.items[0].basis
  assert.throws(()=>projectReview(work,inputs,incomplete))
})

test('空快照不查名单，不轮询，服务端过期响应透传给会话层',async()=>{
  const state=await loadWorkspace({get(path){
    assert.equal(path,'/works/W/workspace')
    return {work,snapshot:null,latest_run:null,capabilities:{can_adjust:false,can_import:true}}
  }},'W')
  assert.equal(state.view,null)
  const expired=Object.assign(new Error('请登录'),{status:401})
  await assert.rejects(loadWorkspace({get:async()=>{throw expired}},'W'),{status:401})
})
