<script setup>
import {ref, computed, reactive, nextTick, onMounted, onBeforeUnmount} from 'vue'
import {
 Origami, LayoutDashboard, Inbox, ChartColumn, BookOpen, ChevronDown, ArrowLeftRight,
 CircleHelp, RotateCcw, Play, X, Check, History, CircleCheck, Workflow, FileCheck2,
 UserRound, GraduationCap
} from 'lucide-vue-next'
import {summary,normal,concepts,points,label,confirmOne,bulk,edit,approve,release,correct,percent} from './model.js'
import {catalog,classroom,demoPeople,demoStats} from './runtime/demo.js'
import Review from './Review.vue'
import {queueRows,stepFrom,publishedFor} from './workflow.js'
import StatsBars from './StatsBars.vue'
import Board from './Board.vue'
import TeacherDesk from './TeacherDesk.vue'
import Student from './Student.vue'

const classes=reactive({3:classroom(3),32:classroom(32)})
const notes=reactive({3:{},32:{}})
const size=ref(32)
const state=computed(()=>classes[size.value])
const buffers=computed(()=>notes[size.value])
const people=computed(()=>demoPeople(state.value))
const conceptStats=computed(()=>demoStats(state.value.rows))
const nav=[
 {key:'home',name:'教师工作台',short:'工作台',icon:LayoutDashboard},
 {key:'board',name:'学情看板',short:'学情看板',icon:ChartColumn},
 {key:'review',name:'作答复核',short:'作答复核',icon:Inbox},
 {key:'student',name:'学习反馈',short:'学生视角',icon:BookOpen}
]
const page=ref('home'),lastTeacher=ref('home'),student=ref('S01'),menu=ref(false)
const selected=ref('S01-Q2'),kind=ref('all')
const boardSelection=reactive({student:'S01',band:null})
const filters=reactive({mode:'pending',question:'all',term:''})
const filtered=computed(()=>queueRows(state.value.rows,state.value.roster,filters))
const selectedRow=computed(()=>state.value.rows.find(r=>r.id===selected.value))
const stat=computed(()=>summary(state.value.rows))
const pending=computed(()=>queueRows(state.value.rows,state.value.roster,{mode:'pending',question:'all',term:''}))
const normalRows=computed(()=>pending.value.filter(normal))
const confirmed=computed(()=>stat.value.points-pending.value.length)
const revision=computed(()=>state.value.version+(state.value.locked?0:1))
const status=computed(()=>state.value.locked?'已发布':state.value.approved?'待发布':'复核中')
const edition=computed(()=>'第 '+revision.value+' 版'+(state.value.locked||state.value.approved?status.value:'草稿'))
const stepLabel=computed(()=>state.value.locked?'新建更正稿':pending.value.length?'继续复核':state.value.approved?'发布反馈':'确认整稿')
const previewStudent=computed(()=>page.value==='board'?boardSelection.student:(page.value==='review'||page.value==='home')&&filtered.value.length?selectedRow.value.student:student.value)
const currentResults=computed(()=>publishedFor(state.value,student.value))
const modal=ref(''),dialog=ref(),notification=ref(''),form=reactive({}),error=ref('')
const head=ref(),profileTrigger=ref()
let initialEdit
let toastTimer
function toast(msg){
 clearTimeout(toastTimer)
 notification.value=msg
 toastTimer=setTimeout(()=>notification.value='',2700)
}
function route(){
 const key=location.hash.slice(1)
 const next=nav.find(n=>n.key===key)??nav[0]
 if(modal.value&&!dismiss()){
  history.replaceState(null,'','#'+page.value)
  return
 }
 if(next.key==='student'&&page.value!=='student')lastTeacher.value=page.value
 if(next.key!==page.value){
  clearTimeout(toastTimer)
  notification.value=''
 }
 page.value=next.key
 menu.value=false
 document.title=next.name+' · 知序'
}
function navigate(key){
 if(location.hash!=='#'+key)location.hash=key
 route()
 window.scrollTo(0,0)
 nextTick(()=>head.value?.focus({preventScroll:true}))
}
function outside(e){if(!e.target.closest('.profile'))menu.value=false}
function escape(e){
 if(e.key==='Escape'&&menu.value){
  menu.value=false
  profileTrigger.value.focus()
 }
}
onMounted(()=>{route();window.addEventListener('hashchange',route);document.addEventListener('click',outside);document.addEventListener('keydown',escape)})
onBeforeUnmount(()=>{clearTimeout(toastTimer);window.removeEventListener('hashchange',route);document.removeEventListener('click',outside);document.removeEventListener('keydown',escape)})
function setFilters(part){
 Object.assign(filters,part)
 if(filtered.value.length&&!filtered.value.some(r=>r.id===selected.value))selected.value=filtered.value[0].id
}
function resetQueue(id,mode){
 selected.value=id??pending.value[0]?.id??state.value.rows[0].id
 setFilters({mode:mode??(selectedRow.value.ok?'all':'pending'),question:'all',term:''})
}
function switchClass(n){
 size.value=n
 menu.value=false
 student.value='S01'
 kind.value='all'
 Object.assign(boardSelection,{student:'S01',band:null})
 resetQueue()
 notification.value=''
 window.scrollTo(0,0)
}
function board(k='all'){
 kind.value=k
 boardSelection.band=null
 navigate('board')
}
function review(id,mode){resetQueue(id,mode);navigate('review')}
function studentView(id){student.value=id;navigate('student')}
function goto(key){
 if(key==='student')return studentView(previewStudent.value)
 if(key==='board')return navigate('board')
 if(key==='review'&&(page.value!=='home'&&page.value!=='review'||!filtered.value.length))return review()
 navigate(key)
}
function open(name){
 if(menu.value)profileTrigger.value.focus()
 modal.value=name;menu.value=false;error.value=''
 nextTick(()=>{
  if(!dialog.value.open)dialog.value.showModal()
  dialog.value.scrollTop=0
  document.body.style.overflow='hidden'
 })
}
function close(){modal.value='';dialog.value.close();document.body.style.overflow=''}
function dismiss(){
 if(modal.value==='edit'&&Object.keys(initialEdit).some(k=>initialEdit[k]!==form[k])
    &&!window.confirm('本次修改尚未保存。确定放弃修改并关闭吗？'))return false
 close()
 return true
}
function changeScore(){
 const r=selectedRow.value
 const draft=buffers.value[r.id]
 initialEdit={score:draft?draft.score:r.score,advice:draft?draft.advice:r.advice,cause:r.cause,publicBasis:r.publicBasis,reason:''}
 Object.assign(form,initialEdit)
 open('edit')
}
const change=computed(()=>Number(form.score)-selectedRow.value.score)
const oldPerson=computed(()=>summary(state.value.rows.filter(x=>x.student===selectedRow.value.student)))
const oldK=computed(()=>summary(state.value.rows.filter(x=>x.k===selectedRow.value.k)))
function editScore(){
 try{edit(state.value,selected.value,form,form.reason)}
 catch(e){error.value=e.message;return}
 delete buffers.value[selected.value]
 student.value=selectedRow.value.student
 close()
 if(filters.mode==='done'||!filtered.value.some(r=>r.id===selected.value))resetQueue(selected.value,'pending')
 else setFilters({mode:'pending'})
 toast('修订已保存，请重新确认本项')
}
function pointForWork(){
 form.score=1;form.reason='本次获准给列式分'
 form.publicBasis='列式正确得 1 分，计算结果有误。'
}
function checkUncommitted(){
 const [id]=Object.keys(buffers.value)
 if(!id)return false
 review(id)
 toast('请先保存或撤销这项修改')
 return true
}
function nextAction(){
 if(state.value.locked)open('correct')
 else if(pending.value.length)review()
 else if(!checkUncommitted())open(state.value.approved?'publish':'approve')
}
function startBulk(){if(!checkUncommitted())open('bulk')}
function advance(next){
 if(pending.value.length){
  if(next&&filtered.value.some(r=>r.id===next&&!r.ok))selected.value=next
  else if(filtered.value.some(r=>!r.ok))selected.value=filtered.value.find(r=>!r.ok).id
  else if(filters.question!=='all'||filters.term){
   if(filtered.value.length)selected.value=filtered.value[0].id
   toast('当前筛选内的待复核项已处理完')
   window.scrollTo(0,0)
   return
  }else resetQueue()
  toast('已确认，正在查看下一项')
 }else{
  resetQueue(selected.value,'all')
  toast(stat.value.points+' 项已全部确认，可以确认整稿')
 }
 window.scrollTo(0,0)
}
function accept(){
 if(buffers.value[selected.value])return changeScore()
 const next=stepFrom(filtered.value.filter(r=>!r.ok),selected.value)
 confirmOne(state.value,selected.value)
 advance(next)
}
function confirmDialog(){
 const what=modal.value
 if(what==='edit')return editScore()
 close()
 switch(what){
  case 'bulk':bulk(state.value);advance();break
  case 'approve':approve(state.value);toast('已确认整稿，发布后学生可见');break
  case 'publish':release(state.value);toast('第 '+state.value.version+' 版已发布，学生反馈已更新');break
  case 'correct':correct(state.value);review();toast('已创建更正稿，原发布版仍可查看');break
  case 'reset':
  case 'fresh':
   classes[size.value]=classroom(size.value,what==='fresh')
   notes[size.value]={}
   switchClass(size.value)
   navigate('home')
   toast(what==='fresh'?'已切换至首次复核':'已恢复演示数据')
   break
 }
}
const editsInDraft=computed(()=>state.value.rows.filter(r=>r.changed))
function scoreChange(scope){
  const rows=state.value.rows.filter(r=>!scope||r.id===scope||r.student===scope)
  const total=summary(rows).total
  const original=rows.reduce((sum,r)=>{
    const events=state.value.history.filter(e=>e.version===revision.value&&e.id===r.id)
    return sum+(events.length?events.at(-1).before.score:r.score)
  },0)
  return original===total?String(total):original+' → '+total
}
const dialogs={edit:['修改复核结果','保存修订'],bulk:['批量确认全班普通项','确认全班普通项'],approve:['确认整稿','确认整稿'],publish:['发布学习反馈','确认发布'],correct:['新建更正稿','创建更正稿'],reset:['恢复演示数据','恢复演示'],fresh:['从首次复核开始','重新开始'],help:['原型体验指南',''],trace:['分析轨迹',''],history:['修订记录','']}
const dialogInfo=computed(()=>modal.value?dialogs[modal.value]:['',''])
const traceSteps=computed(()=>{
 const initial=state.value.rows.map(r=>({...r,score:r.original}))
 const t=summary(initial)
 const correct=initial.filter(r=>r.score===r.max).length
 const evidence=initial.filter(r=>r.initialCause).length
 return [
  ['校验作业清单',size.value+' 份提交与 '+points.length+' 个评分点逐项核对，'+t.points+' 条记录完整。'],
  ['确定性判分','按数值相等规则核对 '+t.answered+' 条已答记录。'+correct+' 项正确，'+(t.answered-correct)+' 项失分，另有 '+(t.points-t.answered)+' 项未答。'],
  ['选择诊断工具','S02 的第 1 题命中列式规则。S01 的第 2 题进入方法比对，匹配到算术平均数的步骤。'],
  ['核查候选依据',evidence+' 项有解题过程，其余失分项不推测错因。初判总分 '+t.total+'/'+t.max+'。'],
  ['交给教师复核','初判已冻结。修改只更新草稿，整稿确认后才能发布。']
 ]
})
</script>
<template>
<header class="topbar">
 <button class="identity" aria-label="知序首页" @click="goto(page==='student'?'student':'home')"><Origami/>知序</button>
 <nav aria-label="页面导航">
  <button v-for="t in nav" :key="t.key" :class="{live:page===t.key}" :aria-current="page===t.key?'page':undefined" @click="goto(t.key)">
   <component :is="t.icon"/>{{t.short}}<span v-if="t.key==='review'&&pending.length&&page!=='student'" class="top-count">{{pending.length}}</span>
  </button>
 </nav>
 <div class="toptools">
  <label class="choose-size">
   <select aria-label="选择模拟班级" :value="size" @change="switchClass(Number($event.target.value))">
    <option :value="32">32 人模拟班</option><option :value="3">3 人样例</option>
   </select><ChevronDown/>
  </label>
  <button v-if="page!=='student'" class="toolbtn" @click="open('history')" title="修订记录" aria-label="修订记录"><History/></button>
  <button v-if="page!=='student'" class="toolbtn" @click="open('trace')" title="分析轨迹" aria-label="分析轨迹"><Workflow/></button>
  <button v-if="page==='student'" class="teacher-switch" @click="navigate(lastTeacher)"><ArrowLeftRight/>教师视角</button>
  <div class="profile">
   <button ref="profileTrigger" class="me" aria-label="身份与演示设置" :aria-expanded="menu" @click="menu=!menu">
    <span>{{page==='student'?student:'林'}}</span><b>{{page==='student'?people.find(p=>p.student===student).name:'林老师'}}</b><ChevronDown/>
   </button>
   <Transition name="float">
    <div v-if="menu" class="pop">
     <small>演示身份</small>
     <button @click="navigate(lastTeacher)"><UserRound/>林老师 · 教师<Check v-if="page!=='student'"/></button>
     <div class="name-list">
      <button v-for="p in people" :key="p.student" @click="studentView(p.student)"><GraduationCap/>{{p.student}} · {{p.name}}<Check v-if="page==='student'&&student===p.student"/></button>
     </div>
     <hr/>
     <template v-if="page!=='student'">
      <button @click="open('trace')"><Workflow/>分析轨迹</button>
      <button @click="open('history')"><History/>修订记录</button>
     </template>
     <button @click="open('help')"><CircleHelp/>体验指南</button>
     <button @click="open('fresh')"><Play/>从首次复核开始</button>
     <button @click="open('reset')"><RotateCcw/>恢复演示数据</button>
    </div>
   </Transition>
  </div>
 </div>
</header>
<main ref="head" tabindex="-1">
 <Transition name="swap" mode="out-in">
  <TeacherDesk v-if="page==='home'||page==='review'" :key="'teacher'+size" :reviewing="page==='review'"
   :state="state" :people="people" :list="filtered" :active="selectedRow" :pending="pending" :normal-count="normalRows.length"
   :filters="filters" :stat="stat" :edition="edition" :step-label="stepLabel" :buffers="buffers"
   @review-current="navigate('review')" @filter="setFilters" @choose="selected=$event" @review="review" @board="board" @student="studentView"
   :catalog="catalog" :concept-stats="conceptStats" @bulk="startBulk" @accept="accept" @next="nextAction" @open="open">
   <template #review="{row,hasNext}">
    <Review :key="row.id" :row="row" :state="state" :has-next="hasNext" :normal-count="normalRows.length"
     :draft="buffers[row.id]" :edition="edition" :step-label="stepLabel" @edit="changeScore" @accept="accept"
     @next="nextAction" @bulk="startBulk" @buffer="v=>buffers[row.id]=v" @discard="delete buffers[row.id]"/>
   </template>
  </TeacherDesk>
  <Board v-else-if="page==='board'" :key="'board'+size" :people="people" :pending-count="pending.length"
   :catalog="catalog" :concept-stats="conceptStats" :stat="stat"
   :edition="edition" :step-label="stepLabel" :restore="boardSelection" @inspect="Object.assign(boardSelection,$event)"
   v-model:kind="kind" @review="review" @next="nextAction"/>
  <Student v-else :key="size+'-'+student+'-'+state.version" :student="student" :name="people.find(p=>p.student===student).name" :rows="currentResults" :version="state.version"/>
 </Transition>
</main>
<dialog ref="dialog" class="dialog" :class="{tall:modal==='edit'}" aria-labelledby="dialogtitle" @cancel.prevent="dismiss" @click.self="dismiss">
 <div v-if="modal" class="dialog-body">
  <div class="spread"><h2 id="dialogtitle">{{dialogInfo[0]}}</h2><button class="ic" @click="dismiss" aria-label="关闭"><X/></button></div>
  <form v-if="modal==='edit'" id="editor" @submit.prevent="editScore" class="edit-form">
    <p class="sub">{{selectedRow.student}}　{{label(selectedRow.q)}}　{{concepts[selectedRow.k]}}　原判 {{selectedRow.original}} / {{selectedRow.max}} 分</p>
    <div class="fields">
      <label>复核得分（满分 {{selectedRow.max}}）
       <input v-model.number="form.score" type="number" min="0" :max="selectedRow.max" step="0.5" :disabled="selectedRow.blank" required>
      </label>
      <label v-if="!selectedRow.blank&&form.score<selectedRow.max">错因
       <select v-model="form.cause">
        <option v-if="selectedRow.initialCause" :value="selectedRow.initialCause">{{selectedRow.initialCause}}</option>
        <option value="">无法归因</option>
       </select>
      </label>
      <div v-else class="note">{{selectedRow.blank?'未答项不可加分':'满分项不保留错因'}}</div>
    </div>
    <button class="text-btn" v-if="selected==='S02-Q1'&&selectedRow.score===0" type="button" @click="pointForWork"><FileCheck2 :size="16"/>采用示例 · 列式正确给 1 分</button>
    <label>评分依据 <span>学生可见</span>
      <textarea v-model="form.publicBasis" rows="2" required placeholder="请写明得分依据"></textarea>
    </label>
    <label>学习建议 <span>学生可见</span>
      <textarea v-model="form.advice" rows="2" required></textarea>
    </label>
    <label>修改理由 <span>仅教师可见</span>
      <input v-model="form.reason" required placeholder="填写本次修改的原因">
    </label>
    <div class="delta" aria-live="polite" v-if="form.score!==''&&form.score<=selectedRow.max&&form.score>=0">
      <b>{{change?'变更预览':'分数不变'}}</b>
      <span>个人 {{oldPerson.total}} → {{oldPerson.total+change}}</span>
      <span>班级 {{stat.total}} → {{stat.total+change}}</span>
      <span>{{concepts[selectedRow.k]}} · 全班已答得分率 {{percent(oldK.rate)}}<template v-if="change&&oldK.answeredMax"> → {{percent((oldK.total+change)/oldK.answeredMax*100)}}</template></span>
    </div>
    <p v-if="state.approved" class="sub">保存后将撤销整稿确认，需重新复核本项。</p>
    <p class="warning" v-if="error" role="alert">{{error}}</p>
  </form>
  <div v-else-if="modal==='trace'" class="trace">
    <p class="hint"><Workflow/>模拟回放　·　运行 201　·　快照 101</p>
    <div class="stage" v-for="([step,desc],i) in traceSteps" :key="step"><span><Check/></span><div><b>{{i+1}}. {{step}}</b><p>{{desc}}</p></div></div>
    <p class="sub">本次使用模拟响应，未调用外部模型。</p>
  </div>
  <div v-else-if="modal==='history'">
    <p class="hint">当前第 {{revision}} 版　·　修订 {{state.rev}}　·　{{status}}</p>
    <div v-for="(e,i) in state.history" :key="i" class="event">
      <b>{{e.id}}　{{e.before.score}} → {{e.after.score}} 分</b> <span class="sub">第 {{e.version}} 版 / 修订 {{e.rev}}</span>
      <p>林老师　{{e.time}}</p><p>修改理由　{{e.reason}}</p>
      <p v-for="key in e.keys.filter(k=>k!=='score')" :key="key">{{({advice:'建议',cause:'错因',publicBasis:'依据'})[key]}}　{{e.before[key]||'无'}} → {{e.after[key]||'无'}}</p>
    </div>
    <div v-if="!state.history.length" class="empty"><History :size="30"/><b>暂无修订记录</b><span>修改分数、错因或建议后会在此留存。</span></div>
  </div>
  <div v-else-if="modal==='help'&&page==='student'" class="prose">
    <p>从右上角切换模拟身份。每名学生只显示自己最新一版已发布的反馈。</p>
    <p>点题号或知识点查看原答、老师的批注和建议。在第 2 题移动数轴上的最后一个数，比较均值和中位数。补练不改变作业得分。</p>
  </div>
  <div v-else-if="modal==='help'" class="prose">
    <p>顶部可以选择 32 人模拟班或 3 人样例。各班独立保留本次修改，刷新页面会恢复初始数据。</p>
    <h3>体验一次改分</h3>
    <p>打开 S02 的第 1 题，点击「修改结果」，采用列式给分示例。保存后，到看板核对班级总分。32 人模拟班从 236 升至 237，3 人样例从 18 升至 19，已答项数不变。</p>
    <h3>查看发布前后的差别</h3>
    <p>默认第 1 版已发布，第 2 版复核中。确认剩余项、确认整稿，再模拟发布。学生视角只展示当前发布版。</p>
    <button class="btn light" @click="open('fresh')">从首次复核开始</button>
  </div>
  <div v-else class="prose">
    <template v-if="modal==='bulk'">
     <p>本次确认全班 {{normalRows.length}} 项，不受当前筛选影响。包括 {{normalRows.filter(r=>!r.blank).length}} 项满分和 {{normalRows.filter(r=>r.blank).length}} 项未答。失分项和教师修订项须逐条确认。</p>
     <p class="hint batch-list">{{normalRows.map(r=>r.id).join('　')}}</p>
    </template>
    <template v-else-if="modal==='approve'||modal==='publish'">
      <p>描述统计　C01 班　·　第 {{revision}} 版　修订 {{state.rev}}</p>
      <div class="modal-stats"><b>班级 {{scoreChange()}} / {{stat.max}} 分</b><span>已确认 {{confirmed}} / {{stat.points}} 项</span></div>
      <StatsBars :data="conceptStats" readonly/>
      <div class="event" v-for="r in editsInDraft" :key="r.id">
        <b>{{r.student}} · {{label(r.q)}}　{{scoreChange(r.id)}} / {{r.max}} 分</b><p>个人总分　{{scoreChange(r.student)}} / 10 分（草稿）</p>
        <p>{{r.publicBasis}}</p><p v-if="r.cause">{{r.cause}}</p><p>{{r.advice}}</p>
      </div>
      <p v-if="modal==='approve'">确认后仍可返回修改，改动会使整稿确认失效。学生需在发布后才能看到新结果。</p>
      <p v-else>模拟发布后，{{size}} 位学生将同时看到新版个人反馈。后续修改需另建更正稿。</p>
    </template>
    <p v-else-if="modal==='correct'">将从第 {{state.version}} 版复制一份草稿。复核状态将重置，学生继续查看原版，直到新稿发布。</p>
    <p v-else-if="modal==='reset'">清空当前 {{size}} 人班的演示修改，恢复到第 1 版已发布、第 2 版复核中的状态。</p>
    <p v-else-if="modal==='fresh'">清空当前 {{size}} 人班的演示修改，开始一份未发布的作业。{{stat.points}} 个评分点将全部回到待确认状态。</p>
  </div>
  <div class="dialog-actions" v-if="dialogInfo[1]">
    <button class="btn outline" @click="dismiss">取消</button>
    <button class="btn primary" v-if="modal==='edit'" form="editor" type="submit">保存修订</button>
    <button class="btn primary" v-else @click="confirmDialog">{{dialogInfo[1]}}</button>
  </div>
 </div>
</dialog>
<Transition name="float"><div v-if="notification" role="status" class="toast"><CircleCheck :size="18"/>{{notification}}</div></Transition>
</template>
