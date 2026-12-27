<script setup>
import {computed,ref,nextTick,watch} from 'vue'
import { Check, CircleCheck, ListChecks, PencilLine, ArrowRight, ChevronRight, ChevronDown, Workflow } from 'lucide-vue-next'
import {concepts,exercises,label} from './model.js'
const props=defineProps({state:Object,row:Object,pending:Array,normalRows:Array})
const filter=defineModel('filter')
const emit=defineEmits(['choose','edit','accept','bulk','next','first','trace'])
const visible=computed(()=>filter.value==='all'?props.state.rows:props.pending)
function select(key){
 filter.value=key
 if(key==='pending' && props.row.ok && props.pending.length)emit('choose',props.pending[0].id)
}
const evidence=ref(),decision=ref()
function reveal(section){
 section.focus({preventScroll:true})
 section.scrollIntoView({block:'start'})
}
watch(()=>props.row.id,()=>nextTick(()=>{
 if(window.matchMedia('(max-width:740px)').matches)reveal(evidence.value)
}))
const originalText=computed(()=>{
 const r=props.row
 if(r.blank)return '本项未答，作业计 0 分，不进入已答分母。'
 if(r.original===r.max)return '作答与参考值相同，按数值匹配规则得满分。'
 return r.q==='Q1'?'列式与均值公式一致，但 2 + 4 + 9 = 15，15 ÷ 3 的结果是 5。':'原答描述了求和后除以个数的步骤，对应算术平均数。本题要求将数字排序后取中间值。'
})
</script>
<template>
<div class="queue">
 <div class="segmented">
  <button @click="select('pending')" :class="{on:filter==='pending'}" :disabled="!pending.length" :aria-pressed="filter==='pending'">待复核 {{pending.length}}</button>
  <button @click="select('all')" :class="{on:filter==='all'}" :aria-pressed="filter==='all'">全部 {{state.rows.length}}</button>
 </div>
 <div class="queue-list" v-if="visible.length<=3">
  <button v-for="item in visible" :key="item.id" :aria-pressed="row.id===item.id" :class="{on:row.id===item.id}" @click="emit('choose',item.id)">
   {{item.student}}<span>{{label(item.q)}}</span>
  </button>
 </div>
 <div class="select-item" v-else>
  <select aria-label="选择待查看的作答" :value="row.id" @change="emit('choose',$event.target.value)">
   <option v-for="item in visible" :key="item.id" :value="item.id">{{item.student}}　{{label(item.q)}} · {{concepts[item.k]}}　{{item.ok?'已确认':'待复核'}}</option>
  </select>
  <ChevronDown :size="15"/>
 </div>
 <button v-if="normalRows.length" class="link" @click="emit('bulk')"><ListChecks/>批量确认 {{normalRows.length}} 项</button>
 <small v-else>已确认 {{state.rows.length-pending.length}} / {{state.rows.length}} 项</small>
</div>
<div class="spreadsheet review-grid">
 <section class="evidence" ref="evidence" tabindex="-1" aria-label="作答依据" :key="row.id">
   <div class="spread section-head"><h2>学生 {{row.student}}</h2><span class="sub">{{concepts[row.k]}}</span><button class="link jump-result" @click="reveal(decision)">反馈预览<ChevronRight/></button></div>
   <div class="question"><span class="q-number">{{row.q}}</span><h3>{{exercises[row.q]}}</h3></div>
   <div class="answer-pair">
    <div>学生作答<b :class="{bad:!row.blank&&row.original!==row.max}">{{row.blank?'未答':row.value}}</b></div>
    <div>参考答案<b>{{row.standard}}</b></div>
   </div>
   <div class="solution">
    <h4>解题过程</h4>
    <blockquote v-if="row.process">{{row.process}}</blockquote><p v-else>学生未提供过程。</p>
   </div>
   <section class="marking">
    <div class="spread"><h2>初评分</h2><b>{{row.original}} / {{row.max}} 分</b></div>
    <p>{{originalText}}</p>
    <div v-if="row.initialCause" class="annotation-line">
     <b>{{row.q==='Q2'?'模型建议（模拟）':'规则判定'}}</b><span>{{row.initialCause}}</span>
    </div>
    <button class="link" @click="emit('trace')"><Workflow/>查看分析轨迹<ChevronRight/></button>
   </section>
 </section>
 <section class="margin-col decision" ref="decision" tabindex="-1" aria-label="学生反馈预览" :key="'decision'+row.id">
   <div class="spread section-head"><h2>学生反馈预览</h2><small class="flag"><CircleCheck v-if="row.ok" :size="15"/>{{row.ok?'已确认':'待确认'}}</small></div>
   <div class="review-score"><strong>{{row.score}}</strong> / {{row.max}} 分</div>
   <h4>评分依据</h4><p>{{row.publicBasis}}</p>
   <template v-if="!row.blank&&row.score!==row.max"><h4>错因</h4><p>{{row.cause||'无法归因'}}</p></template>
   <h4>学习建议</h4><p>{{row.advice}}</p>
   <div class="decision-foot">
    <small v-if="!state.locked">发布后，学生将看到以上反馈。</small>
    <button class="btn outline wide" v-if="!state.locked" @click="emit('edit')"><PencilLine/>修改结果</button>
    <button class="btn primary wide" v-if="!row.ok" @click="emit('accept')"><Check/>{{pending.length>1?'确认并查看下一项':'确认此项'}}</button>
    <button class="btn primary wide" v-else-if="pending.length" @click="emit('first')">继续复核 <ArrowRight/></button>
    <button class="btn primary wide" v-else @click="emit('next')">{{state.locked?'新建更正稿':state.approved?'发布反馈':'确认整稿'}}<ArrowRight/></button>
   </div>
 </section>
</div>
</template>
