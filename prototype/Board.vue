<script setup>
import {computed,ref,nextTick,onMounted,watch} from 'vue'
import {ArrowRight,ArrowUpRight,ChevronRight,Inbox,X} from 'lucide-vue-next'
import {percent} from './runtime/shapes.js'
import {gradebook,meanScore,scoreShare} from './board-model.js'
import PointBar from './PointBar.vue'

const props=defineProps({
  people:Array,edition:String,stepLabel:String,pendingCount:Number,restore:Object,
  catalog:{type:Object,required:true},stat:{type:Object,required:true},conceptStats:{type:Array,required:true}
})
const kind=defineModel('kind')
const emit=defineEmits(['review','next','inspect'])
const mean=computed(()=>meanScore(props.stat.total,props.people.length))
const full=computed(()=>props.people[0].stat.max)
const band=ref(props.restore.band),student=ref(props.restore.student)
const book=computed(()=>gradebook(props.people,kind.value,band.value))
const peak=computed(()=>Math.max(...book.value.bins.map(b=>b.count)))
const target=computed(()=>book.value.roster.find(p=>p.student===student.value))
const studentLabel=p=>p.name===p.student?p.name:p.name+' '+p.student
const matrix=ref(),panel=ref()
function syncSelection(){
  if(!book.value.roster.length)band.value=null
  if(!target.value)student.value=book.value.roster[0].student
  emit('inspect',{student:student.value,band:band.value})
}
syncSelection()
watch(()=>props.people,syncSelection)
function filter(score){
  band.value=band.value===score?null:score
  syncSelection()
}
function inspect(p){
  student.value=p.student
  syncSelection()
  if(window.matchMedia('(max-width:800px)').matches)focusSection(panel.value)
}
function focusSection(section){
  nextTick(()=>{
    section.focus({preventScroll:true})
    section.scrollIntoView({block:'start'})
  })
}
function showConcept(k){
  kind.value=kind.value===k?'all':k
  focusSection(matrix.value)
}
onMounted(()=>{
  if(kind.value!=='all'||band.value!==null)focusSection(matrix.value)
  const current=matrix.value.querySelector('.data.on')
  if(current)current.closest('.scroll-list').scrollTop=current.offsetTop-current.parentNode.offsetTop
})
</script>
<template>
<div class="analysis">
 <div class="between heading">
  <div>
   <div class="overline">{{catalog.course}}　/　{{catalog.classId}} 班</div>
   <div class="row"><h1>{{catalog.title}}</h1><small>{{edition}}</small></div>
  </div>
  <button class="plain" @click="$emit('next')"><Inbox v-if="pendingCount"/>{{pendingCount?'待复核 '+pendingCount:stepLabel}}<ArrowRight/></button>
 </div>
 <section class="distribution">
  <div class="metrics">
   <h2>全班平均分</h2>
   <div class="giant">{{mean}}<span> / {{full}}</span></div>
   <div class="rows"><span>提交人数</span><b>{{people.length}} 人</b></div>
   <div class="rows"><span>班级总分</span><b>{{stat.total}} / {{stat.max}}</b></div>
   <div class="rows"><span>未答评分项</span><b>{{stat.points-stat.answered}} 项</b></div>
   <div class="rows answered"><span>已答得分率</span><b>{{percent(stat.rate)}}<small v-if="stat.rate!==null">（{{stat.total}}/{{stat.answeredMax}}）</small></b></div>
  </div>
  <div class="hist">
   <div class="between"><h2>成绩分布</h2><small>选择分数筛选名单</small></div>
   <div class="binarea" :style="{'--bins':book.bins.length}">
    <button v-for="{count,score} of book.bins" :key="score" :aria-label="score+' 分，'+count+' 人'" :aria-pressed="band===score" :disabled="!count" :class="{muted:band!==null&&band!==score}" @click="filter(score)">
     <b v-if="count">{{count}}</b>
     <span class="blocks" :style="{'--height':126*count/peak+'px','--ratio':count/peak*100+'%'}"><i v-for="n in (peak>42?Math.min(1,count):count)" :key="n"></i></span>
     <span class="axis">{{score}}</span>
    </button>
   </div>
  </div>
 </section>
 <section class="gradebook" ref="matrix" tabindex="-1" aria-label="学生作答矩阵">
  <div class="grade-table">
   <div class="between grade-heading">
    <h2>学生成绩 <small>{{book.roster.length}} 人</small></h2>
    <Transition name="shift"><button v-if="band!==null" class="clean" @click="filter(band)" :aria-label="'清除 '+band+' 分筛选'">{{band}} 分 <X/></button></Transition>
    <div class="row tabs" role="group" aria-label="筛选知识点">
     <button v-for="(name,k) in {all:'全部',...catalog.concepts}" :key="k" :aria-pressed="kind===k" @click="kind=k">{{name}}</button>
    </div>
   </div>
   <div class="matrix-table" :class="{filtered:kind!=='all'}">
    <Transition name="shift">
     <div :key="kind+'-'+band" :style="{'--cols':book.roster[0].visible.length}">
      <div class="grid labels">
       <span>学生</span>
       <span v-for="r in book.roster[0].visible" :key="r.q" :title="catalog.concepts[r.k]+' · 满分 '+r.max">{{catalog.labels[r.q]}}<small>{{catalog.concepts[r.k]}}</small></span>
       <span>{{kind==='all'?'总分':'已答得分'}}</span>
      </div>
      <div class="scroll-list">
       <div class="grid data" v-for="p of book.roster" :key="p.student" :class="{on:student===p.student}">
        <button class="name" :aria-pressed="student===p.student" :aria-label="'查看 '+studentLabel(p)+' 详情'" @click="inspect(p)"><b>{{p.name}}</b><small v-if="p.name!==p.student">{{p.student}}</small></button>
        <button v-for="r of p.visible" :key="r.id" :class="['cell',{low:r.score!==r.max&&!r.blank,skip:r.blank}]"
          :aria-label="studentLabel(p)+' '+catalog.labels[r.q]+' '+catalog.concepts[r.k]+' '+(r.blank?'未答':r.score+' / '+r.max+' 分')+' 查看作答'" @click="$emit('review',r.id,'all')">
         {{r.blank?'未答':r.score}}
        </button>
        <button class="sum" @click="inspect(p)" :aria-pressed="student===p.student"
          :aria-label="(kind==='all'?'总分 '+p.total:p.stat.rate===null?'证据不足':'已答得分 '+p.stat.total+' / '+p.stat.answeredMax)+'，查看 '+studentLabel(p)+' 详情'">
         <b v-if="kind==='all'">{{p.total}}</b>
         <b v-else-if="p.stat.rate!==null">{{p.stat.total}} / {{p.stat.answeredMax}}</b>
         <small v-else>证据不足</small>
        </button>
       </div>
      </div>
     </div>
    </Transition>
   </div>
   <div class="between table-note">
    <div class="row legend" aria-live="polite">
     <span v-for="(item,i) in ['满分','已答失分','未答']" :key="item"><i></i>{{item}} {{book.counts[i]}} 项</span>
    </div>
    <small>{{kind==='all'?'点学生看详情，点分数看原答':'个人得分仅统计该知识点已答部分'}}</small>
   </div>
  </div>
  <aside class="student-panel" ref="panel" tabindex="-1" aria-label="学生详情">
   <Transition name="shift">
    <div :key="student">
     <div class="row pupil"><span class="avatar" :class="'h'+(target.n%5)">{{target.name[0]}}</span><h2>{{target.name}}</h2><small v-if="target.name!==student">{{student}}</small></div>
     <small>整份作业 · 满分 {{full}} 分</small>
     <div class="barline"><span>个人总分</span><span><i :style="{transform:'scaleX('+scoreShare(target.total,full)+')'}"></i></span><b>{{typeof target.total==='number'?target.total.toFixed(2):target.total}}</b></div>
     <div class="barline avg"><span>班级均分</span><span><i :style="{transform:'scaleX('+scoreShare(stat.total,stat.max)+')'}"></i></span><b>{{mean}}</b></div>
     <h3>逐题作答</h3>
     <button class="tiny" v-for="r in target.rows" :key="r.id" @click="$emit('review',r.id,'all')" :aria-label="'查看 '+student+' '+catalog.labels[r.q]+' 复核'">
      <b>{{catalog.labels[r.q]}}</b><span>{{catalog.concepts[r.k]}}</span><span>{{r.blank?'未答':r.score+' / '+r.max}}</span>
      <span class="row">{{r.ok?'查看':'复核'}}<ArrowUpRight/></span>
     </button>
    </div>
   </Transition>
  </aside>
 </section>
 <section class="compare">
  <div class="between"><h2>知识点对比</h2><small>分值分布包含未答部分</small></div>
  <div class="comparison labels"><span>知识点</span><span>分值分布</span><span>作答情况</span><span>已答得分率</span></div>
  <button v-for="s in conceptStats" :key="s.k" class="comparison statline" :aria-pressed="kind===s.k" @click="showConcept(s.k)">
   <b class="row">{{s.name}}<ChevronRight/></b>
   <span class="scale"><PointBar :stat="s"/><small>已获 {{s.total}}/{{s.max}} 分　失分 {{s.lost}} 分　未答 {{s.blankMax}} 分</small></span>
   <span class="coverage">{{s.people}} / {{people.length}} 人<small>已答 {{s.answered}} / {{s.points}} 项</small></span>
   <span class="rate"><strong>{{percent(s.rate)}}</strong><small v-if="s.rate!==null">得分 {{s.total}}/{{s.answeredMax}}</small></span>
  </button>
  <p class="subtle">未答项在作业中计 0 分，计算已答得分率时不计入分母。</p>
 </section>
</div>
</template>
<style scoped src="./board.css"></style>
