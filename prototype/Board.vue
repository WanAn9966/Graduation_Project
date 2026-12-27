<script setup>
import { computed, ref, nextTick } from 'vue'
import { ArrowUpRight, Info, ChevronRight } from 'lucide-vue-next'
import { summary, percent, concepts, students, points } from './model.js'
import Ring from './Ring.vue'
const props=defineProps({rows:Array})
const kind=defineModel('kind')
defineEmits(['review'])
const list=computed(()=>Object.entries(concepts).map(([k,name])=>({k,name,...summary(props.rows.filter(r=>r.k===k))})))
const segments=computed(()=>[
  {label:'满分',color:'#305FF5',value:props.rows.filter(r=>r.score===r.max).length},
  {label:'已答失分',color:'#FF9A64',value:props.rows.filter(r=>!r.blank&&r.score<r.max).length},
  {label:'未答',color:'#DBE1ED',value:props.rows.filter(r=>r.blank).length}])
const stats=computed(()=>summary(props.rows))
const cols=computed(()=>points.filter(q=>kind.value==='all'||props.rows.find(r=>r.q===q).k===kind.value))
const group=s=>props.rows.filter(r=>r.student===s && cols.value.includes(r.q))
const matrix=ref()
function showConcept(k){
 kind.value=kind.value===k?'all':k
 nextTick(()=>{
   matrix.value.focus({preventScroll:true})
   matrix.value.scrollIntoView({block:'nearest'})
 })
}
const pc=(val,max)=>({width:val/max*100+'%'})
</script>
<template>
<div class="board-grid">
 <section class="panel compare">
  <div class="spread"><h2>知识点对比</h2><div class="inline sub"><i class="spot"></i>已获分<i class="spot orange"></i>已答失分<i class="spot gray"></i>未答</div></div>
  <button v-for="st in list" :key="st.k" class="statline" :aria-pressed="kind===st.k" @click="showConcept(st.k)">
   <span class="spread"><b>{{st.name}}<ChevronRight :size="15"/></b>
    <span><span class="sub">已答得分率 {{st.total}}/{{st.answeredMax}}</span> <strong>{{percent(st.rate)}}</strong></span>
   </span>
   <span class="stack"><i :style="pc(st.total,st.max)"></i><i :style="pc(st.lost,st.max)"></i><i class="striped" :style="pc(st.blankMax,st.max)"></i></span>
   <span class="spread meta"><span>共 {{st.max}} 分　已获 {{st.total}} 分　失分 {{st.lost}} 分　未答 {{st.blankMax}} 分</span><span>已答 {{st.people}}/3 人　{{st.answered}}/{{st.points}} 点</span></span>
  </button>
 </section>
 <section class="panel distribution">
  <div class="spread"><h2>作答分布</h2><span class="sub">按评分点</span></div>
  <div class="progress">
    <Ring :slices="segments" :size="136"><b>12</b><span class="sub">评分点</span></Ring>
    <div class="legend"><div v-for="part in segments" :key="part.label"><i class="spot" :style="{background:part.color}"></i>{{part.label}}<strong>{{part.value}}<small> 项</small></strong></div></div>
  </div>
  <div class="note-row"><Info :size="16"/>作业总分 {{stats.total}}/30，已答得分率 {{percent(stats.rate)}}（{{stats.total}}/{{stats.answeredMax}}）。未答不计入该比例。</div>
 </section>
</div>
<section class="panel matrix" ref="matrix" tabindex="-1" aria-label="学生作答矩阵">
 <div class="spread blockhead">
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
 <div class="matrix-note sub">点击评分格查看原答和判分依据。按知识点筛选后，个人得分只统计该知识点的已答部分。</div>
</section>
</template>
