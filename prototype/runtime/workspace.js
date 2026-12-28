import {identifier,projectReview,requireData,validateInputs} from './shapes.js'

const pathFor=id=>'/works/'+encodeURIComponent(identifier(id))
export const inProgress=run=>run?.state==='queued'||run?.state==='running'

export function createSelection(){
  let current
  function cancel(){
    current?.abort()
  }
  async function run(load,apply){
    cancel()
    const request=new AbortController()
    current=request
    try{
      const result=await load(request.signal)
      if(!request.signal.aborted)return await apply(result,request.signal)
    }catch(error){
      if(!request.signal.aborted)throw error
    }
  }
  return {run,cancel}
}

function checkRun(run){
  identifier(run.run_id)
  identifier(run.snap_id)
  requireData((inProgress(run)||run.state==='succeeded'||run.state==='failed') &&
    Number.isSafeInteger(run.total)&&run.total>0 && Number.isSafeInteger(run.done) &&
    run.done>=0 && run.done<=run.total,'运行进度无效')
  return run
}

function wait(interval,signal){
  return new Promise((resolve,reject)=>{
    signal?.throwIfAborted()
    const timer=setTimeout(()=>{
      signal?.removeEventListener('abort',cancel)
      resolve()
    },interval)
    function cancel(){
      clearTimeout(timer)
      reject(signal.reason)
    }
    signal?.addEventListener('abort',cancel,{once:true})
  })
}

export async function followRun(transport,id,{onStep,signal,interval=1000}){
  const path='/runs/'+encodeURIComponent(identifier(id))
  while(true){
    signal?.throwIfAborted()
    const run=checkRun(await transport.get(path,signal))
    signal?.throwIfAborted()
    requireData(run.run_id===id,'运行编号不匹配')
    onStep(run)
    if(!inProgress(run))return run
    await wait(interval,signal)
  }
}

async function readSelection(transport,path,signal,selection){
  try{
    return await transport.get(path,signal)
  }catch(error){
    if(error.status===404&&selection)error.missingSelection=selection
    throw error
  }
}

export async function loadWorkspace(transport,workId,{snapId,runSelection,signal}={}){
  const base=pathFor(workId)
  const query=snapId===undefined?'':'?snap_id='+encodeURIComponent(identifier(snapId))
  const data=await readSelection(transport,base+'/workspace'+query,signal,snapId===undefined?null:'snapshot')
  const {work,snapshot,capabilities,latest_run:latestRun,active_draft:active,current_release:release}=data
  requireData(work?.work_id===workId && work.title && work.course_code && work.class_id &&
    typeof capabilities?.can_import==='boolean' && typeof capabilities.can_adjust==='boolean' &&
    snapshot!==undefined && latestRun!==undefined,'缺少作业或权限信息')
  const state={work,snapshot,capabilities,run:latestRun,release,historical:snapId!==undefined,canSwitchIdentity:false,
    activeDraftId:active?identifier(active.draft_id):null,view:null,points:[]}
  if(snapshot===null){
    requireData(!snapId && latestRun===null && !active && !release,'空作业仍引用历史结果')
    return state
  }
  const sid=identifier(snapshot.snap_id)
  requireData(snapshot.work_id===workId && (snapId===undefined||sid===snapId),'快照不匹配')
  let details
  if(runSelection?.snapId===sid && runSelection.runId!==latestRun?.run_id){
    const id=identifier(runSelection.runId)
    details=checkRun(await readSelection(transport,'/runs/'+encodeURIComponent(id),signal,'run'))
    requireData(details.run_id===id && details.work_id===workId,'运行与作业不符')
    state.run=details
  }
  const run=state.run
  if(run)requireData(checkRun(run).snap_id===sid,'运行与快照不符')
  const inputs=await transport.get('/snapshots/'+encodeURIComponent(sid)+'/review-inputs',signal)
  validateInputs(work,snapshot,inputs)
  state.inputs=inputs
  state.points=inputs.points
  const selected=active||(release?.snap_id===sid?release:null)
  if(selected){
    const source=await transport.get('/drafts/'+encodeURIComponent(identifier(selected.draft_id)),signal)
    requireData(source.draft_id===selected.draft_id && source.run_id===selected.run_id &&
      source.rev===selected.rev && source.state===(active?active.state:'published'),
      '稿件刚刚发生变化')
    state.draft=source
    state.view=projectReview(work,inputs,source)
  }
  if(run?.state==='succeeded' && run.run_id!==selected?.run_id){
    const source=details??await transport.get('/runs/'+encodeURIComponent(run.run_id),signal)
    requireData(source.run_id===run.run_id && source.state==='succeeded','运行状态不符')
    state.run=source
    const initial=projectReview(work,inputs,source)
    if(selected)state.runView=initial
    else state.view=initial
  }
  // A newer import can coexist with a draft on an earlier snapshot.
  if(!active && !release){
    const other=await transport.get(base+'/drafts/active',signal)
    if(other.draft_id!==null){
      requireData(other.work_id===workId && other.snap_id!==sid,'稿件刚刚发生变化')
      state.otherDraft=identifier(other.snap_id)
      state.otherDraftId=identifier(other.draft_id)
      state.otherRev=other.rev
    }
  }
  return state
}

export function startRun(transport,snapshotId,strategy,mode,requestId,signal){
  requireData((strategy==='rule_only'&&mode==='off')||(strategy==='assisted'&&mode==='replay'),
    '仅能选择规则分析或已授权的模拟回放')
  return transport.post('/runs',{request_id:requestId,snap_id:identifier(snapshotId),
    purpose:'official',strategy,mode},signal)
}

export function openDraft(transport,workId,{runId,baseDraftId,replaceDraftId,expectedRev},requestId,signal){
  const command={request_id:requestId}
  if(baseDraftId!==undefined){
    command.base_draft_id=identifier(baseDraftId)
  }else{
    command.run_id=identifier(runId)
    if(replaceDraftId!==undefined){
      command.replace_draft_id=identifier(replaceDraftId)
      command.expected_rev=expectedRev
    }
  }
  return transport.post(pathFor(workId)+'/drafts',command,signal)
}
