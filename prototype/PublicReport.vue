<script setup>
import {ref,watch,onBeforeUnmount} from 'vue'
import {createSelection} from './runtime/workspace.js'
import {requireData} from './runtime/shapes.js'

const props=defineProps({api:Object,workId:String,teacher:Boolean,person:Object,people:Array,visible:Boolean,releaseNo:Number})
const emit=defineEmits(['choose','expired'])
const selection=createSelection()
const data=ref(null),error=ref(''),pending=ref(false)
async function load(){
  selection.cancel()
  data.value=null
  error.value=''
  pending.value=false
  if(props.teacher&&(!props.visible||!props.person))return
  const work=encodeURIComponent(props.workId)
  const path=props.teacher?'/works/'+work+'/published/submissions?sub_id='+encodeURIComponent(props.person.subId)
    :'/me/reports/'+work
  pending.value=true
  try{
    await selection.run(signal=>props.api.get(path,signal),report=>{
      requireData(report && report.work_id===props.workId && Number.isSafeInteger(report.release_no) &&
        report.release_no>0,'反馈内容与作业不符')
      const totals=report.report
      const coverage=totals?.point_coverage
      requireData(Array.isArray(coverage) && coverage.length===2 && coverage.every(Number.isSafeInteger) &&
        coverage[0]>=0 && coverage[0]<=coverage[1] && typeof totals.earned==='string' &&
        typeof totals.max_score==='string','反馈统计无效')
      requireData(Array.isArray(report.items) && report.items.every(item=>item &&
        typeof item.point_id==='string' && item.point_id && typeof item.prompt==='string' &&
        typeof item.score==='string' && typeof item.max_score==='string' && typeof item.public_basis==='string' &&
        (item.status==='blank'?item.raw_value===null:item.status==='answered' && typeof item.raw_value==='string')),
        '反馈明细无效')
      data.value=report
      pending.value=false
    })
  }catch(e){
    pending.value=false
    if(e.status===401)emit('expired',e)
    else if(e.status!==404)error.value=e.message
  }
}
watch(()=>[props.workId,props.person?.subId,props.visible,props.releaseNo],load,{immediate:true})
onBeforeUnmount(selection.cancel)
</script>
<template>
<section class="published">
 <div class="between">
  <h1>{{teacher?'已发布反馈':'我的反馈'}}</h1>
  <select v-if="teacher&&people&&visible" aria-label="选择学生" :value="person?.student" @change="emit('choose',$event.target.value)">
   <option v-for="p in people" :key="p.student" :value="p.student">{{p.name}}</option>
  </select>
 </div>
 <p v-if="pending" role="status">正在读取反馈…</p>
 <p v-else-if="error" role="alert">{{error}} <button class="plain" @click="load">重试</button></p>
 <p v-else-if="!data">当前作业还没有可查看的已发布反馈。</p>
 <template v-else>
  <div class="between totals">
   <span>第 {{data.release_no}} 版 · 已答 {{data.report.point_coverage.join(' / ')}} 项</span>
   <strong>{{data.report.earned}} / {{data.report.max_score}} 分</strong>
  </div>
  <article v-for="item of data.items" :key="item.point_id">
   <div class="between"><h2>{{item.point_id}}　{{item.prompt}}</h2><b>{{item.score}} / {{item.max_score}}</b></div>
   <p>作答　{{item.status==='blank'?'未作答':item.raw_value}}</p>
   <p v-if="item.process">{{item.process}}</p>
   <p>{{item.public_basis}}</p>
   <p v-if="item.advice" class="advice">{{item.advice}}</p>
  </article>
 </template>
</section>
</template>
<style scoped>
.published{max-width:800px;margin:0 auto;padding:32px 5vw;overflow-wrap:anywhere}
h1{font-size:24px}
select{font-size:16px;min-height:44px;max-width:45%;border:1px solid #c6cdd8;border-radius:6px;padding:4px 10px;background:white}
article,.totals{padding:22px 0;border-bottom:1px solid var(--line)}
p{margin-top:12px;white-space:pre-wrap;line-height:1.75}
.totals{color:var(--muted);flex-wrap:wrap}
strong{color:var(--blue);font-size:22px}
b{flex:none}
.advice{border-left:3px solid var(--blue);padding-left:14px}
</style>
