<script setup>
import {computed} from 'vue'
import {concepts,summary,percent} from './model.js'
import {ChevronRight} from 'lucide-vue-next'
const props=defineProps({rows:Array,readonly:Boolean})
defineEmits(['open'])
const data=computed(()=>Object.entries(concepts).map(([k,name])=>({k,name,...summary(props.rows.filter(r=>r.k===k))})))
</script>
<template>
<div class="bars">
 <component :is="readonly?'div':'button'" v-for="stat in data" :key="stat.k" class="knowledge" @click="!readonly && $emit('open',stat.k)">
  <span class="spread"><b>{{stat.name}}</b><strong :class="{sub:stat.rate===null}">{{ percent(stat.rate) }}</strong></span>
  <span class="bar" :class="{striped:stat.rate===null}"><i v-if="stat.rate!==null" :style="{transform:'scaleX('+stat.rate/100+')'}"></i></span>
  <span class="spread sub"><span>{{stat.answeredMax?('得分 '+stat.total+' / '+stat.answeredMax):'暂无得分依据'}}</span><span>已答 {{stat.answered}} / {{stat.points}} 点 <ChevronRight v-if="!readonly" :size="13"/></span></span>
 </component>
</div>
</template>
