import {computed,onScopeDispose,ref,shallowRef} from 'vue'
import {createHttp} from './http.js'
import {createSelection,followRun,inProgress,loadWorkspace,openDraft,startRun} from './workspace.js'
import {identifier,requireData} from './shapes.js'
import {saveItem,confirmItems,publishDraft,checkReviewReceipt} from './commands.js'

export function useWorkspace(){
  const api=createHttp()
  const selection=createSelection(), poll=createSelection()
  const actor=shallowRef(null), ready=ref(false), busy=ref(false)
  const works=shallowRef([]), workId=ref(''), space=shallowRef(null)
  const error=ref(''), message=ref(''), trial=shallowRef(null)
  const retry=shallowRef(null), reviewStale=ref(false)
  const teacher=computed(()=>actor.value?.role==='teacher')
  const workKey=()=>JSON.stringify(['work',actor.value.user_id,actor.value.class_id])
  const snapshotKey=id=>JSON.stringify(['snapshot',actor.value.user_id,actor.value.class_id,id])
  const runKey=id=>JSON.stringify(['run',actor.value.user_id,actor.value.class_id,id])
  let sessionRequest, expectedSessionLogin, writingSession=false, restorePending=false
  // Only signal a session change. Each tab must fetch its own authorized identity.
  const channel=new BroadcastChannel('zhixu-session')
  channel.onmessage=()=>restore()

  function clear(){
    selection.cancel()
    poll.cancel()
    actor.value=null
    space.value=null
    works.value=[]
    workId.value=''
    ready.value=false
    retry.value=null
    reviewStale.value=false
    trial.value=null
    message.value=''
  }

  function beginSession(){
    sessionRequest?.abort()
    sessionRequest=new AbortController()
    busy.value=true
    return sessionRequest.signal
  }

  async function writeSession(send){
    writingSession=true
    try{return await send()}
    finally{writingSession=false}
  }

  async function restore(reason='',expectedLogin=expectedSessionLogin){
    // A read can supersede another read, but must wait for a pending cookie change.
    if(writingSession){
      restorePending=true
      return
    }
    restorePending=false
    expectedSessionLogin=expectedLogin
    const signal=beginSession()
    clear()
    error.value=reason
    try{
      const user=await api.session(signal)
      signal.throwIfAborted()
      expectedSessionLogin=undefined
      const sessionConfirmed=expectedLogin===false?!user:user?.user_id===expectedLogin
      if(expectedLogin!==undefined&&sessionConfirmed){
        channel.postMessage('changed')
        error.value=''
      }
      if(user){
        await enter(user,signal)
        if(!signal.aborted&&typeof expectedLogin==='string'&&!sessionConfirmed){
          error.value='当前会话已切换为 '+user.user_id+'，请核对账号。'
        }
      }else ready.value=true
    }catch(e){
      if(!signal.aborted)error.value=e.message
    }finally{
      if(!signal.aborted)busy.value=false
    }
  }

  async function login(id,password){
    if(busy.value)return
    const signal=beginSession()
    error.value=''
    let user
    try{
      user=await writeSession(()=>api.login(id,password,signal))
      signal.throwIfAborted()
      channel.postMessage('changed')
      if(restorePending)await restore()
      else{
        ready.value=false
        await enter(user,signal)
      }
    }catch(e){
      if(signal.aborted)return
      const uncertain=!user&&(e.status===undefined||e.status>=500||(e.status>=200&&e.status<300))
      if(uncertain)await restore(e.message,id)
      else if(restorePending||!user&&(e.status===403||e.status===409))await restore(e.message)
      else error.value=e.message
    }finally{
      if(!signal.aborted)busy.value=false
    }
  }

  async function logout(){
    if(writingSession||!actor.value)return
    const signal=beginSession()
    clear()
    error.value=''
    try{
      await writeSession(()=>api.logout(signal))
      signal.throwIfAborted()
      channel.postMessage('changed')
      await restore()
    }catch(e){
      if(!signal.aborted)await restore('退出尚未确认，请重新连接后检查当前账号。',false)
    }finally{
      if(!signal.aborted)busy.value=false
    }
  }

  async function enter(user,signal){
    let list
    try{
      list=await api.get('/works',signal)
    }catch(e){
      signal.throwIfAborted()
      if(e.status!==401)throw e
      clear()
      const current=await api.session(signal)
      signal.throwIfAborted()
      ready.value=current===null
      error.value='登录已失效，请重新登录。'
      return
    }
    signal.throwIfAborted()
    requireData(Array.isArray(list) && list.every(w=>w.work_id && w.class_id===user.class_id && w.title),'作业列表无效')
    actor.value=user
    works.value=list
    if(!list.length)return
    const last=sessionStorage.getItem(workKey())
    const work=list.find(w=>w.work_id===last)??list[0]
    const snapId=sessionStorage.getItem(snapshotKey(work.work_id))
    const storedRun=sessionStorage.getItem(runKey(work.work_id))
    const saved=storedRun?storedRun.split(':'):null
    const pinned=saved?.length===2&&saved.every(id=>/^[1-9]\d{0,18}$/.test(id))
      ?{snapId:saved[0],runId:saved[1]}:undefined
    const requestedSnap=snapId??pinned?.snapId
    await select(work.work_id,requestedSnap,requestedSnap!==undefined,pinned)
  }

  function fail(e){
    if(e.status===401){
      restore('登录已失效，请重新登录。')
      return
    }
    if(e.status===403||e.status===404)space.value=null
    error.value=e.message
    busy.value=false
  }

  async function observe(work,runId,snapId,historical){
    await poll.run(signal=>followRun(api,runId,{
      signal,onStep:run=>{
        requireData(run.snap_id===snapId,'任务快照发生变化')
        space.value={...space.value,run}
      }
    }),()=>select(work,snapId,historical)).catch(fail)
  }

  let selectedRun
  async function select(id,snapId,historical=snapId!==undefined,pinnedRun){
    const switchingWork=workId.value!==id
    if(switchingWork&&workId.value)sessionStorage.removeItem(runKey(workId.value))
    if(switchingWork||(snapId!==undefined && snapId!==selectedRun?.snapId))selectedRun=undefined
    if(pinnedRun){
      selectedRun=pinnedRun
      sessionStorage.setItem(runKey(id),pinnedRun.snapId+':'+pinnedRun.runId)
    }
    const runSelection=selectedRun
    poll.cancel()
    busy.value=true
    error.value=''
    message.value=''
    trial.value=null
    retry.value=null
    if(switchingWork||(snapId!==undefined && snapId!==space.value?.snapshot?.snap_id))space.value=null
    workId.value=id
    sessionStorage.setItem(workKey(),id)
    if(!teacher.value){
      busy.value=false
      return
    }
    return selection.run(signal=>loadWorkspace(api,id,{snapId,runSelection,signal}),data=>{
      if(runSelection && data.snapshot?.snap_id!==runSelection.snapId)selectedRun=undefined
      if(!selectedRun)sessionStorage.removeItem(runKey(id))
      if(historical)sessionStorage.setItem(snapshotKey(id),snapId)
      else sessionStorage.removeItem(snapshotKey(id))
      space.value={...data,historical}
      reviewStale.value=false
      busy.value=false
      if(inProgress(data.run))observe(id,data.run.run_id,data.snapshot.snap_id,historical)
      return space.value
    }).catch(async e=>{
      if(!e.missingSelection){
        fail(e)
        return
      }
      sessionStorage.removeItem(runKey(id))
      selectedRun=undefined
      const missingRun=e.missingSelection==='run'
      if(!missingRun)sessionStorage.removeItem(snapshotKey(id))
      const loaded=missingRun?await select(id,snapId,historical):await select(id)
      if(loaded&&space.value===loaded)message.value='原先查看的记录已不可用，已加载可访问的工作区。'
    })
  }

  function refresh(){
    if(!workId.value)return restore()
    const data=space.value
    if(selectedRun)return select(workId.value,selectedRun.snapId,data?.historical??true)
    return select(workId.value,data?.historical?data.snapshot.snap_id:undefined)
  }

  function latest(){
    sessionStorage.removeItem(runKey(workId.value))
    selectedRun=undefined
    return select(workId.value)
  }

  // An interrupted write is retried with its original request ID and payload.
  function command(send,after){
    if(busy.value||inProgress(space.value?.run))return
    const id=crypto.randomUUID()
    const repeat=async()=>{
      busy.value=true
      retry.value=null
      error.value=''
      message.value=''
      await selection.run(signal=>send(id,signal),async (result,signal)=>{
        await after(result)
        if(!signal.aborted)busy.value=false
      }).catch(e=>{
        if(e.status===undefined||e.status>=500||(e.status>=200&&e.status<300))retry.value=repeat
        fail(e)
      })
    }
    return repeat()
  }

  function upload(file){
    const id=workId.value
    return command(async(request,signal)=>api.importPacket(id,await file.text(),request,signal),async saved=>{
      requireData(saved.work_id===id,'导入收据与作业不一致')
      const loaded=await select(id,identifier(saved.snap_id),false)
      if(loaded&&space.value===loaded)message.value='导入成功，可选择评分项试批或开始全班分析。'
    })
  }

  function preview(key){
    const snap=space.value.snapshot.snap_id
    trial.value=null
    return command((_,signal)=>api.post('/snapshots/'+snap+'/preview',{items:[key]},signal),result=>{
      const row=result.items[0]
      requireData(result.snap_id===snap && row?.sub_id===key.sub_id && row.point_id===key.point_id,
        '试批结果与选择不一致')
      trial.value=row
    })
  }

  function start(mode){
    const {snapshot,work}=space.value
    const strategy=mode==='replay'?'assisted':'rule_only'
    return command((id,signal)=>startRun(api,snapshot.snap_id,strategy,mode,id,signal),async result=>{
      requireData(result.snap_id===snapshot.snap_id && result.state==='queued','运行收据与请求不一致')
      await select(work.work_id,snapshot.snap_id,true,
        {snapId:snapshot.snap_id,runId:identifier(result.run_id)})
    })
  }

  function createDraft(correct=false){
    const data=space.value
    const args=correct?{baseDraftId:data.release.draft_id}:{runId:data.run.run_id}
    if(!correct && (data.activeDraftId||data.otherDraftId)){
      if(!window.confirm('替换后，当前复核稿将归档，已有修订只保留在旧稿中。确定按本次初判新建复核稿吗？'))return
      args.replaceDraftId=data.activeDraftId||data.otherDraftId
      args.expectedRev=data.activeDraftId?data.draft.rev:data.otherRev
    }
    return command((id,signal)=>openDraft(api,data.work.work_id,args,id,signal),async receipt=>{
      const loaded=await select(data.work.work_id,data.snapshot.snap_id,data.historical)
      if(loaded&&space.value===loaded&&loaded.activeDraftId===receipt.draft_id)message.value=correct?'更正稿已创建。':'复核稿已创建。'
    })
  }

  async function reviewWrite(op,target,payload){
    const origin=space.value
    if(!teacher.value||busy.value||reviewStale.value||inProgress(origin?.run)||
      !origin?.activeDraftId||origin.activeDraftId!==target.draftId){
      return {ok:false,error:'当前复核稿已变化，请重新打开。'}
    }
    const identity=actor.value
    const {draftId,rev}=target
    const requestId=target.requestId??crypto.randomUUID()
    const reload=()=>select(origin.work.work_id,origin.snapshot.snap_id,origin.historical)
    const scopeStillOpen=()=>actor.value===identity&&workId.value===origin.work.work_id&&
      space.value?.snapshot?.snap_id===origin.snapshot.snap_id
    error.value=''
    message.value=''
    busy.value=true
    try{
      return await selection.run(signal=>{
        if(op==='save')return saveItem(api,draftId,rev,requestId,payload,signal)
        if(op==='publish')return publishDraft(api,draftId,rev,requestId,signal)
        return confirmItems(api,draftId,rev,requestId,payload.scope,payload.items,signal)
      },async receipt=>{
        checkReviewReceipt(receipt,op,target,payload,origin)
        reviewStale.value=true
        const loaded=await reload()
        if(actor.value===identity&&workId.value===origin.work.work_id){
          return {ok:true,receipt,needsReload:!loaded}
        }
        return {ok:false,error:'服务器已确认操作。请重新打开原作业核对结果。'}
      })??{ok:false,error:'页面已切换，请重新查看复核稿。'}
    }catch(e){
      if(e.status===409){
        const loaded=await reload()
        return {ok:false,conflict:true,error:e.message,currentDraft:loaded?.draft}
      }
      if(e.status===401||e.status===403||e.status===404){
        if(e.status===401)fail(e)
        else await reload()
        return {ok:false,error:e.message}
      }
      if(scopeStillOpen())busy.value=false
      const uncertain=e.status===undefined||e.status>=500||e.status>=200&&e.status<300
      return {ok:false,error:e.message,...(uncertain?{requestId}:{})}
    }
  }

  onScopeDispose(()=>{sessionRequest?.abort();selection.cancel();poll.cancel();channel.close()})
  return {api,actor,ready,busy,error,teacher,works,workId,space,trial,message,retry,reviewStale,
    restore,login,logout,select,refresh,latest,upload,preview,start,createDraft,reviewWrite,fail}
}
