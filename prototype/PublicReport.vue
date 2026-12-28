<script setup>
import {computed,ref,watch,nextTick,onBeforeUnmount} from 'vue'
import {ArrowDown,BookOpen,Clock} from 'lucide-vue-next'
import {createSelection} from './runtime/workspace.js'
import {decimalKey,percent,requireData} from './runtime/shapes.js'
import StatsBars from './StatsBars.vue'
import MeanMedianExperiment from './MeanMedianExperiment.vue'

const props=defineProps({api:Object,workId:String,teacher:Boolean,person:Object,people:Array,visible:Boolean,releaseNo:Number})
const emit=defineEmits(['choose','expired'])
const selection=createSelection(),practice=createSelection()
const data=ref(null),error=ref(''),pending=ref(false),versionNotice=ref('')
const selected=ref(null),study=ref(),feedback=ref()
const answer=ref(''),result=ref(''),checking=ref(false)
const last=ref(9),guess=ref(null)

const workPath=computed(()=>'/me/reports/'+encodeURIComponent(props.workId))
const active=computed(()=>data.value?.items.find(item=>item.point_id===selected.value))
const totals=computed(()=>data.value&&metrics(data.value.report))
const needsPractice=item=>item.status==='blank'||decimalKey(item.score)!==decimalKey(item.max_score)
const canPractice=computed(()=>active.value&&!props.teacher&&needsPractice(active.value))
const experiment=computed(()=>active.value&&Object.hasOwn(data.value.practice_templates??{},active.value.point_id)
  &&data.value.practice_templates[active.value.point_id]==='mean_median_three_v1')
const stats=computed(()=>{
  const {items,report,concept_names:names}=data.value
  return [...new Set(items.map(item=>item.concept_id))].map(k=>({
    k,name:names&&Object.hasOwn(names,k)?names[k]:k,...metrics(report.by_concept[k])
  }))
})

function metrics(value){
  const coverage=value?.point_coverage
  requireData(Array.isArray(coverage)&&coverage.length===2&&coverage.every(Number.isSafeInteger)&&
    coverage[0]>=0&&coverage[0]<=coverage[1]&&typeof value.earned==='string'&&
    typeof value.max_score==='string'&&typeof value.answered_max==='string'&&
    (value.rate===null||typeof value.rate==='string'&&decimalKey(value.rate)!==null&&Number(value.rate)<=100&&Number(value.rate)>=0),
    '反馈统计无效')
  return {answered:coverage[0],points:coverage[1],total:value.earned,max:value.max_score,
    answeredMax:value.answered_max,rate:value.rate===null?null:Number(value.rate)}
}
function resetPractice(){
  practice.cancel()
  checking.value=false
  answer.value=''
  result.value=''
}
function choose(pointId){
  if(selected.value===pointId)return
  resetPractice()
  selected.value=pointId
  resetExperiment()
}
function resetExperiment(){
  last.value=9
  guess.value=null
}
function move(n,choice=null){
  last.value=n
  guess.value=choice
}
function reveal(section){
  section.focus({preventScroll:true})
  section.scrollIntoView({block:'start'})
}
function firstPoint(items){
  return (items.find(needsPractice)??items[0]).point_id
}
function openConcept(concept){
  choose(firstPoint(data.value.items.filter(item=>item.concept_id===concept)))
  nextTick(()=>reveal(study.value))
}
function scoreLabel(item){
  return item.status==='blank'?'未答':item.score+' / '+item.max_score
}
function clearResult(){
  practice.cancel()
  checking.value=false
  result.value=''
}

async function load(){
  selection.cancel()
  choose(null)
  data.value=null
  error.value=''
  pending.value=false
  if(!props.workId||props.teacher&&(!props.visible||!props.person))return
  const path=props.teacher?'/works/'+encodeURIComponent(props.workId)+'/published/submissions?sub_id='+encodeURIComponent(props.person.subId)
    :workPath.value
  pending.value=true
  try{
    await selection.run(signal=>props.api.get(path,signal),report=>{
      requireData(report&&report.work_id===props.workId&&Number.isSafeInteger(report.release_no)&&
        report.release_no>0,'反馈内容与作业不符')
      requireData(Array.isArray(report.items)&&report.items.length>0&&report.items.every(item=>item&&
        typeof item.point_id==='string'&&item.point_id&&typeof item.concept_id==='string'&&item.concept_id&&
        typeof item.prompt==='string'&&decimalKey(item.score)!==null&&decimalKey(item.max_score)!==null&&
        typeof item.public_basis==='string'&&(item.status==='blank'?item.raw_value===null:
          item.status==='answered'&&typeof item.raw_value==='string'))&&
        new Set(report.items.map(item=>item.point_id)).size===report.items.length,'反馈明细无效')
      const groups=report.report?.by_concept
      requireData(groups&&report.items.every(item=>Object.hasOwn(groups,item.concept_id)),'反馈知识点缺失')
      metrics(report.report)
      for(const stat of Object.values(groups))metrics(stat)
      data.value=report
      selected.value=firstPoint(report.items)
      pending.value=false
    })
  }catch(e){
    pending.value=false
    if(e.status===401)emit('expired',e)
    else if(e.status!==404)error.value=e.message
  }
}
async function tryAnswer(){
  if(!canPractice.value||checking.value)return
  const value=answer.value.trim()
  if(decimalKey(value)===null){
    result.value='请输入整数或小数，例如 3 或 3.5。'
    return
  }
  const body={point_id:active.value.point_id,release_no:data.value.release_no,answer:value}
  checking.value=true
  result.value=''
  try{
    await practice.run(signal=>props.api.post(workPath.value+'/practice',body,signal),response=>{
      requireData(typeof response?.correct==='boolean','补练结果无效')
      result.value=response.correct?'回答正确。':'再想一想，检查计算后重试。'
      checking.value=false
    })
  }catch(e){
    checking.value=false
    if(e.status===401)emit('expired',e)
    else if(e.status===409){
      versionNotice.value='反馈版本已更新，请核对当前反馈后再补练。'
      await load()
    }else result.value='无法核对答案，请稍后重试。'
  }
}
watch(()=>[props.api,props.workId,props.teacher,props.person?.subId,props.visible,props.releaseNo],()=>{
  versionNotice.value=''
  load()
},{immediate:true})
onBeforeUnmount(()=>{selection.cancel();practice.cancel()})
</script>

<template>
<section v-if="teacher" class="report-heading between">
 <h1>已发布反馈</h1>
 <select v-if="people&&visible" aria-label="选择学生" :value="person?.student" @change="emit('choose',$event.target.value)">
  <option v-for="p in people" :key="p.student" :value="p.student">{{p.name}}</option>
 </select>
</section>
<p v-if="versionNotice" class="version-notice" role="status">{{versionNotice}}</p>
<section v-if="pending||error||!data" class="not-yet">
 <p v-if="pending" role="status">正在读取反馈…</p>
 <div v-else-if="error" role="alert">{{error}} <button class="plain" @click="load">重试</button></div>
 <template v-else>
  <Clock aria-hidden="true"/><component :is="teacher?'h2':'h1'">反馈尚未发布</component>
  <p>当前作业还没有可查看的已发布反馈。</p>
 </template>
</section>
<div v-else class="student-view" :class="{lesson:experiment}">
 <section class="learn-text" ref="study" tabindex="-1" aria-label="逐题反馈">
  <div class="between overall">
   <span>第 {{data.release_no}} 版 · 已答 {{totals.answered}} / {{totals.points}} 项</span>
   <span class="student-score"><strong>{{totals.total}}</strong> / {{totals.max}} 分</span>
  </div>
  <div class="choices" role="group" aria-label="选择评分点">
   <button v-for="item in data.items" :key="item.point_id" :aria-label="item.point_id+' '+scoreLabel(item)+(item.status==='blank'?'':' 分')"
    :aria-pressed="selected===item.point_id" @click="choose(item.point_id)">
    <span>{{item.point_id}}</span><span class="question-score">{{scoreLabel(item)}}</span>
   </button>
  </div>
  <div class="course row"><BookOpen aria-hidden="true"/>{{active.point_id}}</div>
  <template v-if="experiment">
   <component :is="teacher?'h2':'h1'" class="experiment-title">中间的数，<br>为什么是 <em>4</em>？</component>
   <p><template v-if="active.process">{{teacher?'学生写下了':'你写下了'}}“{{active.process}}”。</template>2、4、9 的平均数是 <b>5</b>。找中位数时，先排序，再看哪个数排在正中间。</p>
   <div class="challenge">
    <h3>把 9 换成 12，哪个值会变？</h3>
    <div class="row answer-buttons">
     <button v-for="(option,n) in ['平均数','中位数','都会变']" :key="option" class="plain" @click="move(12,n)" :aria-pressed="guess===n">{{option}}</button>
    </div>
    <Transition name="swap">
     <p v-if="guess!==null" role="status">{{guess===0?'答对了。':'再看一下中间的位置。'}}最后一个数变成 12 时，平均数是 6，排第二的还是 4。</p>
    </Transition>
   </div>
   <button class="jump" @click="reveal(feedback)">查看批注{{canPractice?'与补练':''}}<ArrowDown aria-hidden="true"/></button>
  </template>
 </section>
 <MeanMedianExperiment v-if="experiment" :key="selected" :last="last" @move="move" @reset="resetExperiment"/>
 <section class="student-feedback" ref="feedback" :key="selected" tabindex="-1" aria-label="作答与批注">
  <component :is="experiment||teacher?'h2':'h1'">{{active.prompt}}</component>
  <div class="row my-answer">
   <span>{{teacher?'学生作答':'我的作答'}}</span><b>{{active.status==='blank'?'未答':active.raw_value}}</b>
   <span v-if="active.process" class="ink">{{active.process}}</span>
  </div>
  <p class="student-basis">{{active.public_basis}}</p>
  <div v-if="active.advice" class="annotation-line">
   <h3>教师批注</h3><p>{{active.advice}}</p>
  </div>
  <form v-if="canPractice" class="practice" @submit.prevent="tryAnswer">
   <label for="practice-answer">再试一次 <small>不影响作业得分</small></label>
   <div class="row">
    <input id="practice-answer" type="text" inputmode="decimal" v-model="answer" @input="clearResult" placeholder="输入数值" required>
    <button class="solid" :disabled="checking">{{checking?'正在核对…':'核对答案'}}</button>
   </div>
   <Transition name="swap"><p role="status" v-if="result">{{result}}</p></Transition>
  </form>
 </section>
 <aside class="knowledge-card">
  <div v-if="!experiment" class="rate">
   <span>作业总分</span><strong>{{totals.total}} / {{totals.max}} 分</strong>
   <p>未答 {{totals.points-totals.answered}} 项 · 已答得分率 {{percent(totals.rate)}}<template v-if="totals.answered">（{{totals.total}} / {{totals.answeredMax}}）</template></p>
  </div>
  <h2>知识点表现</h2>
  <StatsBars :data="stats" @open="openConcept"/>
  <p class="note">得分率只统计已答部分。</p>
 </aside>
</div>
</template>

<style scoped src="./student.css"></style>
<style scoped>
.report-heading,.version-notice{padding:16px 5vw;border-bottom:1px solid var(--line)}
.report-heading h1{font-size:22px}
.report-heading select{font-size:16px;min-height:44px;max-width:45%;border:1px solid var(--line);border-radius:6px;padding:4px 10px;background:white}
.version-notice{color:var(--blue)}
.overall{flex-wrap:wrap;overflow-wrap:anywhere}
.student-score{white-space:normal}
.choices{grid-template-columns:repeat(auto-fit,minmax(56px,1fr))}
.choices button{min-width:0;justify-content:flex-start;overflow-wrap:anywhere;padding-inline:3px}
.knowledge-card{min-width:0;overflow-wrap:anywhere}
.course,.ink,.student-basis{white-space:pre-wrap;overflow-wrap:anywhere}
.course svg{flex:none}
.learn-text .experiment-title{overflow-wrap:anywhere}
.not-yet h2{font-size:24px;color:var(--ink)}
</style>
