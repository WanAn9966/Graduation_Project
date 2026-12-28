<script setup>
import {computed,ref,shallowRef,reactive,watch,onMounted,onBeforeUnmount,nextTick,defineAsyncComponent} from 'vue'
import {Origami,LayoutDashboard,ChartColumn,Inbox,BookOpen,FolderOpen,LogOut,
        ArrowRight,RefreshCw,Workflow,X,FileCheck2} from 'lucide-vue-next'
import {useWorkspace} from './runtime/useWorkspace.js'
import {inProgress} from './runtime/workspace.js'
import {queueRows} from './workflow.js'
import SessionForm from './SessionForm.vue'
import ImportPanel from './ImportPanel.vue'
import TeacherDesk from './TeacherDesk.vue'
import PublicReport from './PublicReport.vue'
import ConnectedReview from './ConnectedReview.vue'
import ReviewEditDialog from './ReviewEditDialog.vue'
import {confirmableBatch} from './runtime/commands.js'

const Board=defineAsyncComponent(()=>import('./Board.vue'))

const {api,actor,teacher,works,workId,space,busy,ready,error,message,trial,retry,reviewStale,restore,
  login,logout,select,refresh,latest,upload,preview,start,createDraft,reviewWrite,fail}=useWorkspace()
const nav=[
  {key:'home',name:'工作台',icon:LayoutDashboard},
  {key:'board',name:'学情看板',icon:ChartColumn},
  {key:'review',name:'作答复核',icon:Inbox},
  {key:'student',name:'学习反馈',icon:BookOpen}
]
const page=ref('home'),panel=ref(false),trace=ref(),head=ref(),trigger=ref()
let panelOpener
const selected=ref(null),kind=ref('all'),previewStudent=ref(null)
const reviewAction=ref(), reviewModal=ref(), reviewStatus=ref(''), reviewError=ref('')
const historyDialog=ref(), previewDraftStudent=ref('')
const draftPreview=computed(()=>view.value?.people.find(person=>person.student===previewDraftStudent.value))
const itemHistory=computed(()=>draft.value?.events.filter(event=>event.action==='edit'&&
  event.params.sub_id===current.value?.subId&&event.params.point_id===current.value?.pointId)??[])
const boardSelection=reactive({student:null,band:null})
const filters=reactive({mode:'pending',question:'all',term:''})
const showRun=ref(false),offline=ref(!navigator.onLine)
const viewingRun=computed(()=>showRun.value&&Boolean(space.value?.runView))
const view=computed(()=>viewingRun.value?space.value.runView:space.value?.view)
const viewScope=computed(()=>view.value?JSON.stringify([workId.value,space.value.snapshot.snap_id]):null)
const pending=computed(()=>view.value?view.value.rows.filter(r=>!r.ok):[])
const draft=computed(()=>viewingRun.value?null:space.value?.draft)
const writable=computed(()=>teacher.value&&Boolean(draft.value?.draft_id)&&
  draft.value.draft_id===space.value.activeDraftId&&!reviewStale.value&&!inProgress(space.value.run))
const normalRows=computed(()=>writable.value?confirmableBatch(pending.value):[])
const stepLabel=computed(()=>{
  if(!writable.value)return '查看评分'
  if(pending.value.length)return '继续复核'
  if(draft.value.checks.can_publish)return '发布反馈'
  return '确认整稿'
})
const editSession=shallowRef(null)
const editingItem=computed(()=>editSession.value?.row.id)
const filtered=computed(()=>{
  if(!view.value)return []
  const rows=queueRows(view.value.rows,view.value.people,filters)
  const opened=view.value.rows.find(r=>r.id===editingItem.value)
  return opened&&!rows.some(r=>r.id===opened.id)?[opened,...rows]:rows
})
const current=computed(()=>filtered.value.find(r=>r.id===selected.value)??filtered.value[0])
const state=computed(()=>({
  published:space.value?.release?.snap_id===space.value?.snapshot?.snap_id && Boolean(space.value?.release),
  version:space.value?.release?.release_no,
  locked:!viewingRun.value&&space.value?.draft?.state==='published',
  initial:viewingRun.value||!space.value?.draft
}))
const edition=computed(()=>{
  const draft=space.value?.draft
  if(!draft||viewingRun.value)return '运行 '+space.value.run.run_id+' · 初判'
  if(draft.state==='published')return '第 '+draft.release_no+' 版已发布'
  return '修订 '+draft.rev+(draft.state==='confirmed'?' · 已确认':' · 复核中')
})
const work=computed(()=>works.value.find(w=>w.work_id===workId.value))
const person=computed(()=>view.value?.people.find(p=>p.student===previewStudent.value))
const steps={load:'读取快照',score:'计算分数',verify:'核对初判',diagnose:'分析作答',persist:'保存报告'}
const stops={
  blank:'未作答',full_mark:'已得满分',full_credit:'已得满分',no_process:'没有解题过程',
  rule_hit:'规则证据通过核对',model_off:'仅规则分析，请教师核对',accepted:'候选通过独立核验',
  model_withdrew:'模型已撤回候选',model_deferred:'证据不足，转人工',no_match:'未匹配方法',
  timeout:'诊断超时，保留初判',budget_exhausted:'预算已耗尽',not_authorized:'材料未获授权',
  replay_unavailable:'没有匹配的回放材料',context_conflict:'原文语境与候选冲突'
}

const actions={
  score:'按评分规则判分',diagnose_rule:'匹配诊断规则',check_rule_candidate:'核实规则证据',
  compare_method:'比对解题方法',propose:'提出错因建议',verify_candidate:'独立核验',
  withdraw:'主动撤回',defer:'放弃判断',plan:'第一轮决策',review:'第二轮决策',stop:'结束分析'
}
const statuses={
  verified:'已核对',miss:'未命中',hit:'已命中',denied:'已拦截',requested:'请求取证',
  matched:'匹配',proposed:'已提出',accepted:'核验通过',rejected:'未通过',
  uncertain:'无法确定',not_adopted:'未实际采用',conflict:'证据冲突'
}
function eventStatus(event){
  if(event.action==='stop')return stops[event.status]||event.status
  return statuses[event.status]||stops[event.status]||event.status
}

function route(){
  if(!actor.value)return
  const key=location.hash.slice(1)
  const target=teacher.value?(nav.find(n=>n.key===key)??nav[0]):nav[3]
  if(page.value!==target.key){
    panel.value=false
    trace.value?.close()
    historyDialog.value?.close()
    closeReviewAction()
  }
  page.value=target.key
  if(location.hash!=='#'+target.key)history.replaceState(null,'','#'+target.key)
  document.title=target.name+' · 知序'
}
function go(key){
  if(key==='student' && teacher.value){
    previewStudent.value=page.value==='board'?boardSelection.student:current.value?.student
    if(!previewStudent.value && view.value)previewStudent.value=view.value.people[0].student
  }
  if(location.hash!=='#'+key)location.hash=key
  route()
  window.scrollTo(0,0)
  nextTick(()=>head.value?.focus({preventScroll:true}))
}
function reset(data){
  Object.assign(filters,{mode:data?.rows.some(r=>!r.ok)?'pending':'all',question:'all',term:''})
  selected.value=null
  kind.value='all'
  const first=data?.people[0].student
  Object.assign(boardSelection,{band:null,student:first})
  previewStudent.value=first
}
function review(id){
  Object.assign(filters,{mode:'all',term:'',question:'all'})
  selected.value=id
  go('review')
}
function board(key='all'){
  kind.value=key
  boardSelection.band=null
  go('board')
}
function feedback(student){
  go('student')
  previewStudent.value=student
}
function next(){
  if(!writable.value){
    go('review')
    return
  }
  if(pending.value.length){
    Object.assign(filters,{mode:'pending',question:'all',term:''})
    selected.value=null
    go('review')
    return
  }
  openReviewAction(draft.value.checks.can_publish?'publish':'all')
}

const reviewTarget=()=>({draftId:draft.value.draft_id,rev:draft.value.rev})
function itemKey(row){return {sub_id:row.subId,point_id:row.pointId}}
const actionTitles={single:'确认评分项',batch:'批量确认',all:'确认整稿',publish:'发布学习反馈'}
function showFailure(result){
  reviewError.value=result.conflict?'稿件已更新，请核对当前修订后重试。'+result.error:result.error
}

function openReviewAction(kind,row){
  if(!writable.value||busy.value)return
  const rows=kind==='single'?[row]:kind==='batch'?normalRows.value:[]
  if(kind==='batch'&&!rows.length)return
  reviewError.value=''
  previewDraftStudent.value=current.value?.student??view.value.people[0].student
  reviewAction.value={...reviewTarget(),kind,items:rows.map(itemKey),count:rows.length}
  nextTick(()=>reviewModal.value?.showModal())
}
function closeReviewAction(force=false){
  if(busy.value&&!force)return
  reviewAction.value=null
  reviewModal.value?.close()
}

async function applyReviewAction(){
  const action=reviewAction.value
  if(!action||busy.value||!writable.value)return
  const {kind,items}=action
  reviewError.value=''
  const result=await reviewWrite(kind==='publish'?'publish':'confirm',action,{scope:kind,items})
  if(reviewAction.value!==action)return
  if(result.ok){
    reviewStatus.value=kind==='publish'?'已发布第 '+result.receipt.release_no+' 版。':
      kind==='all'?'整稿已确认。':'已确认 '+items.length+' 个评分项。'
    if(result.needsReload)reviewStatus.value+='请重新加载工作区查看最新状态。'
    closeReviewAction(true)
  }else{
    showFailure(result)
    if(result.requestId)reviewAction.value={...action,requestId:result.requestId}
    else closeReviewAction(true)
  }
}

async function accept(row){
  if(!writable.value||busy.value||row.ok)return
  reviewError.value=''
  const target=reviewTarget()
  const later=filtered.value.slice(filtered.value.findIndex(item=>item.id===row.id)+1).find(item=>!item.ok)
  const result=await reviewWrite('confirm',target,{scope:'single',items:[itemKey(row)]})
  if(result.ok){
    if(later)selected.value=later.id
    reviewStatus.value='该评分项已确认。'+(result.needsReload?'请重新加载工作区查看最新状态。':'')
  }else if(result.requestId){
    reviewAction.value={...target,kind:'single',items:[itemKey(row)],count:1,requestId:result.requestId}
    showFailure(result)
    nextTick(()=>reviewModal.value?.showModal())
  }else showFailure(result)
}

const editingScope=computed(()=>{
  const session=editSession.value
  return Boolean(session&&session.actor===actor.value&&session.work===workId.value&&
    session.snap===space.value?.snapshot?.snap_id&&session.draft.draft_id===draft.value?.draft_id)
})
const editedRow=computed(()=>editingScope.value
  ?view.value?.rows.find(row=>row.id===editSession.value.row.id)??editSession.value.row
  :editSession.value?.row)

async function saveChange(change,rev,requestId){
  const session=editSession.value
  if(!writable.value||!editingScope.value||session.row.subId!==change.sub_id||session.row.pointId!==change.point_id)
    return {ok:false,error:'当前复核稿已变化，请重新打开。'}
  const result=await reviewWrite('save',{draftId:session.draft.draft_id,rev,requestId},change)
  if(result.ok)reviewStatus.value=result.receipt.impact
    ? '评分项 '+result.receipt.impact.score.join(' → ')+' 分，班级 '+result.receipt.impact.class_earned.join(' → ')+' 分。'
    : '修订已保存，请核对确认状态。'
  if(result.ok&&result.needsReload)reviewStatus.value+='请重新加载工作区查看最新状态。'
  return result
}

function locateBlocker(item){
  const row=view.value?.rows.find(r=>r.subId===item.sub_id&&r.pointId===item.point_id)
  closeReviewAction()
  if(row)review(row.id)
}
function openPanel(event){
  panelOpener=event?.currentTarget
  panel.value=true
}
function closePanel(){
  panel.value=false
  nextTick(()=>(panelOpener?.isConnected?panelOpener:trigger.value)?.focus())
}
function showResult(initial){
  showRun.value=initial
  panel.value=false
  go('home')
}
function openEdit(row,event){
  if(!writable.value||busy.value||editSession.value)return
  selected.value=row.id
  editSession.value={row,draft:draft.value,snap:space.value.snapshot.snap_id,work:workId.value,
    actor:actor.value,opener:event.currentTarget}
}
function closeEdit(){
  const opener=editSession.value?.opener
  editSession.value=null
  nextTick(()=>(opener?.isConnected?opener:head.value)?.focus())
}
async function reloadEditor(){
  const session=editSession.value
  if(!session||session.actor!==actor.value||workId.value!==session.work)
    return {ok:false,error:'当前作业已切换，请重新打开原复核稿。'}
  const data=await select(session.work,session.snap,space.value?.historical??true)
  return data?{ok:true}:{ok:false,error:error.value}
}
watch(()=>draft.value?.draft_id,()=>{
  closeReviewAction(true)
})
function showTrace(){
  if(current.value)trace.value.showModal()
}
function openDeskDetail(name){
  if(name==='history'&&draft.value)historyDialog.value.showModal()
  else showTrace()
}
watch(viewScope,()=>{
  closeReviewAction(true)
  reviewStatus.value=''
  reviewError.value=''
  showRun.value=false
  reset(view.value)
})
watch(view,data=>{
  if(!data)return
  if(kind.value!=='all'&&!Object.hasOwn(data.catalog.concepts,kind.value))kind.value='all'
  if(filters.question!=='all'&&!data.catalog.points.includes(filters.question))filters.question='all'
  if(!data.rows.some(row=>row.id===selected.value))selected.value=null
  if(!data.people.some(p=>p.student===previewStudent.value))previewStudent.value=data.people[0].student
})
watch(actor,user=>{
  panel.value=false
  editSession.value=null
  closeReviewAction(true)
  reviewStatus.value=''
  reviewError.value=''
  if(user)route()
  else{
    trace.value?.close()
    reset(null)
    document.title='登录 · 知序'
  }
})
function connectivity(){
  offline.value=!navigator.onLine
}
onMounted(()=>{
  window.addEventListener('hashchange',route)
  window.addEventListener('online',connectivity)
  window.addEventListener('offline',connectivity)
  restore()
})
onBeforeUnmount(()=>{
  window.removeEventListener('hashchange',route)
  window.removeEventListener('online',connectivity)
  window.removeEventListener('offline',connectivity)
})
</script>

<template>
<SessionForm v-if="!actor" :busy="busy" :error="error" :ready="ready" @login="login" @retry="restore()"/>
<template v-else>
 <header class="topbar online">
  <button class="identity" aria-label="知序首页" @click="go(teacher?'home':'student')"><Origami/>知序</button>
  <nav aria-label="页面导航">
   <button v-for="t in teacher?nav:nav.slice(-1)" :key="t.key" :aria-current="page===t.key?'page':undefined"
    :class="{live:page===t.key}" @click="go(t.key)">
    <component :is="t.icon"/>{{t.name}}<span v-if="t.key==='review'&&pending.length" class="top-count">{{pending.length}}</span>
   </button>
  </nav>
  <div class="toptools">
   <button v-if="teacher" ref="trigger" class="manage" aria-haspopup="dialog" @click="openPanel"><FolderOpen/>作业管理</button>
   <select v-else-if="works.length" :value="workId" aria-label="选择作业" @change="select($event.target.value)">
    <option v-for="w in works" :key="w.work_id" :value="w.work_id">{{w.title}}</option>
   </select>
   <span class="account">{{actor.user_id}}</span>
   <button class="signout" :aria-label="'退出登录 '+actor.user_id" title="退出登录" @click="logout"><LogOut/></button>
  </div>
 </header>
 <main ref="head" tabindex="-1">
  <div v-if="offline" class="workspace-error" role="alert">网络已断开，当前显示上次读取的数据。请联网后刷新。</div>
  <div v-if="error&&!panel" class="workspace-error" role="alert">
   <span>{{error}}</span><button class="plain" @click="retry?retry():refresh()">{{retry?'重试上次操作':'重新加载'}}</button>
  </div>
  <div v-if="reviewError&&!reviewAction" class="workspace-error" role="alert">{{reviewError}}</div>
  <div v-if="reviewStatus" class="review-status" role="status">{{reviewStatus}}</div>
  <section v-if="!works.length" class="empty-work">
   <h1>{{busy?'正在获取作业…':error?'作业加载失败':'暂无可访问的作业'}}</h1>
   <button v-if="!busy&&!error" class="plain" @click="restore()"><RefreshCw/>刷新</button>
  </section>
  <section v-else-if="page==='student' && teacher && space?.release && !state.published" class="empty-work">
   <h1>已发布第 {{space.release.release_no}} 版</h1>
   <p>该版反馈来自快照 {{space.release.snap_id}}，当前快照尚未发布。</p>
   <button class="solid" @click="select(workId,space.release.snap_id)">查看已发布反馈</button>
  </section>
  <PublicReport v-else-if="page==='student'" :api="api" :work-id="workId" :teacher="teacher" :person="person"
   :visible="state.published" :release-no="space?.release?.release_no" :people="view?.people"
   @choose="previewStudent=$event" @expired="fail"/>
  <section v-else-if="!view" class="empty-work">
   <FileCheck2 class="empty-icon"/>
   <h1>{{work.title}}</h1>
   <p v-if="busy">正在加载工作区…</p>
   <p v-else-if="error">请核对工作区状态后继续。</p>
   <p v-else-if="inProgress(space?.run)" role="status">{{space.run.state==='queued'?'等待分析进程领取任务':steps[space.run.step]}} · {{space.run.done}} / {{space.run.total}}</p>
   <p v-else-if="space?.run?.state==='failed'">{{space.run.error.message}}</p>
   <p v-else-if="space?.snapshot">已导入 {{space.snapshot.submissions}} 份作答，可先试批一个评分项，再分析全班。</p>
   <p v-else-if="space?.capabilities.can_import">还没有作答记录，请导入本次作业的作答包。</p>
   <p v-else>暂未配置导入清单，请联系课程负责人。</p>
   <button class="solid" @click="openPanel">{{space?.snapshot?'查看作业与分析':space?.capabilities.can_import?'导入作答':'作业管理'}}<ArrowRight/></button>
  </section>
  <TeacherDesk v-else-if="page==='home'||page==='review'" connected :reviewing="page==='review'"
    :key="space.snapshot.snap_id" :state="state" :catalog="view.catalog" :people="view.people"
    :list="filtered" :active="current" :pending="pending" :filters="filters" :stat="view.stat"
    :edition="edition" :concept-stats="view.conceptStats"
    @review-current="go('review')" @filter="Object.assign(filters,$event)" @choose="selected=$event"
    :writable="writable" :normal-count="normalRows.length" :step-label="stepLabel" :busy="busy"
    @review="review" @board="board" @student="feedback" @open="openDeskDetail"
    @accept="accept(current)" @bulk="openReviewAction('batch')" @next="next">
   <template #review="{row,hasNext}">
    <ConnectedReview :key="row.id" :row="row" :draft="draft" :edition="edition"
     :writable="writable" :busy="busy"
     :has-next="hasNext" :step-label="stepLabel" @accept="accept(row)" @next="next"
     @trace="showTrace" @manage="openPanel" @edit="openEdit(row,$event)"/>
   </template>
  </TeacherDesk>
  <Board v-else :key="space.snapshot.snap_id" v-model:kind="kind" :people="view.people" :stat="view.stat"
   :catalog="view.catalog" :concept-stats="view.conceptStats" :edition="edition" :restore="boardSelection"
   :pending-count="pending.length" :step-label="stepLabel" @review="review" @next="next"
   @inspect="Object.assign(boardSelection,$event)"/>
 </main>
 <ImportPanel v-if="panel&&teacher" :works="works" :work-id="workId" :space="space" :busy="busy"
   :error="error" :trial="trial" :message="message" :can-retry="!!retry" @close="closePanel"
   @select="select" @upload="upload" @preview="preview" @start="start" @draft="createDraft()"
   @correct="createDraft(true)" @refresh="refresh" @retry="retry()"
   @snapshot="$event===undefined?latest():select(workId,$event)" @show="showResult"/>
 <ReviewEditDialog v-if="editSession" :row="editedRow" :draft="draft??editSession.draft"
  :writable="writable&&editingScope" :busy="busy" :can-adjust="space?.capabilities.can_adjust"
  :save="saveChange" :reload="reloadEditor" @close="closeEdit"/>
 <dialog ref="reviewModal" class="dialog" aria-labelledby="review-action-title"
  @cancel.prevent="closeReviewAction()" @click.self="closeReviewAction()">
  <div v-if="reviewAction&&draft&&view" class="dialog-body">
   <div class="between"><h2 id="review-action-title">{{actionTitles[reviewAction.kind]}}</h2>
    <button class="ic" aria-label="关闭" :disabled="busy" @click="closeReviewAction()"><X/></button></div>
   <p class="sub">复核稿 {{reviewAction.draftId}} · 修订 {{reviewAction.rev}}</p>
   <p v-if="reviewAction.kind==='batch'">确认 {{reviewAction.count}} 个未经修改的普通满分或未答项。</p>
   <p v-else-if="reviewAction.kind==='publish'">班报和个人反馈将同时生效，学生会看到新版。</p>
   <p v-else-if="reviewAction.kind==='all'">核对班级和个人预览。整稿确认后还需发布，学生才会看到反馈。</p>
   <p v-else>再次提交原确认请求。</p>
   <div v-if="reviewAction.kind==='all'||reviewAction.kind==='publish'" class="modal-stats">
    <b>班级 {{view.stat.total}} / {{view.stat.max}} 分</b><span>已确认 {{view.stat.points-pending.length}} / {{view.stat.points}} 项</span>
   </div>
   <details v-if="reviewAction.kind==='all'||reviewAction.kind==='publish'" class="review-preview">
    <summary>预览本稿个人反馈</summary>
    <label>选择学生
     <select v-model="previewDraftStudent" aria-label="选择学生">
      <option v-for="person in view.people" :key="person.student" :value="person.student">{{person.name}}</option>
     </select>
    </label>
    <template v-if="draftPreview">
     <p>个人总分 {{draftPreview.stat.total}} / {{draftPreview.stat.max}} 分</p>
     <ul class="batch-list">
      <li v-for="item in draftPreview.rows" :key="item.id">
       <b>{{item.pointId}} · {{item.blank?'未答':item.score+' / '+item.max+' 分'}}</b>
       <p>{{item.publicBasis}}</p>
       <p v-if="item.advice">{{item.advice}}</p>
      </li>
     </ul>
    </template>
   </details>
   <ul v-if="reviewAction.kind==='all'&&draft.checks.blockers.length" class="batch-list">
    <li v-for="item in draft.checks.blockers" :key="JSON.stringify([item.sub_id,item.point_id])">
     <button class="link" :disabled="busy" @click="locateBlocker(item)">{{item.sub_id}} · {{item.point_id}} {{item.reasons.join('、')}}</button>
    </li>
   </ul>
   <p v-if="reviewError" role="alert" class="sub">{{reviewError}}</p>
   <div class="dialog-actions">
    <button class="btn outline" :disabled="busy" @click="closeReviewAction()">返回</button>
    <button class="btn primary" :disabled="busy||!writable||
      reviewAction.kind==='all'&&draft.checks.blockers.length>0||
      reviewAction.kind==='publish'&&!draft.checks.can_publish" @click="applyReviewAction">
      {{busy?'正在提交…':reviewAction.requestId?'重试上次操作':reviewAction.kind==='publish'?'确认发布':actionTitles[reviewAction.kind]}}
    </button>
   </div>
  </div>
 </dialog>
 <dialog ref="historyDialog" class="dialog" aria-labelledby="review-history-title" @click.self="historyDialog.close()">
  <div v-if="current" class="dialog-body">
   <div class="between"><h2 id="review-history-title">修订记录</h2>
    <button class="ic" aria-label="关闭" @click="historyDialog.close()"><X/></button></div>
   <p class="sub">{{current.student}} · {{current.pointId}}</p>
   <p v-if="!itemHistory.length">该评分项尚无修订。</p>
   <ul v-else class="review-history">
    <li v-for="event in itemHistory" :key="event.rev">
     <b>修订 {{event.rev}} · {{event.before_data.score}} → {{event.after_data.score}} 分</b>
     <small>{{event.actor_id}} · {{new Date(event.created_at).toLocaleString('zh-CN')}}</small>
     <p>{{event.reason}}</p>
     <p>{{event.after_data.public_basis}}</p>
    </li>
   </ul>
  </div>
 </dialog>
 <dialog ref="trace" class="dialog trace-detail" aria-labelledby="trace-heading" @click.self="trace.close()">
  <div v-if="current" class="dialog-body">
   <div class="between"><h2 id="trace-heading">分析轨迹</h2><button class="ic" aria-label="关闭" @click="trace.close()"><X/></button></div>
   <p>{{current.student}} · {{current.pointId}}　{{edition}}</p>
   <p>初判 {{current.original}} / {{current.max}} 分　{{stops[current.trace.stop]||current.trace.stop}}</p>
   <p>{{current.trace.mode==='replay'?'模拟回放':'仅规则'}} · 运行 {{state.initial?space.run.run_id:space.draft.run_id}} · 快照 {{space.snapshot.snap_id}}</p>
   <p>模型请求 {{current.trace.model_calls}} 次　方法比对 {{current.trace.method_checks}} 次</p>
   <ol>
    <li v-for="event in current.trace.events" :key="event.seq">
     {{actions[event.action]||event.action}} · {{eventStatus(event)}}
     <small v-if="event.evidence_ref">原文位置 {{event.evidence_ref}}</small>
    </li>
   </ol>
   <p v-if="current.evidence">核验原文「{{current.evidence.quote}}」</p>
  </div>
 </dialog>
</template>
</template>

<style scoped>
.online{gap:clamp(18px,3vw,54px)}
.manage,.signout{gap:7px;color:#f5f7ff}
.account{max-width:110px;overflow:hidden;text-overflow:ellipsis;white-space:nowrap}
.toptools select{max-width:32vw;background:#141921;color:white;border:0}
.empty-work{min-height:calc(100dvh - var(--bar));padding:10vh 22px 18vh;display:flex;flex-direction:column;align-items:center;justify-content:center;text-align:center;background:#f5f7fa;gap:18px}
.empty-work h1{font-size:26px;overflow-wrap:anywhere;max-width:100%}
.empty-work p{color:#555e70;max-width:35em}
.empty-icon{width:44px;height:44px;color:var(--blue)}
.workspace-error{padding:14px 5vw;background:#fff4ef;color:#8a3216;display:flex;align-items:center;gap:15px;justify-content:center;overflow-wrap:anywhere}
.workspace-error button{flex:none}
.review-status{padding:10px 5vw;background:var(--pale);color:#153988}
.review-preview{margin-top:14px;overflow-wrap:anywhere}
.review-preview summary{cursor:pointer;min-height:44px;align-content:center;color:var(--blue)}
.review-preview li,.review-history li{padding:8px 0;overflow-wrap:anywhere}
.review-history small{display:block}
.batch-list .link{text-align:left;overflow-wrap:anywhere;white-space:normal}
@media(max-width:900px),(pointer:coarse){.batch-list button,.dialog-actions button{min-height:44px}}
.row-evidence,.feedback p,.trace-detail p{margin-top:10px;overflow-wrap:anywhere}
.trace-detail ol{padding-left:22px;line-height:2;overflow-wrap:anywhere}
@media(max-width:1000px){.account{display:none}.online nav{gap:15px}}
@media(max-width:730px){.online{gap:0}.online nav{gap:3px}.online nav button{font-size:13px}.toptools select{max-width:40vw}}
@media(max-width:900px),(pointer:coarse){.manage,.signout,.toptools select,.plain,.solid,.ic{min-width:44px;min-height:44px}}
</style>
