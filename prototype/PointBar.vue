<script setup>
import { ref, watch, onMounted, onBeforeUnmount } from 'vue'
import { init, use } from 'echarts/core'
import { BarChart } from 'echarts/charts'
import { GridComponent } from 'echarts/components'
import { SVGRenderer } from 'echarts/renderers'
import { scoreShare } from './board-model.js'
use([BarChart, GridComponent, SVGRenderer])
const props=defineProps({stat:Object})
const el=ref()
let chart, observer
function draw(){
 const s=props.stat
 const parts=[[s.total,'#2852d4'],[s.lost,'#c8794a'],[s.blankMax,'#dfe3e9']]
 chart.setOption({
   animation:false,
   grid:{left:0,right:0,top:0,bottom:0},
   xAxis:{type:'value',show:false,max:1},
   yAxis:{type:'category',show:false,data:[s.name]},
   series:parts.map(([n,color])=>({
     type:'bar',barWidth:'100%',stack:'points',silent:true,
     data:[scoreShare(n,s.max)],itemStyle:{color}
   }))
 })
}
onMounted(()=>{
 chart=init(el.value,null,{renderer:'svg'})
 draw()
 observer=new ResizeObserver(()=>chart.resize())
 observer.observe(el.value)
})
watch(()=>props.stat,draw)
onBeforeUnmount(()=>{observer.disconnect();chart.dispose()})
</script>
<template>
 <span class="point-bar" ref="el" aria-hidden="true"></span>
</template>
