<script setup>
import {ref,computed,nextTick} from 'vue'
import {ChevronRight, BookOpen, Lightbulb, Clock, ListChecks} from 'lucide-vue-next'
import {students,summary,concepts,exercises,label} from './model.js'
import StatsBars from './StatsBars.vue'
const props=defineProps({student:String,rows:Array,version:Number})
defineEmits(['pick'])
const result=computed(()=>props.rows?summary(props.rows):null)
const focus=ref(props.rows?.find(r=>r.score!==r.max)?.q??'Q1')
const active=computed(()=>props.rows.find(r=>r.q===focus.value))
const compare=ref(false),answer=ref(''),solved=ref(null)
function choose(q){focus.value=q;compare.value=false;answer.value='';solved.value=null}
const study=ref()
function showQuestion(k){
 const options=props.rows.filter(r=>r.k===k)
 choose((options.find(r=>r.score!==r.max)??options[0]).q)
 nextTick(()=>{
    study.value.focus({preventScroll:true})
    study.value.scrollIntoView({block:'nearest'})
 })
}
function tryAnswer(){solved.value=Number(answer.value)===Number(active.value.standard)}
</script>
<template>
<div class="student-view">
 <div class="pagehead">
  <div class="inline title"><h1>我的学习反馈</h1><span class="demo"><i></i>模拟数据</span></div>
  <div class="inline identities"><span class="sub">演示身份</span><div class="segmented"><button v-for="s in students" :key="s" :aria-pressed="student===s" :class="{on:student===s}" @click="$emit('pick',s)">{{s}}</button></div></div>
 </div>
 <div v-if="!rows" class="panel empty not-yet"><Clock :size="38"/><h2>反馈尚未发布</h2><p>教师正在复核这次作业，发布后即可查看个人反馈。</p></div>
 <div v-else class="student-grid">
  <div class="student-side">
   <section class="panel student-hero">
     <div class="inline"><BookOpen :size="18"/>描述统计 <span>第 {{version}} 版</span></div>
     <div class="student-score"><strong>{{result.total}}</strong> / {{result.max}} 分</div>
     <div class="inline"><ListChecks :size="17"/>已答 {{result.answered}} / 4 个评分点</div>
   </section>
   <section class="panel knowledge-card">
     <h2>知识点表现</h2>
     <StatsBars :rows="rows" @open="showQuestion"/>
     <p class="sub">得分率仅按已答部分计算。未答的内容可在逐题反馈中补练。</p>
   </section>
  </div>
  <section class="panel study" ref="study" tabindex="-1" aria-label="逐题反馈">
   <div class="spread"><h2>逐题反馈</h2><span class="sub">学生 {{student}}　C01 班</span></div>
   <div class="choices"><button v-for="r in rows" :key="r.id" :aria-pressed="active.q===r.q" :class="{on:active.q===r.q}" @click="choose(r.q)">{{r.q}}
     <span>{{r.blank?'未答':r.score+' / '+r.max}}</span></button>
   </div>
   <div :key="active.q" class="study-content">
    <div class="spread"><b>{{label(active.q)}}　{{concepts[active.k]}}</b><span class="chip" :class="active.blank?'neutral':active.score<active.max?'warm':'green'">{{active.blank?'未答':active.score<active.max?'建议复习':'回答正确'}}</span></div>
    <h3 class="problem">{{exercises[active.q]}}</h3>
    <p>我的作答　<strong>{{active.blank?'未答':active.value}}</strong><span v-if="active.process" class="ink">{{active.process}}</span></p>
    <p class="sub basis">{{active.publicBasis}}</p>
    <div class="candidate">
     <div class="inline"><Lightbulb :size="18"/><b>老师的建议</b></div>
     <h3 v-if="active.cause">{{active.cause}}</h3>
     <p>{{active.advice}}</p>
    </div>
    <template v-if="active.q==='Q2'">
     <button class="text-btn" @click="compare=!compare" :aria-expanded="compare">{{compare?'收起对比':'看两种算法'}} <ChevronRight :size="16"/></button>
     <div class="math-demo" v-if="compare">
      <div><b>算术平均数</b><span>( 2 + 4 + 9 ) ÷ 3 = <strong>5</strong></span></div>
      <div><b>中位数</b><span class="number-line"><i>2</i><strong>4</strong><i>9</i></span></div>
     </div>
    </template>
    <form v-else-if="active.blank||active.score<active.max" class="practice" @submit.prevent="tryAnswer">
     <label>再试一次 <small>不影响作业得分</small><input type="number" step="any" v-model="answer" @input="solved=null" placeholder="输入数值" required></label>
     <button class="btn primary">核对答案</button>
     <p role="status" v-if="solved!==null">{{solved?'回答正确！':'再想想，参考答案是 '+active.standard+'。'}}</p>
    </form>
   </div>
  </section>
 </div>
</div>
</template>
