<script setup>
import {computed,ref,watch,onMounted,onBeforeUnmount,nextTick} from 'vue'
import {ArrowDown,ArrowUp,ArrowRight,ArrowUpRight,Check,CheckCheck,ChevronDown,ChevronRight,ChevronLeft,Inbox,ListFilter,ListChecks,Search,X,History,Workflow,Table2,FileText,PenLine} from 'lucide-vue-next'
import {label} from './runtime/shapes.js'
import StatsBars from './StatsBars.vue'

const props=defineProps({
 reviewing:Boolean, state:Object, people:Array, list:Array, active:Object, pending:Array, normalCount:Number,
 filters:Object, stat:Object, edition:String, stepLabel:String, buffers:Object,
 catalog:Object, conceptStats:Array, connected:Boolean, writable:Boolean, busy:Boolean
})
const emit=defineEmits(['reviewCurrent','filter','choose','review','board','student','bulk','accept','next','open'])
const current=computed(()=>props.list.length?props.active:null)
const pointer=computed(()=>props.list.findIndex(r=>r.id===props.active.id))
const personMap=computed(()=>new Map(props.people.map(p=>[p.student,p])))
const pupil=computed(()=>current.value&&personMap.value.get(current.value.student))
const mobileList=ref(false),ledger=ref(false),queue=ref(),queueSearch=ref(),decision=ref()
const modes=[['pending','待复核'],['done','已确认'],['all','全部']]
const counts=computed(()=>({pending:props.pending.length,done:props.stat.points-props.pending.length,all:props.stat.points}))
function pointName(q){
 return props.connected?props.catalog.labels[q]:label(q)
}
function filter(part){
 emit('filter',part)
 ledger.value=false
}
function pick(r){
 emit('choose',r.id)
 mobileList.value=false
 ledger.value=false
}
function move(step){
 const next=props.list[pointer.value+step]
 if(next)pick(next)
}
function reveal(section){
 section.focus({preventScroll:true})
 section.scrollIntoView({block:'start'})
}
function key(e){
 if(document.querySelector('dialog[open],.pop')||e.altKey||e.metaKey||e.ctrlKey||e.isComposing)return
 if(e.key==='Escape'&&mobileList.value){
  e.preventDefault()
  mobileList.value=false
  return
 }
 if(e.target.closest('input,textarea,select,[contenteditable]'))return
 if(e.key==='Enter'&&e.repeat){e.preventDefault();return}
 if(ledger.value||!current.value)return
 if(e.target!==document.body&&e.target.tagName!=='MAIN'&&!e.target.closest('.person'))return
 if(e.key==='ArrowDown'||e.key==='ArrowUp'){
  e.preventDefault()
  if(mobileList.value){
   const next=props.list[pointer.value+(e.key==='ArrowUp'?-1:1)]
   if(next)emit('choose',next.id)
  }else move(e.key==='ArrowUp'?-1:1)
  if(e.target.closest('.person'))nextTick(()=>queue.value?.querySelector('.is-active')?.focus({preventScroll:true}))
 }
 if(!mobileList.value&&e.key==='Enter'&&(e.target===document.body||e.target.tagName==='MAIN')){
  e.preventDefault()
  if(!props.reviewing)emit('reviewCurrent')
  else if((!props.connected||props.writable)&&!props.busy&&!current.value.ok)emit('accept')
 }
}
function keepVisible(){
 const el=queue.value?.querySelector('.is-active')
 if(el){
  const y=el.offsetTop-queue.value.scrollTop
  if(y<0)queue.value.scrollTop=el.offsetTop
  else if(y+el.offsetHeight>queue.value.clientHeight)queue.value.scrollTop=el.offsetTop+el.offsetHeight-queue.value.clientHeight
 }
}
watch([()=>current.value?.id,()=>props.filters.mode,()=>props.filters.question,()=>props.filters.term,mobileList],()=>nextTick(keepVisible))
watch(mobileList,show=>nextTick(()=>{
 if(show){
  const target=queue.value?.querySelector('.is-active')??queueSearch.value
  target?.focus({preventScroll:true})
 }else if(compact?.matches)document.querySelector('.desk .paperbar .compact,.desk .finished .compact')?.focus({preventScroll:true})
}))
watch(()=>props.reviewing,()=>{ledger.value=false;mobileList.value=false})
let compact
function closeWideList(){if(!compact.matches)mobileList.value=false}
onMounted(()=>{
 compact=window.matchMedia('(max-width:900px)')
 compact.addEventListener('change',closeWideList)
 document.addEventListener('keydown',key)
 keepVisible()
})
onBeforeUnmount(()=>{
 compact.removeEventListener('change',closeWideList)
 document.removeEventListener('keydown',key)
})
</script>
<template>
<div class="desk" :class="{browse:mobileList,reviewing,connected}">
 <aside class="left">
  <div class="inbox-head">
   <div class="between">
    <h2>复核队列</h2>
    <label class="qSelect"><ListFilter/><select aria-label="筛选题号" :value="filters.question" @change="filter({question:$event.target.value})">
     <option value="all">全部题目</option><option v-for="p of catalog.points" :key="p" :value="p">{{catalog.labels[p]}}</option>
    </select><ChevronDown/></label>
    <button aria-label="关闭队列" class="compact" @click="mobileList=false"><X/></button>
   </div>
   <label class="search"><Search/><input ref="queueSearch" :value="filters.term" @input="filter({term:$event.target.value})" type="search" :placeholder="connected?'搜索学生代号、题号或错因':'搜索学生、学号或错因'" aria-label="搜索复核队列"></label>
   <div class="list-tabs">
    <button v-for="[key,name] in modes" :key="key" :aria-pressed="filters.mode===key" :class="{active:filters.mode===key}" @click="filter({mode:key})">{{name}} <b>{{counts[key]}}</b></button>
   </div>
  </div>
  <div class="queue" ref="queue">
   <button v-for="r of list" :key="r.id" class="person" :class="{'is-active':current.id===r.id}" @click="pick(r)" :aria-pressed="current.id===r.id">
    <span v-if="!connected" class="avatar" :class="'h'+(personMap.get(r.student).n%5)">{{personMap.get(r.student).name[0]}}</span>
    <span class="who"><b>{{personMap.get(r.student).name}}</b><small>{{!connected&&buffers[r.id]?'未保存修改':r.everAdjusted?'曾改分 · '+r.score+' / '+r.max:r.blank?'本项未答':r.cause||(r.score===r.max?'回答正确':'无法归因')}}</small></span>
    <span class="tail"><span><template v-if="!connected">{{r.student}} · </template>{{catalog.labels[r.q]}}</span><span v-if="!r.ok" class="dot" role="img" aria-label="待复核"></span><Check v-else aria-label="已确认"/></span>
   </button>
   <p class="quiet" v-if="!list.length">当前列表为空</p>
  </div>
  <button class="bulk-btn" v-if="(!connected||writable)&&normalCount"  :disabled="busy" @click="emit('bulk')"><ListChecks/>批量确认全班 {{normalCount}} 项</button>
  <div class="keynote"><kbd><ArrowUp/></kbd><kbd><ArrowDown/></kbd> 切换作答</div>
 </aside>
 <section v-if="!reviewing&&ledger" class="center ledger-center" :inert="mobileList">
  <div class="between paperbar"><button class="compact" aria-label="打开复核队列" @click="mobileList=true"><Inbox/>队列</button><b>学生成绩册</b><button class="plain" @click="ledger=false"><FileText/>原答预览</button></div>
  <div class="ledger-wrap">
   <div class="ledger">
    <div class="between"><h2>{{catalog.title}}</h2><small>{{state.published?'学生可见第 '+state.version+' 版':state.version?'当前快照未发布，学生仍看第 '+state.version+' 版':'尚未发布'}}</small></div>
    <div class="roster-head roster-line"><span>学生</span><span>{{state.initial?'初判':state.locked?'发布':'草稿'}}得分</span><span>已答</span><span>待复核</span><span>个人反馈</span></div>
    <div v-for="p of people" :key="p.student" class="roster-line">
     <span><b>{{p.name}}</b><small v-if="!connected">{{p.student}}</small></span>
     <span>{{p.stat.total}} / {{p.stat.max}}</span>
     <span>{{p.stat.answered}} / {{p.stat.points}}</span>
     <span>{{p.rows.filter(r=>!r.ok).length}} 项</span>
     <button v-if="state.published" class="link" :aria-label="'查看反馈 · '+p.name" @click="emit('student',p.student)">{{connected?'查看反馈':'查看'}}<ArrowUpRight/></button><small v-else>未发布</small>
    </div>
   </div>
  </div>
 </section>
 <section v-else-if="current" class="center" :inert="mobileList">
  <div class="between paperbar">
   <button @click="mobileList=true" class="compact"><Inbox/>队列</button>
   <div class="row breadcrumb"><span>{{catalog.course}}</span><ChevronRight/><span>{{catalog.title}}</span><ChevronRight/><span>{{catalog.labels[current.q]}}</span></div>
   <div class="row arrows"><button class="ledger-toggle" v-if="!reviewing" @click="ledger=true"><Table2/>成绩册</button><button v-else class="compact" @click="reveal(decision)">{{connected?'评分详情':'反馈预览'}}</button><button :disabled="pointer===0" aria-label="上一份" @click="move(-1)"><ChevronLeft/></button><span>{{pointer+1}} / {{list.length}}</span><button :disabled="pointer===list.length-1" aria-label="下一份" @click="move(1)"><ChevronRight/></button></div>
  </div>
  <div class="sheet-wrap">
   <article class="paper" :key="current.id">
    <div class="auth"><b>{{pupil.name}}</b><span v-if="!connected">{{current.student}}</span><span>{{catalog.classId}} 班</span></div>
    <div class="prompt"><b>{{catalog.labels[current.q]}}</b><h1>{{catalog.exercises[current.q]}}</h1></div>
    <div class="manuscript">
     <div class="origin">解题过程</div>
     <div class="hand" v-if="current.process">{{current.process}}</div>
     <p v-else class="absent">{{current.blank?'未作答':'学生未提供解题过程'}}</p>
     <div class="hand answer" v-if="!current.blank" :class="{marked:current.original!==current.max}">答<span class="equals">=</span><strong>{{current.value}}</strong></div>
    </div>
    <div class="between paper-end"><div>参考答案 <b>{{current.standard}}</b></div><span>{{catalog.concepts[current.k]}}</span></div>
   </article>
  </div>
  <div class="bottom-center">
   <button @click="emit('open','trace')"><Workflow/>分析轨迹</button>
   <span class="paper-foot">{{catalog.paperSource}}</span>
   <button v-if="reviewing&&(!connected||!state.initial)" @click="emit('open','history')"><History/>修订记录</button>
   <button v-if="!reviewing" class="paper-review" :class="{pending:!current.ok}" @click="emit('reviewCurrent')">{{connected||state.locked?'查看评分':current.ok?'查看复核结果':'复核此项'}}<ArrowRight/></button>
  </div>
 </section>
  <section v-else class="finished" :inert="mobileList">
  <button class="compact" aria-label="打开复核队列" @click="mobileList=true"><Inbox/>复核队列</button>
  <CheckCheck/>
  <h2>{{filters.term||filters.question!=='all'?'没有符合条件的作答':filters.mode==='done'?'暂无已确认项':'待复核项已全部处理'}}</h2>
  <button class="plain" v-if="filters.term||filters.question!=='all'" @click="filter({question:'all',term:''})">清空筛选</button>
  <button v-else class="plain" @click="filter({mode:'all'})">查看全部评分项</button>
  <button v-if="!reviewing" class="plain" @click="ledger=true">学生成绩册</button>
  <button v-if="reviewing&&(!connected||writable)" class="solid"  :disabled="busy" @click="emit('next')">{{stepLabel}}</button>
 </section>
 <aside v-if="!reviewing" class="notes overview" :inert="mobileList">
  <div class="between"><h2>作业概况</h2><small>{{edition}}</small></div>
  <div class="metrics">
   <div><small>提交人数</small><b>{{people.length}}</b></div>
   <div><small>已答评分项</small><b>{{stat.answered}}<span> / {{stat.points}}</span></b></div>
   <div><small>班级总分</small><b>{{stat.total}}<span> / {{stat.max}}</span></b></div>
  </div>
  <div class="between summary-title"><h3>复核进度</h3><small>已确认 {{counts.done}} / {{stat.points}} 项</small></div>
  <div class="mini-grid" :style="{'--points':catalog.points.length}" role="group" aria-label="按学生和题目查看复核状态">
   <div class="mini-line labels"><button @click="filter({mode:'all',term:'',question:'all'})" aria-label="全部评分项">全部</button><span v-for="p of catalog.points" :key="p" :title="catalog.labels[p]">{{catalog.labels[p]}}</span></div>
   <div class="mini-line" v-for="p of people" :key="p.student">
    <span :title="p.student">{{p.student}}</span>
    <button v-for="r of p.rows" :key="r.id" :class="{ok:r.ok}" @click="emit('review',r.id,'all')"
      :aria-label="r.student+' '+pointName(r.q)+(r.ok?' 已确认':' 待复核')" :title="p.name+' · '+pointName(r.q)+(r.ok?' 已确认':' 待复核')">
     <component :is="r.ok?Check:PenLine"/>
    </button>
   </div>
  </div>
  <div class="progress-key between"><span><PenLine/>待复核 {{pending.length}}</span><button class="link" @click="ledger=true">学生成绩册 <ArrowUpRight/></button></div>
  <section class="knowledge-card">
   <div class="between summary-title"><h3>知识点表现</h3><button class="link" @click="emit('board')">学情看板<ArrowUpRight/></button></div>
   <StatsBars :data="conceptStats" @open="emit('board',$event)"/>
  </section>
  <div class="action" v-if="!connected||current||writable">
   <button v-if="(!connected||writable)&&normalCount" class="plain"  :disabled="busy" @click="emit('bulk')"><ListChecks/>批量确认全班 {{normalCount}} 项</button>
   <button class="solid primary"  :disabled="busy" @click="connected&&!writable||current&&!current.ok?emit('reviewCurrent'):emit('next')">{{connected&&!writable?'查看本项评分':stepLabel}} <ArrowRight/></button>
  </div>
 </aside>
 <aside v-else-if="current" class="notes decision" :inert="mobileList" ref="decision" tabindex="-1" aria-label="评分与反馈">
  <slot name="review" :row="current" :has-next="list.some(r=>!r.ok&&r.id!==current.id)"/>
 </aside>
</div>
</template>
