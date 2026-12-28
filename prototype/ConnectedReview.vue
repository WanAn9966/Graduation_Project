<script setup>
import {ArrowRight,CircleCheck,CornerDownLeft,PenLine,Workflow} from 'lucide-vue-next'

defineProps({
 row:{type:Object,required:true},edition:{type:String,required:true},writable:Boolean,
 busy:Boolean,hasNext:Boolean,stepLabel:String,draft:Object
})
const emit=defineEmits(['accept','next','trace','manage','edit'])
</script>

<template>
 <div class="between"><h2>评分与反馈</h2><small>{{edition}}</small></div>
 <div class="field review-score">
  <div class="between"><b>本题得分</b><small>{{draft?(row.ok?'已确认':'待确认'):'初判结果'}}</small></div>
  <div class="between"><strong>{{row.score}} / {{row.max}} 分</strong><small v-if="draft">初判 {{row.original}} / {{row.max}}</small></div>
 </div>
 <div class="reason">
  <div class="between">
   <div class="row"><CircleCheck/>原答核对</div>
   <button class="link" type="button" @click="emit('trace')"><Workflow/>分析轨迹</button>
  </div>
  <p>{{row.blank?'本项未答，计 0 分。':row.score===row.max?'本项已得满分。':'错因　'+(row.cause||'无法归因')}}</p>
  <p v-if="row.evidence">原文「{{row.evidence.quote}}」</p>
 </div>
 <div class="between"><b>公开评分依据</b>
  <button v-if="writable" class="link edit-result outline" type="button" aria-haspopup="dialog" :disabled="busy" @click="emit('edit',$event)"><PenLine/>修改结果</button>
 </div>
 <p class="basis">{{row.publicBasis}}</p>
 <div class="feedback">
  <b>{{draft?'给学生的评语':'建议草案'}}</b>
  <p class="basis">{{row.advice??'尚无评语'}}</p>
 </div>
 <div class="action">
  <small>{{writable?'发布后学生可见评分依据和评语':draft?.state==='published'?'已发布版本只读':draft?'当前复核稿只读':'初判结果只读'}}</small>
  <button v-if="writable&&!row.ok" class="solid primary" type="button" :disabled="busy" @click="emit('accept')">{{hasNext?'确认并查看下一项':'确认此项'}}<CornerDownLeft/></button>
  <button v-else-if="writable&&stepLabel" class="solid primary" type="button" :disabled="busy" @click="emit('next')">{{stepLabel}}<ArrowRight/></button>
  <button class="plain" type="button" :disabled="busy" @click="emit('manage',$event)">管理复核稿</button>
 </div>
</template>

<style scoped>
.review-score strong{font-size:20px}
.review-score,.basis,.reason p{white-space:pre-wrap;overflow-wrap:anywhere}
.reason .between{flex-wrap:wrap}
@media(max-width:900px),(pointer:coarse){
 .edit-result,.reason .link{min-height:44px}
}
</style>
