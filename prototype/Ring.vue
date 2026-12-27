<script setup>
import { ref,watch,onMounted,onBeforeUnmount } from 'vue'
import { init,use } from 'echarts/core'
import { PieChart } from 'echarts/charts'
import { SVGRenderer } from 'echarts/renderers'
use([PieChart, SVGRenderer])
const props=defineProps({ slices:Array, size:Number, thin:Boolean })
const el=ref()
let chart
function draw(){
  chart.setOption({animation:false,series:[{
    type:'pie', radius:props.thin?['78%','96%']:['69%','94%'],silent:true,
    label:{show:false},avoidLabelOverlap:false,
    padAngle:props.slices.filter(s=>s.value).length>1?2:0,
    itemStyle:{borderRadius:4},data:props.slices.filter(s=>s.value).map(s=>({value:s.value,itemStyle:{color:s.color}}))
  }]})
}
onMounted(()=>{chart=init(el.value,null,{renderer:'svg'});draw()})
watch(()=>props.slices,draw,{deep:true})
onBeforeUnmount(()=>chart.dispose())
</script>
<template>
<div class="ring" :style="{width:size+'px',height:size+'px'}"><div ref="el" class="ring-chart" aria-hidden="true"></div><div class="ring-caption"><slot/></div></div>
</template>
