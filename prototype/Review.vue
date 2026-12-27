<script setup>
import {computed,ref,nextTick,watch,onMounted} from 'vue'
import { Check, CircleCheck, ListChecks, PencilLine, Quote, ArrowRight, Sparkles, ScanLine, ChevronRight, Info } from 'lucide-vue-next'
import {concepts,exercises,label} from './model.js'
const props=defineProps({state:Object,row:Object,pending:Array,normalRows:Array})
const filter=defineModel('filter')
const emit=defineEmits(['choose','edit','accept','bulk','next','first','trace'])
const visible=computed(()=>filter.value==='all'?props.state.rows:props.pending)
function select(key){
 filter.value=key
 if(key==='pending' && props.row.ok && props.pending.length)emit('choose',props.pending[0].id)
}
const evidence=ref(),decision=ref(),queue=ref()
function reveal(section){
 section.focus({preventScroll:true})
 section.scrollIntoView({block:'start'})
}
function alignSelection(){
 const current=queue.value.querySelector('.on')
 if(current)queue.value.scrollTop=Math.max(0,current.offsetTop-queue.value.clientHeight/2+current.offsetHeight/2)
}
onMounted(alignSelection)
watch(()=>[props.row.id,filter.value],([id],[prev])=>nextTick(()=>{
 alignSelection()
 if(id!==prev&&window.matchMedia('(max-width:740px)').matches)reveal(evidence.value)
}))
const originalText=computed(()=>{
 const r=props.row
 if(r.blank)return '本项未答，作业计 0 分，不进入已答分母。'
 if(r.original===r.max)return '作答与参考值相同，按数值匹配规则得满分。'
 return r.q==='Q1'?'列式与均值公式一致，但 2 + 4 + 9 = 15，15 ÷ 3 的结果是 5。':'原答描述了求和后除以个数的步骤，对应算术平均数。本题要求将数字排序后取中间值。'
})
</script>
<template>
<div class="review-grid">
 <aside class="panel queue">
   <div class="spread"><h2>复核队列</h2><span class="sub">{{12-pending.length}} / 12 已确认</span></div>
   <div class="bar"><i :style="{transform:'scaleX('+(12-pending.length)/12+')'}"></i></div>
   <div class="segmented"><button @click="select('pending')" :class="{on:filter==='pending'}">待复核 {{pending.length}}</button><button @click="select('all')" :class="{on:filter==='all'}">全部 12</button></div>
   <div class="queue-list" ref="queue">
    <button v-for="item in visible" :key="item.id" :aria-pressed="row.id===item.id" :class="{on:row.id===item.id}" @click="emit('choose',item.id)">
      <span><b>{{item.student}}　{{item.q}}</b><small>{{concepts[item.k]}}</small></span>
      <span>{{item.blank?'未答':item.score+' / '+item.max}}<CircleCheck v-if="item.ok" :size="15"/><i v-else class="spot"/></span>
    </button>
    <div class="sub" v-if="!visible.length">暂无待复核项</div>
   </div>
   <button v-if="normalRows.length" class="text-btn" @click="emit('bulk')"><ListChecks :size="16"/>批量确认 {{normalRows.length}} 项</button>
 </aside>
 <section class="panel evidence" ref="evidence" tabindex="-1" aria-label="作答依据" :key="row.id">
   <div class="spread"><div class="inline"><h2>学生 {{row.student}}</h2><span class="chip soft">{{label(row.q)}}</span></div><span class="sub topic">{{concepts[row.k]}}</span><button class="link jump-result" @click="reveal(decision)">复核结果 ↓</button></div>
   <h3 class="problem">{{exercises[row.q]}}</h3>
   <div class="answer-pair">
    <div><span>学生作答</span><b :class="{bad:!row.blank&&row.original!==row.max}">{{row.blank?'未答':row.value}}</b></div>
    <div><span>参考答案</span><b>{{row.standard}}</b></div>
   </div>
   <h4>原始解题过程</h4>
   <blockquote><Quote :size="18"/><span v-if="row.process" class="ink">{{row.process}}</span><span v-else class="sub">未提供解题过程</span></blockquote>
   <div class="spread"><h4>程序初判</h4><b>{{row.original}} / {{row.max}} 分</b></div>
   <p>{{originalText}}</p>
   <div class="candidate" v-if="row.initialCause">
    <div class="inline"><component :is="row.q==='Q2'?Sparkles:ScanLine" :size="18"/><b>{{row.q==='Q2'?'模型建议 · 模拟回放':'规则命中'}}</b></div>
    <h3>{{row.initialCause}}</h3>
    <p>{{row.q==='Q2'?'方法比对 1 次，已核查原句与作答归属。':'已核对列式和计算结果，未调用模型。'}}</p>
    <button class="link" @click="emit('trace')">查看分析轨迹 <ChevronRight/></button>
   </div>
 </section>
 <section class="panel decision" ref="decision" tabindex="-1" aria-label="复核结果" :key="'decision'+row.id">
   <div class="spread"><h2>复核结果</h2><span class="chip" :class="row.ok?'green':'warm'"><i></i>{{row.ok?'已确认':'待确认'}}</span></div>
   <div class="review-score"><strong>{{row.score}}</strong><span> / {{row.max}} 分</span></div>
   <h4>评分依据</h4><p>{{row.publicBasis}}</p>
   <template v-if="!row.blank&&row.score!==row.max"><h4>错因</h4><p>{{row.cause||'无法归因'}}</p></template>
   <h4>学习建议</h4><p>{{row.advice}}</p>
   <div class="decision-foot">
    <small v-if="!state.locked"><Info :size="14"/>发布后，学生将看到以上内容。</small>
    <button class="btn outline wide" v-if="!state.locked" @click="emit('edit')"><PencilLine/>修改结果</button>
    <button class="btn primary wide" v-if="!row.ok" @click="emit('accept')"><Check/>{{pending.length>1?'确认并查看下一项':'确认此项'}}</button>
    <button class="btn primary wide" v-else-if="pending.length" @click="emit('first')">继续复核 <ArrowRight/></button>
    <button class="btn primary wide" v-else @click="emit('next')">{{state.locked?'新建更正稿':state.approved?'发布反馈':'确认整稿'}}<ArrowRight/></button>
   </div>
 </section>
</div>
</template>
