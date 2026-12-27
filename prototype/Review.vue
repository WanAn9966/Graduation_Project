<script setup>
import {computed} from 'vue'
import {CircleCheck,PenLine,CornerDownLeft,ArrowRight,ListChecks,Undo2} from 'lucide-vue-next'
const props=defineProps({state:Object,row:Object,pending:Array,normalCount:Number,draft:Object,edition:String,stepLabel:String})
const emit=defineEmits(['edit','accept','next','bulk','buffer','discard'])
const score=computed(()=>props.draft?props.draft.score:props.row.score)
const note=computed(()=>props.draft?props.draft.advice:props.row.advice)
const marks=computed(()=>{
 const list=Array.from({length:props.row.max+1},(_,i)=>i)
 if(!Number.isInteger(props.row.score))list.splice(Math.ceil(props.row.score),0,props.row.score)
 return list
})
function stage(values){
 const next={score:score.value,advice:note.value,...values}
 if(next.score===props.row.score&&next.advice===props.row.advice)emit('discard')
 else emit('buffer',next)
}
const finding=computed(()=>{
 const r=props.row
 if(r.blank)return '本项未答，作业计 0 分，不进入已答分母。'
 if(r.original===r.max)return '作答与参考值相同，按数值匹配规则得满分。'
 if(r.id==='S01-Q2')return '“相加再除以 3”是求平均数的步骤。这道题问的是排在中间的数。'
 if(r.id==='S02-Q1')return '列式符合平均数公式，但 2 + 4 + 9 = 15，15 ÷ 3 的结果是 5。'
 if(!r.process)return '只有数值，没有解题过程，不能据此推断错因。'
 return '作答为 '+r.value+'，参考值为 '+r.standard+'。请结合原答判断是否给步骤分。'
})
</script>
<template>
 <div class="between"><h2>评分与反馈</h2><small>{{edition}}</small></div>
 <div class="field">
  <div class="between"><b>本题得分</b><small>{{row.ok?'已确认':'待确认'}}　初评 {{row.original}} / {{row.max}}</small></div>
  <div class="scores">
   <button v-for="n in marks" :key="n" :disabled="state.locked||row.blank&&n!==0"
    :class="{selected:score===n}" :aria-pressed="score===n" @click="stage({score:n})">{{n}} 分</button>
  </div>
 </div>
 <div class="reason">
  <div class="row"><CircleCheck/>原答核对<span v-if="row.initialCause">{{row.q==='Q2'?'模型建议 · 模拟':'规则判定'}}　{{row.initialCause}}</span></div>
  <p>{{finding}}</p>
 </div>
 <div class="between"><b>公开评分依据</b>
  <button class="link edit-result outline" v-if="!state.locked" @click="emit('edit')"><PenLine/>修改结果</button>
 </div>
 <p class="basis">{{row.publicBasis}}</p>
 <p v-if="!row.blank&&row.score<row.max" class="public-cause">错因　{{row.cause||'无法归因'}}</p>
 <label class="feedback">
  <b>给学生的评语</b>
  <textarea :value="note" @input="stage({advice:$event.target.value})" :readonly="state.locked" rows="3" aria-label="给学生的评语"></textarea>
 </label>
 <div class="action">
  <button v-if="normalCount" class="plain bulk-mobile" @click="emit('bulk')"><ListChecks/>批量确认 {{normalCount}} 项</button>
  <template v-if="draft">
   <div class="between draft-tip"><small>尚未保存，请核对依据</small><button class="link" @click="emit('discard')"><Undo2/>撤销</button></div>
   <button class="solid primary" @click="emit('edit')">核对并保存修订<ArrowRight/></button>
  </template>
  <template v-else>
   <small>{{state.locked?'已发布版本只读':'发布后学生可见评分依据和评语'}}</small>
   <button class="solid primary" v-if="!row.ok" @click="emit('accept')">{{pending.length>1?'确认并查看下一项':'确认此项'}}<CornerDownLeft/></button>
   <button class="solid primary" v-else @click="emit('next')">{{stepLabel}}<ArrowRight/></button>
  </template>
 </div>
</template>
