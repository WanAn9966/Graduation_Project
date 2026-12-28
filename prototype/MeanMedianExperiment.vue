<script setup>
import {computed,ref} from 'vue'
import {ChevronDown,ChevronLeft,ChevronRight,GripVertical,RotateCcw} from 'lucide-vue-next'

const props=defineProps({last:{type:Number,required:true}})
const emit=defineEmits(['move','reset'])
const compare=ref(true)
const average=computed(()=>+((6+props.last)/3).toFixed(2))
const position=n=>'translateX('+n/14*100+'%)'
function reset(){
  compare.value=true
  emit('reset')
}
</script>

<template>
<section class="experiment" aria-label="平均数和中位数实验">
 <div class="between">
  <h2>移动最后一个数</h2>
  <div class="row">
   <button @click="compare=!compare" :aria-expanded="compare">{{compare?'收起对比':'看两种算法'}}<ChevronDown :class="{up:compare}"/></button>
   <button @click="reset"><RotateCcw/>还原</button>
  </div>
 </div>
 <div class="numberfield">
  <div class="track">
   <div class="marker" :style="{transform:position(average)}"><div class="pointer mean">平均数 <b>{{average}}</b></div></div>
   <div class="pointer median">中位数 <b>4</b></div>
   <div class="ticks" aria-hidden="true"><span v-for="n in 15" :key="n"><small>{{n-1}}</small></span></div>
   <span class="ball first">2</span>
   <span class="ball middle">4</span>
   <div class="marker" :style="{transform:position(last)}"><span class="ball last">{{last}}<GripVertical/></span></div>
   <input aria-label="第三个数" type="range" min="6" max="12" step="1" :value="last" @input="emit('move',$event.target.valueAsNumber)"
    :aria-valuetext="last+'，平均数 '+average+'，中位数 4'">
  </div>
 </div>
 <div class="row numberbuttons">
  <span>第三个数</span>
  <button aria-label="减一" :disabled="last===6" @click="emit('move',last-1)"><ChevronLeft/></button>
  <b>{{last}}</b>
  <button aria-label="加一" :disabled="last===12" @click="emit('move',last+1)"><ChevronRight/></button>
 </div>
 <Transition name="swap">
  <div class="equations" v-if="compare">
   <div><span>算术平均数</span><strong>(2 + 4 + {{last}}) ÷ 3 {{(6+last)%3?'≈':'='}} {{average}}</strong></div>
   <div><span>中位数</span><strong>2　<u>4</u>　{{last}}</strong></div>
  </div>
 </Transition>
</section>
</template>

<style scoped src="./student.css"></style>
