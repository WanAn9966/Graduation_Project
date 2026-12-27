<script setup>
import { computed, ref, nextTick } from 'vue'
import { ArrowUpRight, ChevronRight } from 'lucide-vue-next'
import { summary, percent, concepts, students, points } from './model.js'
import PointBar from './PointBar.vue'
const props=defineProps({rows:Array})
const kind=defineModel('kind')
defineEmits(['review'])
const list=computed(()=>Object.entries(concepts).map(([k,name])=>({k,name,...summary(props.rows.filter(r=>r.k===k))})))
const visibleRows=computed(()=>props.rows.filter(r=>kind.value==='all'||r.k===kind.value))
const segments=computed(()=>[
  {label:'满分',value:visibleRows.value.filter(r=>r.score===r.max).length},
  {label:'已答失分',value:visibleRows.value.filter(r=>!r.blank&&r.score<r.max).length},
  {label:'未答',value:visibleRows.value.filter(r=>r.blank).length}])
const cols=computed(()=>points.filter(q=>kind.value==='all'||props.rows.find(r=>r.q===q).k===kind.value))
const group=s=>visibleRows.value.filter(r=>r.student===s)
const matrix=ref()
function showConcept(k){
 kind.value=kind.value===k?'all':k
 nextTick(()=>{
   matrix.value.focus({preventScroll:true})
   matrix.value.scrollIntoView({block:'nearest'})
 })
}
</script>
<template>
<section class="matrix" ref="matrix" tabindex="-1" aria-label="学生作答矩阵">
 <div class="spread section-head">
  <h2>学生作答矩阵</h2>
  <div class="segmented">
   <button v-for="(name,key) in {all:'全部',...concepts}" :key="key" @click="kind=key" :class="{on:kind===key}" :aria-pressed="kind===key">{{name}}</button>
  </div>
 </div>
 <div class="matrix-table" :key="kind" :style="{'--cols':cols.length}">
  <div class="matrix-line labels"><span>学生</span><b v-for="q in cols" :key="q">{{q}} <small>{{concepts[rows.find(r=>r.q===q).k]}}</small></b><span>{{kind==='all'?'作业总分':'已答得分'}}</span></div>
  <div v-for="s in students" :key="s" class="matrix-line">
   <b>{{s}}</b>
   <button v-for="r in group(s)" :key="r.id" @click="$emit('review',r.id,'all')" :class="['cell',r.blank?'striped':r.score===r.max?'full':'loss']" :aria-label="s+' '+r.q+(r.blank?'未答':r.score+' / '+r.max+' 分')+' 查看作答'">
     <small>{{r.q}}</small><span>{{r.blank?'未答':r.score+' / '+r.max}}</span><ArrowUpRight :size="14"/>
   </button>
   <strong v-if="kind==='all'">{{summary(group(s)).total}}<small> / 10</small></strong>
   <strong v-else>{{summary(group(s)).answeredMax?summary(group(s)).total+' / '+summary(group(s)).answeredMax:'证据不足'}}</strong>
  </div>
 </div>
 <div class="matrix-note">
   <div class="legend" aria-live="polite"><span v-for="part in segments" :key="part.label"><i></i>{{part.label}} {{part.value}} 项</span></div>
   <small>{{kind==='all'?'选中分数可查看原答':'个人得分仅统计该知识点已答部分'}}</small>
 </div>
</section>
<section class="compare">
 <div class="spread section-head"><h2>知识点对比</h2><small>分值分布包含未答部分</small></div>
 <div class="comparison compare-head"><span>知识点</span><span>分值分布</span><span>作答情况</span><span>已答得分率</span></div>
 <button v-for="st in list" :key="st.k" class="comparison statline" :aria-pressed="kind===st.k" @click="showConcept(st.k)">
   <b>{{st.name}}<ChevronRight :size="15"/></b>
   <span class="scale"><PointBar :stat="st"/><span class="sub">已获 {{st.total}}/{{st.max}} 分　失分 {{st.lost}} 分　未答 {{st.blankMax}} 分</span></span>
   <span class="col-end">{{st.people}} / {{students.length}} 人<small>已答 {{st.answered}} / {{st.points}} 项</small></span>
   <span class="col-end"><strong>{{percent(st.rate)}}</strong><small>得分 {{st.total}}/{{st.answeredMax}}</small></span>
 </button>
 <p class="note">未答项在作业中计 0 分，计算已答得分率时不计入分母。</p>
</section>
</template>
