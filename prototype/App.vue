<script setup>
import {ref, computed, reactive, nextTick, onMounted, onBeforeUnmount} from 'vue'
import {
  LibraryBig, NotebookText, ChartColumn, SquareCheckBig, ArrowLeftRight, ChevronDown,
  CircleHelp, ArrowRight, UserRound, ChevronRight, RotateCcw, Play, CornerDownRight,
  X, Check, History, CircleCheck, Send, ListChecks, Workflow, FileCheck2, PencilLine,
  ArrowUpRight, GraduationCap
} from 'lucide-vue-next'
import {demo,summary,normal,concepts,students,points,label,confirmOne,bulk,edit,approve,release,correct,percent} from './model.js'
import StatsBars from './StatsBars.vue'
import Board from './Board.vue'
import Review from './Review.vue'
import Student from './Student.vue'

const state=reactive(demo())
const nav=[
 {key:'home',name:'教师工作台',short:'工作台',icon:NotebookText},
 {key:'board',name:'学情看板',short:'学情看板',icon:ChartColumn},
 {key:'review',name:'作答复核',short:'作答复核',icon:SquareCheckBig}
]
const page=ref('home'),lastTeacher=ref('home'),student=ref('S01'),menu=ref(false)
const selected=ref('S01-Q2'),filter=ref('pending'),kind=ref('all')
const selectedRow=computed(()=>state.rows.find(r=>r.id===selected.value))
const stat=computed(()=>summary(state.rows))
const pending=computed(()=>state.rows.filter(r=>!r.ok).sort((a,b)=>Number(normal(a))-Number(normal(b))))
const normalRows=computed(()=>pending.value.filter(normal))
const priority=computed(()=>pending.value.filter(x=>!normal(x)))
const confirmed=computed(()=>state.rows.length-pending.value.length)
const revision=computed(()=>state.version+(state.locked?0:1))
const status=computed(()=>state.locked?'已发布':state.approved?'待发布':'复核中')
const stepLabel=computed(()=>state.locked?'新建更正稿':pending.value.length?'继续复核':state.approved?'发布反馈':'确认整稿')
const sideTitle=computed(()=>page.value==='student'?'学习反馈':nav.find(x=>x.key===page.value).name)
const previewStudent=computed(()=>page.value==='review'?selectedRow.value.student:student.value)
const currentResults=computed(()=>state.published?.filter(r=>r.student===student.value).map(({id,q,k,max,blank,score,advice,value,standard,process,cause,publicBasis})=>({id,q,k,max,blank,score,advice,value,standard,process,cause,publicBasis})))
const modal=ref(''),dialog=ref(),notification=ref(''),form=reactive({}),error=ref('')
const head=ref()
let toastTimer
function toast(msg){
  clearTimeout(toastTimer);notification.value=msg
  toastTimer=setTimeout(()=>notification.value='',2600)
}
function route(){
  const path=location.hash.slice(1)
  const next=['home','board','review','student'].includes(path)?path:'home'
  if(next==='student' && page.value!=='student')lastTeacher.value=page.value
  if(modal.value)close()
  if(next==='student')notification.value=''
  page.value=next;menu.value=false
  document.title=sideTitle.value+' · 知序'
}
function navigate(dest){
  if(location.hash!=='#'+dest)location.hash=dest
  route()
  window.scrollTo(0,0)
  nextTick(()=>head.value?.focus({preventScroll:true}))
}
function outside(e){
 if(!e.target.closest('.profile'))menu.value=false
}
function esc(e){if(e.key==='Escape')menu.value=false}
onMounted(()=>{route();window.addEventListener('hashchange',route);document.addEventListener('click',outside);document.addEventListener('keydown',esc)})
onBeforeUnmount(()=>{window.removeEventListener('hashchange',route);document.removeEventListener('click',outside);document.removeEventListener('keydown',esc)})
function board(k='all'){
  kind.value=k;navigate('board')
}
function review(id,mode){
  selected.value=id??pending.value[0]?.id??state.rows[0].id
  filter.value=mode??(selectedRow.value.ok?'all':'pending')
  navigate('review')
}
function studentView(id){student.value=id;navigate('student')}
function goto(key){
  if(key==='board')board()
  if(key==='review')review()
  if(key==='home')navigate('home')
}
function open(name){
  modal.value=name;menu.value=false;error.value=''
  nextTick(()=>{if(!dialog.value.open)dialog.value.showModal();document.body.style.overflow='hidden'})
}
function close(){
  modal.value=''
  dialog.value.close()
  document.body.style.overflow=''
}
function changeScore(){
  const r=selectedRow.value
  Object.assign(form,{score:r.score,advice:r.advice,cause:r.cause,publicBasis:r.publicBasis,reason:''})
  open('edit')
}
const change=computed(()=>Number(form.score)-selectedRow.value.score)
const oldPerson=computed(()=>summary(state.rows.filter(x=>x.student===selectedRow.value.student)))
const oldK=computed(()=>summary(state.rows.filter(x=>x.k===selectedRow.value.k)))
function editScore(){
  try{
    edit(state,selected.value,form,form.reason)
    student.value=selectedRow.value.student
    close();filter.value='pending'
    toast('修订已保存，请重新确认本项')
  }catch(e){error.value=e.message}
}
function pointForWork(){
  form.score=1;form.reason='本次获准给列式分'
  form.publicBasis='列式正确得 1 分，计算结果有误。'
}
function nextAction(){
  if(state.locked)open('correct')
  else if(pending.value.length)review()
  else open(state.approved?'publish':'approve')
}
function advance(){
  if(pending.value.length){
    selected.value=pending.value[0].id;filter.value='pending'
    toast('已确认，正在查看下一项')
  }else{
    filter.value='all';toast('12 项已全部确认，可以确认整稿')
  }
  window.scrollTo(0,0)
}
function accept(){
  confirmOne(state,selected.value)
  advance()
}
function confirmDialog(){
  const what=modal.value
  if(what==='edit')return editScore()
  close()
  switch(what){
    case 'bulk':bulk(state);advance();break
    case 'approve':approve(state);toast('已确认整稿，发布后学生可见');break
    case 'publish':release(state);toast('第 '+state.version+' 版已发布，学生反馈已更新');break
    case 'correct':correct(state);review();toast('已创建更正稿，原发布版仍可查看');break
    case 'reset':
    case 'fresh':
      Object.assign(state,demo(what==='fresh'));student.value='S01';selected.value='S01-Q2';filter.value='pending'
      navigate('home');toast(what==='fresh'?'已切换至首次复核':'已恢复演示数据');break
  }
}
const editsInDraft=computed(()=>state.rows.filter(r=>r.changed))
function scoreChange(scope){
  const rows=state.rows.filter(r=>!scope||r.id===scope||r.student===scope)
  const total=summary(rows).total
  const original=rows.reduce((sum,r)=>{
    const events=state.history.filter(e=>e.version===revision.value&&e.id===r.id)
    return sum+(events.length?events.at(-1).before.score:r.score)
  },0)
  return original===total?String(total):original+' → '+total
}
const dialogs={edit:['修改复核结果','保存修订'],bulk:['批量确认普通项','确认所选项'],approve:['确认整稿','确认整稿'],publish:['发布学习反馈','确认发布'],correct:['新建更正稿','创建更正稿'],reset:['恢复演示数据','恢复演示'],fresh:['从首次复核开始','重新开始'],help:['原型体验指南',''],trace:['分析轨迹',''],history:['修订记录','']}
const dialogInfo=computed(()=>modal.value?dialogs[modal.value]:['',''])
const traceSteps=[
  ['校验作业清单','3 份提交与 4 个评分点逐项核对，12 条记录完整。'],
  ['确定性判分','按数值相等规则核对 9 条已答记录。7 项正确，2 项失分，另有 3 项未答。'],
  ['选择诊断工具','S02 的第 1 题命中列式规则。S01 的第 2 题进入方法比对，匹配到算术平均数的步骤。'],
  ['核查候选依据','两条引文均来自对应原答。初判总分 18/30，已核对得分范围与覆盖情况。'],
  ['交给教师复核','判分和候选已冻结。教师的修改只更新草稿，整稿确认后才能发布。']
]
</script>
<template>
<div class="workbook" :class="{'student-mode':page==='student'}">
 <aside class="rail">
  <button class="brand" @click="navigate(page==='student'?'student':'home')" aria-label="知序首页">
   <LibraryBig :size="29" :stroke-width="2.5"/>知序
  </button>
  <nav v-if="page!=='student'" aria-label="教师页面">
   <small class="rail-label">教学空间</small>
   <button v-for="n in nav" :key="n.key" :class="{chosen:page===n.key}" :aria-current="page===n.key?'page':undefined" @click="goto(n.key)">
    <component :is="n.icon"/>{{n.short}}<span v-if="n.key==='review'&&pending.length" class="counter">{{pending.length}}</span>
   </button>
  </nav>
  <div v-if="page!=='student'" class="rail-group">
   <small class="rail-label">作业记录</small>
   <button @click="open('trace')"><Workflow/>分析轨迹</button>
   <button @click="open('history')"><History/>修订记录</button>
  </div>
  <div v-else class="rail-group identities">
   <small class="rail-label">演示身份</small>
   <button v-for="s in students" :key="s" :aria-pressed="student===s" :class="{chosen:student===s}" @click="studentView(s)">
    <GraduationCap/>学生 {{s}}
   </button>
  </div>
  <div class="rail-foot">
   <button class="help" @click="open('help')"><CircleHelp/>使用说明</button>
   <div class="profile">
      <button class="me" aria-label="身份与演示设置" :aria-expanded="menu" @click="menu=!menu">
       <span class="avatar" :class="{student:page==='student'}">{{page==='student'?student.slice(1):'林'}}</span>
       <b>{{page==='student'?student:'林老师'}}</b><ChevronDown :size="15"/>
      </button>
      <Transition name="float"><div class="pop" v-if="menu">
       <small>演示身份</small>
       <button @click="navigate(lastTeacher)"><UserRound/>林老师 · 教师<Check v-if="page!=='student'"/></button>
       <button v-for="s in students" :key="s" @click="studentView(s)"><GraduationCap/>{{s}} · 学生<Check v-if="page==='student'&&student===s"/></button>
       <hr/><button @click="open('help')"><CircleHelp/>体验指南</button>
       <button @click="open('fresh')"><Play/>从首次复核开始</button>
       <button @click="open('reset')"><RotateCcw/>恢复演示数据</button>
      </div></Transition>
     </div>
  </div>
 </aside>
 <div class="workspace">
  <header class="context">
   <div class="crumbs"><span>统计学基础</span><ChevronRight/>C01 班<ChevronRight/>作业 01<span v-if="page==='board'||page==='review'"> · 描述统计</span></div>
   <div class="tools">
    <span class="demo">模拟数据</span>
    <button class="switch" @click="page==='student'?navigate(lastTeacher):studentView(previewStudent)">
     <ArrowLeftRight :size="16"/>{{page==='student'?'教师视角':previewStudent+' 学生视角'}}
    </button>
   </div>
  </header>
  <main ref="head" tabindex="-1">
   <Transition name="page" mode="out-in">
    <div :key="page" class="screen" :class="page">
     <div class="pagehead" v-if="page!=='student'">
      <div>
       <div class="title">
        <h1>{{page==='home'?'描述统计':sideTitle}}</h1>
        <span class="edition">第 {{revision}} 版{{state.locked?'已发布':state.approved?'待发布':'草稿'}}</span>
       </div>
       <div v-if="page==='home'" class="summary">
        <span>{{students.length}} 人提交</span><span>已答 {{stat.answered}} / {{stat.points}} 项</span><span>班级总分 {{stat.total}} / {{stat.max}}</span>
       </div>
       <div class="summary" v-else-if="page==='board'">
        <span>班级总分 {{stat.total}} / {{stat.max}}</span><span>已答得分率 {{percent(stat.rate)}}（{{stat.total}}/{{stat.answeredMax}}）</span>
       </div>
      </div>
      <div class="actions">
       <button class="btn primary" v-if="page!=='review'" @click="nextAction">
        <Send v-if="state.approved&&!state.locked"/>{{stepLabel}}<ArrowRight v-if="!state.approved||state.locked"/>
       </button>
       <button v-if="page==='review'" class="btn outline" @click="open('history')"><History/>修订记录</button>
      </div>
     </div>
     <div v-if="page==='home'" class="spreadsheet">
      <div class="main-col">
       <section class="inbox">
        <div class="spread section-head">
         <h2>待复核作答<span class="total">{{pending.length}}</span></h2>
         <button class="link" @click="review(undefined,'all')">全部评分项<ArrowRight/></button>
        </div>
        <button v-for="row in priority" :key="row.id" class="task" @click="review(row.id)">
         <span class="task-info">
          <span class="byline"><b>{{row.student}}</b><span>{{label(row.q)}}</span><span>{{concepts[row.k]}}</span></span>
          <span class="original" v-if="row.process">“{{row.process}}”</span>
          <span class="original" v-else>{{row.blank?'未作答':'作答 '+row.value}}</span>
          <span class="annotation"><CornerDownRight :size="15"/>{{row.changed?'教师修订':row.k==='K2'?'模型建议':'规则判定'}}<i></i>{{row.cause||(row.changed?'修改后待确认':'无法归因')}}</span>
         </span>
         <span class="review-link"><span class="points"><b>{{row.score}}</b> / {{row.max}} 分</span><span class="proceed">复核 <ArrowRight :size="16"/></span></span>
        </button>
        <div v-if="!priority.length" class="empty"><CircleCheck :size="24"/><b>{{pending.length?'需逐项复核的作答已确认':'全部评分项已确认'}}</b></div>
        <button class="task-foot link" v-if="normalRows.length" @click="open('bulk')"><ListChecks/>批量确认其余 {{normalRows.length}} 项 <ChevronRight/></button>
       </section>
       <section class="roster">
        <div class="spread section-head">
         <h2>学生成绩册</h2>
         <span class="sub">{{state.published?'学生可见第 '+state.version+' 版':'尚未发布'}}</span>
        </div>
        <div class="student-row rowhead"><span>学生</span><span>{{state.locked?'已发布得分':'草稿得分'}}</span><span>已答项</span><span>待复核</span><span>个人反馈</span></div>
        <div v-for="s in students" :key="s" class="student-row">
         <b>{{s}}</b>
         <span>{{summary(state.rows.filter(x=>x.student===s)).total}} <small>/ 10</small></span>
         <span>{{summary(state.rows.filter(x=>x.student===s)).answered}} <small>/ {{points.length}}</small></span>
         <span>{{pending.filter(x=>x.student===s).length}} 项</span>
         <button v-if="state.published" class="link" @click="studentView(s)">查看<ArrowUpRight/></button><span v-else class="sub">未发布</span>
        </div>
       </section>
      </div>
      <aside class="margin-col">
       <section class="progress-card">
        <div class="spread section-head"><h2>复核进度</h2><span class="progress-value">{{confirmed}} <small>/ {{stat.points}}</small></span></div>
        <div class="mini-grid">
         <div class="mini-line labels"><span></span><span v-for="p in points" :key="p">{{p}}</span></div>
         <div class="mini-line" v-for="s in students" :key="s">
          <span>{{s}}</span>
          <button v-for="r in state.rows.filter(x=>x.student===s)" :key="r.id" :class="{ok:r.ok}"
           :aria-label="s+' '+label(r.q)+(r.ok?' 已确认':' 待复核')" :title="s+' '+label(r.q)+(r.ok?' 已确认':' 待复核')" @click="review(r.id)">
           <component :is="r.ok?Check:PencilLine" :size="16"/>
          </button>
         </div>
        </div>
        <div class="legend"><span><i></i>待复核 {{pending.length}}</span><span><i></i>已确认 {{confirmed}}</span></div>
       </section>
       <section class="knowledge-card">
        <div class="spread section-head"><h2>知识点表现</h2><button class="link" @click="board()">看板<ArrowUpRight/></button></div>
        <StatsBars :rows="state.rows" @open="board"/>
       </section>
       <div class="quick-records">
        <button class="link" @click="open('trace')"><Workflow/>分析轨迹</button>
        <button class="link" @click="open('history')"><History/>修订记录</button>
       </div>
      </aside>
     </div>
  <Board v-if="page==='board'" :rows="state.rows" v-model:kind="kind" @review="review"/>
  <Review v-if="page==='review'" :state="state" :row="selectedRow" :pending="pending" :normalRows="normalRows" v-model:filter="filter"
    @choose="selected=$event" @edit="changeScore" @bulk="open('bulk')" @accept="accept" @next="nextAction" @first="review()" @trace="open('trace')"/>
  <Student v-if="page==='student'" :key="student+'-'+state.version" :student="student" :rows="currentResults" :version="state.version"/>
    </div>
   </Transition>
  </main>
 </div>
</div>
<dialog ref="dialog" class="dialog" :class="{tall:modal==='edit'}" aria-labelledby="dialogtitle" @cancel.prevent="close" @click.self="close">
 <div v-if="modal" class="dialog-body">
  <div class="spread"><h2 id="dialogtitle">{{dialogInfo[0]}}</h2><button class="ic" @click="close" aria-label="关闭"><X/></button></div>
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
      <span>{{selectedRow.k}} {{oldK.answeredMax?percent((oldK.total+change)/oldK.answeredMax*100):'证据不足'}}</span>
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
  <div v-else-if="modal==='help'" class="prose">
    <p>这是基于 3 名学生、4 个评分点的交互原型。数据只保留在本次页面中，刷新会恢复演示。</p>
    <h3>体验一次改分</h3>
    <p>打开 S02 的第 1 题，点击「修改结果」，采用列式给分示例。保存后，回到看板核对班级总分从 18 升至 19，已答仍为 9/12 点。</p>
    <h3>查看发布前后的差别</h3>
    <p>默认第 1 版已发布，第 2 版复核中。确认剩余项、确认整稿，再模拟发布。学生视角只展示当前发布版。</p>
    <button class="btn light" @click="open('fresh')">从首次复核开始</button>
  </div>
  <div v-else class="prose">
    <template v-if="modal==='bulk'">
     <p>批量确认 {{normalRows.length}} 项，包括 {{normalRows.filter(r=>!r.blank).length}} 项满分和 {{normalRows.filter(r=>r.blank).length}} 项未答。失分项和教师修订项须逐条确认。</p>
     <p class="hint">{{normalRows.map(r=>r.id).join('　')}}</p>
    </template>
    <template v-else-if="modal==='approve'||modal==='publish'">
      <p>描述统计　C01 班　·　第 {{revision}} 版　修订 {{state.rev}}</p>
      <div class="modal-stats"><b>班级 {{scoreChange()}} / {{stat.max}} 分</b><span>已确认 {{confirmed}} / 12 项</span></div>
      <StatsBars :rows="state.rows" readonly/>
      <div class="event" v-for="r in editsInDraft" :key="r.id">
        <b>{{r.student}} · {{label(r.q)}}　{{scoreChange(r.id)}} / {{r.max}} 分</b><p>个人总分　{{scoreChange(r.student)}} / 10 分（草稿）</p>
        <p>{{r.publicBasis}}</p><p>{{r.advice}}</p>
      </div>
      <p v-if="modal==='approve'">确认后仍可返回修改，改动会使整稿确认失效。学生需在发布后才能看到新结果。</p>
      <p v-else>模拟发布后，3 位学生将同时看到新版个人反馈。后续修改需另建更正稿。</p>
    </template>
    <p v-else-if="modal==='correct'">将从第 {{state.version}} 版复制一份草稿。复核状态将重置，学生继续查看原版，直到新稿发布。</p>
    <p v-else-if="modal==='reset'">清空本次演示修改，恢复到第 1 版已发布、第 2 版尚有 2 项待复核的状态。</p>
    <p v-else-if="modal==='fresh'">清空本次演示修改，开始一份未发布的作业。12 个评分点将全部回到待确认状态。</p>
  </div>
  <div class="dialog-actions" v-if="dialogInfo[1]">
    <button class="btn outline" @click="close">取消</button>
    <button class="btn primary" v-if="modal==='edit'" form="editor" type="submit">保存修订</button>
    <button class="btn primary" v-else @click="confirmDialog">{{dialogInfo[1]}}</button>
  </div>
 </div>
</dialog>
<Transition name="float"><div v-if="notification" role="status" class="toast"><CircleCheck :size="18"/>{{notification}}</div></Transition>
</template>
