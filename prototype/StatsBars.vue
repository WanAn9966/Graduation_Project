<script setup>
import {percent} from './runtime/shapes.js'
import {ChevronRight} from 'lucide-vue-next'
defineProps({data:{type:Array,required:true},readonly:Boolean})
defineEmits(['open'])
</script>
<template>
<div class="bars">
 <component :is="readonly?'div':'button'" v-for="stat in data" :key="stat.k" class="knowledge" @click="!readonly && $emit('open',stat.k)">
  <span class="spread"><b>{{stat.name}}</b><strong :class="{sub:stat.rate===null}">{{ percent(stat.rate) }}</strong></span>
  <span class="bar" :class="{striped:stat.rate===null}"><i v-if="stat.rate!==null" :style="{transform:'scaleX('+stat.rate/100+')'}"></i></span>
  <span class="spread sub"><span>{{stat.rate!==null?('得分 '+stat.total+' / '+stat.answeredMax):'暂无得分依据'}}</span><span>已答 {{stat.answered}} / {{stat.points}} 点 <ChevronRight v-if="!readonly" :size="13"/></span></span>
 </component>
</div>
</template>
<style scoped>
.knowledge{min-width:0;overflow-wrap:anywhere}
.knowledge strong{flex:none}
</style>
