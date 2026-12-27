<script setup>
import {computed,ref,watch,onMounted,onBeforeUnmount,nextTick} from 'vue'
import {ArrowDown,ArrowUp,ArrowRight,ArrowUpRight,Check,CheckCheck,ChevronDown,ChevronRight,ChevronLeft,Inbox,ListFilter,ListChecks,Search,X,History,Workflow,Table2,FileText,PenLine} from 'lucide-vue-next'
import {concepts,exercises,points,summary,label} from './model.js'
import StatsBars from './StatsBars.vue'
import Review from './Review.vue'

const props=defineProps({
 reviewing:Boolean, state:Object, people:Array, list:Array, active:Object, pending:Array, normalCount:Number,
 filters:Object, stat:Object, edition:String, stepLabel:String, buffers:Object
})
const emit=defineEmits(['reviewCurrent','filter','choose','review','board','student','edit','bulk','accept','next','open','buffer','discard'])
const current=computed(()=>props.list.length?props.active:null)
const pointer=computed(()=>props.list.findIndex(r=>r.id===props.active.id))
const personMap=computed(()=>new Map(props.people.map(p=>[p.student,p])))
const pupil=computed(()=>current.value&&personMap.value.get(current.value.student))
const mobileList=ref(false),ledger=ref(false),queue=ref(),decision=ref()
const modes=[['pending','待复核'],['done','已确认'],['all','全部']]
const counts=computed(()=>({pending:props.pending.length,done:props.stat.points-props.pending.length,all:props.stat.points}))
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
 if(document.querySelector('dialog[open],.pop')||e.altKey||e.metaKey||e.ctrlKey||e.target.closest('input,textarea,select,[contenteditable]'))return
 if(e.key==='Enter'&&e.repeat){e.preventDefault();return}
 if(e.key==='Escape')mobileList.value=false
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
  else if(!current.value.ok)emit('accept')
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
watch([()=>props.active.id,()=>props.filters.mode,()=>props.filters.question,()=>props.filters.term,mobileList],()=>nextTick(keepVisible))
watch(mobileList,show=>nextTick(()=>{
 if(show)queue.value?.querySelector('.is-active')?.focus({preventScroll:true})
 else if(compact?.matches)document.querySelector('.desk .paperbar .compact,.desk .finished .compact')?.focus({preventScroll:true})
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
<div class="desk" :class="{browse:mobileList,reviewing}">
 <aside class="left">
  <div class="inbox-head">
   <div class="between">
    <h2>复核队列</h2>
    <label class="qSelect"><ListFilter/><select aria-label="筛选题号" :value="filters.question" @change="filter({question:$event.target.value})">
     <option value="all">全部题目</option><option v-for="p of points" :key="p" :value="p">{{p}}</option>
    </select><ChevronDown/></label>
    <button aria-label="关闭队列" class="compact" @click="mobileList=false"><X/></button>
   </div>
   <label class="search"><Search/><input :value="filters.term" @input="filter({term:$event.target.value})" type="search" placeholder="搜索学生、学号或错因" aria-label="搜索复核队列"></label>
   <div class="list-tabs">
    <button v-for="[key,name] in modes" :key="key" :aria-pressed="filters.mode===key" :class="{active:filters.mode===key}" @click="filter({mode:key})">{{name}} <b>{{counts[key]}}</b></button>
   </div>
  </div>
  <div class="queue" ref="queue">
   <button v-for="r of list" :key="r.id" class="person" :class="{'is-active':current.id===r.id}" @click="pick(r)" :aria-pressed="current.id===r.id">
    <span class="avatar" :class="'h'+(personMap.get(r.student).n%5)">{{personMap.get(r.student).name[0]}}</span>
    <span class="who"><b>{{personMap.get(r.student).name}}</b><small>{{buffers[r.id]?'未保存修改':r.everAdjusted?'曾改分 · '+r.score+' / '+r.max:r.blank?'本项未答':r.cause||(r.score===r.max?'回答正确':'无法归因')}}</small></span>
    <span class="tail">{{r.student}} · {{r.q}}<span v-if="!r.ok"></span><Check v-else/></span>
   </button>
   <p class="quiet" v-if="!list.length">当前列表为空</p>
  </div>
  <button class="bulk-btn" v-if="normalCount" @click="emit('bulk')"><ListChecks/>批量确认全班 {{normalCount}} 项</button>
  <div class="keynote"><kbd><ArrowUp/></kbd><kbd><ArrowDown/></kbd> 切换作答</div>
 </aside>
 <section v-if="!reviewing&&ledger" class="center ledger-center" :inert="mobileList">
  <div class="between paperbar"><button class="compact" aria-label="打开复核队列" @click="mobileList=true"><Inbox/>队列</button><b>学生成绩册</b><button class="plain" @click="ledger=false"><FileText/>原答预览</button></div>
  <div class="ledger-wrap">
   <div class="ledger">
    <div class="between"><h2>描述统计</h2><small>{{state.published?'学生可见第 '+state.version+' 版':'尚未发布'}}</small></div>
    <div class="roster-head roster-line"><span>学生</span><span>{{state.locked?'发布':'草稿'}}得分</span><span>已答</span><span>待复核</span><span>个人反馈</span></div>
    <div v-for="p of people" :key="p.student" class="roster-line">
     <span><b>{{p.name}}</b><small>{{p.student}}</small></span>
     <span>{{summary(p.rows).total}} / {{summary(p.rows).max}}</span>
     <span>{{summary(p.rows).answered}} / {{points.length}}</span>
     <span>{{p.rows.filter(r=>!r.ok).length}} 项</span>
     <button v-if="state.published" class="link" @click="emit('student',p.student)">查看<ArrowUpRight/></button><small v-else>未发布</small>
    </div>
   </div>
  </div>
 </section>
 <section v-else-if="current" class="center" :inert="mobileList">
  <div class="between paperbar">
   <button @click="mobileList=true" class="compact"><Inbox/>队列</button>
   <div class="row breadcrumb">统计学基础 <ChevronRight/> 描述统计 <ChevronRight/> {{current.q}}</div>
   <div class="row arrows"><button class="ledger-toggle" v-if="!reviewing" @click="ledger=true"><Table2/>成绩册</button><button v-else class="compact" @click="reveal(decision)">反馈预览</button><button :disabled="pointer===0" aria-label="上一份" @click="move(-1)"><ChevronLeft/></button><span>{{pointer+1}} / {{list.length}}</span><button :disabled="pointer===list.length-1" aria-label="下一份" @click="move(1)"><ChevronRight/></button></div>
  </div>
  <div class="sheet-wrap">
   <article class="paper" :key="current.id">
    <div class="auth"><b>{{pupil.name}}</b><span>{{current.student}}</span><span>C01 班</span></div>
    <div class="prompt"><b>{{current.q}}</b><h1>{{exercises[current.q]}}</h1></div>
    <div class="manuscript">
     <div class="origin">解题过程</div>
     <div class="hand" v-if="current.process">{{current.process}}</div>
     <p v-else class="absent">{{current.blank?'未作答':'学生未提供解题过程'}}</p>
     <div class="hand answer" v-if="!current.blank" :class="{marked:current.original<current.max}">答<span class="equals">=</span><strong>{{current.value}}</strong></div>
    </div>
    <div class="between paper-end"><div>参考答案 <b>{{current.standard}}</b></div><span>{{concepts[current.k]}}</span></div>
   </article>
  </div>
  <div class="bottom-center">
   <button @click="emit('open','trace')"><Workflow/>分析轨迹</button>
   <span class="paper-foot">模拟原答 · 文字排版</span>
   <button v-if="reviewing" @click="emit('open','history')"><History/>修订记录</button>
   <button v-else class="paper-review" :class="{pending:!current.ok}" @click="emit('reviewCurrent')">{{state.locked?'查看评分':current.ok?'查看复核结果':'复核此项'}}<ArrowRight/></button>
  </div>
 </section>
  <section v-else class="finished" :inert="mobileList">
  <button class="compact" aria-label="打开复核队列" @click="mobileList=true"><Inbox/>复核队列</button>
  <CheckCheck/>
  <h2>{{filters.term||filters.question!=='all'?'没有符合条件的作答':filters.mode==='done'?'暂无已确认项':'待复核项已全部处理'}}</h2>
  <button class="plain" v-if="filters.term||filters.question!=='all'" @click="filter({question:'all',term:''})">清空筛选</button>
  <button v-else class="plain" @click="filter({mode:'all'})">查看全部评分项</button>
  <button v-if="!reviewing" class="plain" @click="ledger=true">学生成绩册</button>
  <button v-if="reviewing" class="solid" @click="emit('next')">{{stepLabel}}</button>
 </section>
 <aside v-if="!reviewing" class="notes overview" :inert="mobileList">
  <div class="between"><h2>作业概况</h2><small>{{edition}}</small></div>
  <div class="metrics">
   <div><small>提交人数</small><b>{{people.length}}</b></div>
   <div><small>已答评分项</small><b>{{stat.answered}}<span> / {{stat.points}}</span></b></div>
   <div><small>班级总分</small><b>{{stat.total}}<span> / {{stat.max}}</span></b></div>
  </div>
  <div class="between summary-title"><h3>复核进度</h3><small>已确认 {{counts.done}} / {{stat.points}} 项</small></div>
  <div class="mini-line labels"><button @click="filter({mode:'all',term:'',question:'all'})" aria-label="全部评分项">全部</button><span v-for="p of points" :key="p">{{p}}</span></div>
  <div class="mini-grid" aria-label="按学生和题目查看复核状态">
   <div class="mini-line" v-for="p of people" :key="p.student">
    <span>{{p.student}}</span>
    <button v-for="r of p.rows" :key="r.id" :class="{ok:r.ok}" @click="emit('review',r.id,'all')"
      :aria-label="r.student+' '+label(r.q)+(r.ok?' 已确认':' 待复核')" :title="p.name+' · '+label(r.q)+(r.ok?' 已确认':' 待复核')">
     <component :is="r.ok?Check:PenLine"/>
    </button>
   </div>
  </div>
  <div class="progress-key between"><span><PenLine/>待复核 {{pending.length}}</span><button class="link" @click="ledger=true">学生成绩册 <ArrowUpRight/></button></div>
  <section class="knowledge-card">
   <div class="between summary-title"><h3>知识点表现</h3><button class="link" @click="emit('board')">学情看板<ArrowUpRight/></button></div>
   <StatsBars :rows="state.rows" @open="emit('board',$event)"/>
  </section>
  <div class="action">
   <button v-if="normalCount" class="plain" @click="emit('bulk')"><ListChecks/>批量确认全班 {{normalCount}} 项</button>
   <button class="solid primary" @click="current&&!current.ok?emit('reviewCurrent'):emit('next')">{{stepLabel}} <ArrowRight/></button>
  </div>
 </aside>
 <aside v-else-if="current" class="notes decision" :inert="mobileList" ref="decision" tabindex="-1" aria-label="评分与反馈">
  <Review :key="current.id" :state="state" :row="current" :has-next="list.some(r=>!r.ok&&r.id!==current.id)" :normal-count="normalCount"
    :draft="buffers[current.id]" :edition="edition" :step-label="stepLabel"
    @edit="emit('edit')" @accept="emit('accept')" @next="emit('next')" @bulk="emit('bulk')"
    @buffer="emit('buffer',$event)" @discard="emit('discard')"/>
 </aside>
</div>
</template>
