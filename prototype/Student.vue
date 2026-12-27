<script setup>
import {ref,computed,nextTick} from 'vue'
import {ChevronDown, Clock} from 'lucide-vue-next'
import {students,summary,concepts,exercises,label} from './model.js'
import StatsBars from './StatsBars.vue'
const props=defineProps({student:String,rows:Array,version:Number})
const result=computed(()=>props.rows?summary(props.rows):null)
const focus=ref(props.rows?.find(r=>r.score!==r.max)?.q??'Q1')
const active=computed(()=>props.rows.find(r=>r.q===focus.value))
const compare=ref(true),answer=ref(''),solved=ref(null)
function choose(q){focus.value=q;compare.value=true;answer.value='';solved.value=null}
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
  <div class="student-hero">
   <div class="title"><h1>描述统计</h1><span class="edition" v-if="rows">第 {{version}} 版</span></div>
   <div class="summary"><span>{{student}} 的学习反馈</span><span v-if="rows">已答 {{result.answered}} / {{result.points}} 项</span></div>
  </div>
  <div class="student-score" v-if="rows"><strong>{{result.total}}</strong> / {{result.max}} 分</div>
 </div>
 <div v-if="!rows" class="empty not-yet"><Clock :size="30"/><h2>反馈尚未发布</h2><p>教师正在复核这次作业，发布后即可查看个人反馈。</p></div>
 <div v-else class="spreadsheet student-grid">
  <section class="study" ref="study" tabindex="-1" aria-label="逐题反馈">
   <div class="choices"><button v-for="r in rows" :key="r.id" :aria-pressed="active.q===r.q" :class="{on:active.q===r.q}" @click="choose(r.q)"><span class="long-label">{{label(r.q)}}</span><span class="short-label">{{r.q.slice(1).replace('a','（1）').replace('b','（2）')}}</span>
     <span class="question-score">{{r.blank?'未答':r.score+' / '+r.max}}</span></button>
   </div>
   <div :key="active.q" class="study-content">
    <div class="question"><h3>{{exercises[active.q]}}</h3></div>
    <div class="my-answer"><span>我的作答</span><b>{{active.blank?'未答':active.value}}</b><span v-if="active.process" class="ink">{{active.process}}</span></div>
    <p class="basis">{{active.publicBasis}}</p>
    <div class="annotation-line">
     <h4>教师批注</h4>
     <b v-if="active.cause">{{active.cause}}</b>
     <p>{{active.advice}}</p>
    </div>
    <template v-if="active.q==='Q2'">
     <button class="text-btn" @click="compare=!compare" :aria-expanded="compare">{{compare?'收起对比':'看两种算法'}} <ChevronDown :size="16" :class="{up:compare}"/></button>
     <div class="math-demo" v-if="compare">
      <div><b>算术平均数</b><span>( 2 + 4 + 9 ) ÷ 3 = <strong>5</strong></span></div>
      <div><b>中位数</b><span class="number-line"><i>2</i><strong>4</strong><i>9</i></span></div>
     </div>
    </template>
    <form v-if="active.blank||active.score<active.max" class="practice" @submit.prevent="tryAnswer">
     <label>再试一次 <small>不影响作业得分</small><input type="number" step="any" v-model="answer" @input="solved=null" placeholder="输入数值" required></label>
     <button class="btn primary">核对答案</button>
     <p role="status" v-if="solved!==null">{{solved?'回答正确。':'再想想，参考答案是 '+active.standard+'。'}}</p>
    </form>
   </div>
  </section>
  <aside class="margin-col knowledge-card"><div class="section-head"><h2>知识点表现</h2></div><StatsBars :rows="rows" @open="showQuestion"/><p class="note">得分率只统计已答部分，未答题可逐题补练。</p></aside>
 </div>
</div>
</template>
