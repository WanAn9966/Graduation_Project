import {test} from 'node:test'
import assert from 'node:assert/strict'
import {setImmediate} from 'node:timers/promises'
import {effectScope} from 'vue'
import {useWorkspace} from './runtime/useWorkspace.js'

function instance(t){
  const storage=globalThis.sessionStorage
  const values=new Map()
  globalThis.sessionStorage={
    setItem:(key,value)=>values.set(key,value),
    removeItem:key=>values.delete(key),
    getItem:key=>values.get(key)??null
  }
  const scope=effectScope()
  t.after(()=>{
    scope.stop()
    globalThis.sessionStorage=storage
  })

  return scope.run(useWorkspace)
}

test('后台同时开始其他分析时，本次回执确定轮询、初判和建稿来源',async t=>{
  const state=instance(t)
  const work={work_id:'W',title:'作业',class_id:'C',course_code:'math'}
  const otherWork={...work,work_id:'W2'}
  const snapshot={snap_id:'1',work_id:'W',points:1,submissions:1,answers:1}
  const inputs={work_id:'W',snap_id:'1',concepts:{C:'概念'},
    points:[{point_id:'P',question_id:'Q',concept_id:'C',prompt:'题干',standard:'2',max_score:'1'}],
    submissions:[{sub_id:'S',student_code:'U'}],
    answers:[{sub_id:'S',point_id:'P',status:'answered',raw_value:'2',process:null}]}
  const queued={work_id:'W',snap_id:'1',run_id:'11',state:'queued',total:1,done:0}
  const latest={...queued,run_id:'12'}
  const metrics={earned:'1',max_score:'1',answered_max:'1',lost:'0',blank_max:'0',
    point_coverage:[1,1],people_coverage:[1,1],rate:'100'}
  const personal={...metrics,by_concept:{C:metrics}}
  const finished={...queued,state:'succeeded',done:1,report:{...personal,by_student:{S:personal}},
    marks:[{...inputs.answers[0],student_code:'U',question_id:'Q',concept_id:'C',score:'1',
      max_score:'1',basis:'分值依据',candidate:null,outcome:'skip',trace:{stop:'full_mark',mode:'off',events:[],model_calls:0,method_checks:0}}]}
  const terminal=Promise.withResolvers()
  let reads=0
  const workspace={work,snapshot,latest_run:latest,capabilities:{can_import:true,can_adjust:true}}
  let runMissing=false, laterSnapshot=false
  state.api.session=async()=>({user_id:'T',class_id:'C',role:'teacher'})
  state.api.get=async path=>{
    switch(path){
      case '/works': return [work,otherWork]
      case '/works/W/workspace':
        return laterSnapshot?{...workspace,snapshot:{...snapshot,snap_id:'2'},latest_run:null}:workspace
      case '/works/W/workspace?snap_id=1': return workspace
      case '/works/W2/workspace': return {...workspace,work:otherWork,snapshot:null,latest_run:null}
      case '/snapshots/1/review-inputs': return inputs
      case '/works/W/drafts/active': return {draft_id:null}
      case '/runs/11':
        if(runMissing)throw Object.assign(new Error('历史运行不可访问'),{status:404})
        return ++reads===1?queued:terminal.promise
      case '/runs/12': return latest
      default: assert.fail(path)
    }
  }
  let draftRun
  state.api.post=async (path,body)=>{
    if(path==='/runs')return {run_id:'11',snap_id:'1',state:'queued'}
    assert.equal(path,'/works/W/drafts')
    draftRun=body.run_id
    return {draft_id:'31',run_id:draftRun,rev:1,state:'reviewing'}
  }
  state.actor.value={user_id:'T',class_id:'C',role:'teacher'}
  state.workId.value='W'
  state.space.value={work,snapshot,historical:false}

  await state.start('off')
  assert.equal(state.space.value.run.run_id,'11')
  terminal.resolve(finished)
  await setImmediate()
  assert.equal(state.space.value.run.run_id,'11')
  assert.equal(state.space.value.view.stat.total,'1')
  await state.refresh()
  assert.equal(state.space.value.run.run_id,'11')
  await state.createDraft()
  assert.equal(draftRun,'11')
  laterSnapshot=true
  await state.restore()
  assert.equal(state.space.value.snapshot.snap_id,'1')
  assert.equal(state.space.value.run.run_id,'11')
  runMissing=true
  await state.refresh()
  assert.equal(state.space.value.snapshot.snap_id,'1')
  assert.equal(state.space.value.run.run_id,'12')
  state.space.value=null
  laterSnapshot=false
  await state.select('W2')
  assert.equal(state.space.value.work.work_id,'W2')
  await state.select('W')
  assert.equal(state.space.value.run.run_id,'12')
})

test('刷新同一作业时等待响应期间保留已加载的看板与快照',async t=>{
  const state=instance(t)
  const work={work_id:'W',title:'作业',class_id:'C',course_code:'math'}
  const current={work,snapshot:{snap_id:'1'},historical:false,view:{people:[]}}
  state.actor.value={user_id:'T',class_id:'C',role:'teacher'}
  state.workId.value='W'
  state.space.value=current
  state.api.get=async()=>({work,snapshot:null,latest_run:null,capabilities:{can_import:true,can_adjust:true}})
  const loading=state.refresh()
  assert.equal(state.space.value,current)
  await loading
  assert.equal(state.space.value.snapshot,null)
})


test('旧导入回执的详情请求结束时不能释放另一个作业的加载状态',async t=>{
  const state=instance(t)
  const old=Promise.withResolvers()
  const newer=Promise.withResolvers()
  state.actor.value={user_id:'T',class_id:'C',role:'teacher'}
  state.workId.value='W'
  state.api.importPacket=async()=>({work_id:'W',snap_id:'1'})
  state.api.get=path=>path.includes('/works/W2/')?newer.promise:old.promise
  const importing=state.upload(new Blob(['{}']))
  await setImmediate()
  const switching=state.select('W2')
  old.resolve({})
  await importing
  assert.equal(state.busy.value,true)
  assert.equal(state.message.value,'')
  newer.resolve({
    work:{work_id:'W2',title:'另一个作业',class_id:'C',course_code:'math'},
    snapshot:null,latest_run:null,capabilities:{can_import:true,can_adjust:true}
  })
  await switching
  assert.equal(state.busy.value,false)
  assert.equal(state.space.value.work.work_id,'W2')
})
