import {computed,onScopeDispose,ref,shallowRef} from 'vue'
import {createHttp} from './http.js'
import {createSelection,followRun,inProgress,loadWorkspace,openDraft,startRun} from './workspace.js'
import {identifier,requireData} from './shapes.js'

export function useWorkspace(){
  const api=createHttp()
  const selection=createSelection(), poll=createSelection()
  const actor=shallowRef(null), ready=ref(false), busy=ref(false)
  const works=shallowRef([]), workId=ref(''), space=shallowRef(null)
  const error=ref(''), message=ref(''), trial=shallowRef(null)
  const retry=shallowRef(null)
  const teacher=computed(()=>actor.value?.role==='teacher')
  const workKey=()=>JSON.stringify(['work',actor.value.user_id,actor.value.class_id])
  const snapshotKey=id=>JSON.stringify(['snapshot',actor.value.user_id,actor.value.class_id,id])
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
    trial.value=null
    message.value=''
  }

  async function restore(reason=''){
    clear()
    busy.value=true
    error.value=reason
    try{
      const user=await api.session()
      ready.value=true
      if(user)await enter(user)
    }catch(e){
      error.value=e.message
    }finally{
      busy.value=false
    }
  }

  async function login(id,password){
    if(busy.value)return
    busy.value=true
    error.value=''
    try{
      const user=await api.login(id,password)
      channel.postMessage('changed')
      await enter(user)
    }catch(e){
      if(e.status===403 || e.status===409)await restore(e.message)
      else error.value=e.message
    }finally{
      busy.value=false
    }
  }

  async function logout(){
    selection.cancel()
    poll.cancel()
    busy.value=true
    try{
      await api.logout()
      await restore()
      channel.postMessage('changed')
    }catch(e){
      clear()
      error.value=e.status===401?'登录已失效，请重新连接':'退出尚未确认，请恢复网络后重新连接并退出。'
      busy.value=false
    }
  }

  async function enter(user){
    let list
    try{
      list=await api.get('/works')
    }catch(e){
      if(e.status!==401)throw e
      clear()
      ready.value=await api.session()===null
      error.value='登录已失效，请重新登录。'
      return
    }
    actor.value=user
    requireData(Array.isArray(list) && list.every(w=>w.work_id && w.class_id===user.class_id && w.title),'作业列表无效')
    works.value=list
    if(!list.length)return
    const last=sessionStorage.getItem(workKey())
    const work=list.find(w=>w.work_id===last)??list[0]
    const snapId=sessionStorage.getItem(snapshotKey(work.work_id))
    await select(work.work_id,snapId===null?undefined:snapId)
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

  async function observe(id,snapId){
    await poll.run(signal=>followRun(api,id,{
      signal,onStep:run=>{
        requireData(run.snap_id===snapId,'任务快照发生变化')
        space.value={...space.value,run}
      }
    }),()=>select(workId.value,snapId,space.value.historical)).catch(fail)
  }

  async function select(id,snapId,historical=snapId!==undefined){
    poll.cancel()
    busy.value=true
    error.value=''
    message.value=''
    trial.value=null
    retry.value=null
    if(workId.value!==id||snapId!==space.value?.snapshot?.snap_id)space.value=null
    workId.value=id
    sessionStorage.setItem(workKey(),id)
    if(!teacher.value){
      busy.value=false
      return
    }
    await selection.run(signal=>loadWorkspace(api,id,{snapId,signal}),data=>{
      if(historical)sessionStorage.setItem(snapshotKey(id),snapId)
      else sessionStorage.removeItem(snapshotKey(id))
      space.value={...data,historical}
      busy.value=false
      if(inProgress(data.run))observe(data.run.run_id,data.snapshot.snap_id)
    }).catch(fail)
  }

  function refresh(){
    if(!workId.value)return restore()
    return select(workId.value,space.value?.historical?space.value.snapshot.snap_id:undefined)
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
      await selection.run(signal=>send(id,signal),async result=>{
        await after(result)
        busy.value=false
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
      await select(id,identifier(saved.snap_id),false)
      if(!error.value)message.value='导入成功，可选择评分项试批或开始全班分析。'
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
      await select(work.work_id,snapshot.snap_id,space.value.historical)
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
      await select(data.work.work_id,data.snapshot.snap_id,data.historical)
      if(!error.value && space.value?.activeDraftId===receipt.draft_id)message.value=correct?'更正稿已创建。':'复核稿已创建。'
    })
  }

  onScopeDispose(()=>{selection.cancel();poll.cancel();channel.close()})
  return {api,actor,ready,busy,error,teacher,works,workId,space,trial,message,retry,
    restore,login,logout,select,refresh,upload,preview,start,createDraft,fail}
}
