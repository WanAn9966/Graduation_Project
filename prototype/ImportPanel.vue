<script setup>
import {computed,onBeforeUnmount,onMounted,ref,watch} from 'vue'
import {X} from 'lucide-vue-next'
import {inProgress} from './runtime/workspace.js'

const props=defineProps({
 works:Array,workId:String,space:Object,busy:Boolean,error:String,trial:Object,message:String,canRetry:Boolean
})
const emit=defineEmits(['close','select','upload','preview','start','draft','refresh','retry','snapshot','correct','show'])
const panel=ref(),file=ref(),sub=ref(),point=ref(),mode=ref('off')
const snap=computed(()=>props.space?.snapshot)
const run=computed(()=>props.space?.run)
const locked=computed(()=>props.busy||inProgress(run.value))
const replacing=computed(()=>props.space.activeDraftId||props.space.otherDraft)
const steps={load:'读取快照',score:'判分',verify:'核对分数',diagnose:'分析错因',persist:'保存初判'}
const states={queued:'排队中',running:'分析中',succeeded:'分析完成',failed:'分析失败'}

watch(()=>snap.value?.snap_id,()=>{
 mode.value='off'
 if(snap.value){
  sub.value=props.space.inputs.submissions[0].sub_id
  point.value=props.space.points[0].point_id
 }
},{immediate:true})
function upload(event){
 const input=event.target
 const selected=input.files[0]
 input.value=''
 if(selected&&!locked.value)emit('upload',selected)
}
onMounted(()=>panel.value.showModal())
onBeforeUnmount(()=>panel.value.close())
</script>

<template>
<dialog class="dialog import-panel" ref="panel" aria-labelledby="manage-title" @cancel.prevent="emit('close')">
 <header class="between">
  <h2 id="manage-title">作业管理</h2>
  <div class="row">
   <button class="link" :disabled="busy" @click="emit('refresh')">刷新工作区</button>
   <button class="ic" aria-label="关闭作业管理" @click="emit('close')"><X/></button>
  </div>
 </header>
 <div v-if="error" class="notice" role="alert">
  <p>{{error}}</p>
  <button v-if="canRetry" class="link" :disabled="locked" @click="emit('retry')">重试上次操作</button>
 </div>
 <p v-else-if="message||busy" role="status" class="notice">{{message||'正在处理…'}}</p>
 <div class="contents">
  <section v-if="works.length">
   <label>选择作业
    <select :value="workId" :disabled="busy" @change="emit('select',$event.target.value)">
     <option v-for="w of works" :key="w.work_id" :value="w.work_id">{{w.title}} · {{w.work_id}}</option>
    </select>
   </label>
   <div v-if="space" class="between">
    <small>{{space.work.course_code}} · {{space.work.class_id}} 班</small>
    <button v-if="space.historical" class="link" :disabled="busy" @click="emit('snapshot',undefined)">返回最新快照</button>
   </div>
  </section>
  <section v-else-if="!busy&&!error">当前账号没有可管理的作业。</section>
  <template v-if="space">
   <section>
    <div class="between">
     <h3>{{snap?'快照 '+snap.snap_id:'尚未导入作答'}}</h3>
     <template v-if="space.capabilities.can_import">
      <input ref="file" type="file" accept=".json,application/json" hidden :disabled="locked" @change="upload">
      <button :class="snap?'plain':'solid'" :disabled="locked" @click="file.click()">导入作答包</button>
     </template>
    </div>
    <small v-if="inProgress(run)">请等待全班分析完成后再导入、试批或建稿。</small>
    <small v-else-if="!space.capabilities.can_import">此作业未开放导入，请联系管理员核对配置。</small>
    <small v-else>{{snap?'导入 JSON 将生成新快照，已有稿件和发布结果保留。':'选择 JSON 文件后立即导入，核对通过后可试批。'}}</small>
    <template v-if="snap">
     <div>
      <p>{{snap.submissions}} 人提交，{{snap.questions}} 道题，{{snap.points}} 个评分点</p>
      <p>共 {{snap.answers}} 项作答，已答 {{snap.answered}} 项，未答 {{snap.blank}} 项</p>
      <p>{{snap.check_level==='independent'?'独立清单核对':'包内核对'}} · {{snap.unsubmitted===null?'未提交人数未知':snap.unsubmitted+' 人未提交'}}</p>
     </div>
     <small>{{snap.dataset==='demo'?'演示数据':'开发数据'}} · 清单 {{snap.manifest_id}} · {{snap.rule_version}}</small>
    </template>
   </section>
   <template v-if="snap">
    <section>
     <div class="between"><h3>单项试批</h3><small>不保存，不计入统计</small></div>
     <div class="controls">
      <label>学生
       <select v-model="sub" :disabled="locked"><option v-for="s of space.inputs.submissions" :key="s.sub_id" :value="s.sub_id">{{s.student_code}} · {{s.sub_id}}</option></select>
      </label>
      <label>评分点
       <select v-model="point" :disabled="locked"><option v-for="p of space.points" :key="p.point_id" :value="p.point_id">{{p.point_id}}</option></select>
      </label>
      <button class="plain" :disabled="locked" @click="emit('preview',{sub_id:sub,point_id:point})">试批此项</button>
     </div>
     <div role="status" v-if="trial&&trial.sub_id===sub&&trial.point_id===point">
      <p><b>试批得分 {{trial.score}} / {{trial.max_score}}</b> · {{trial.prompt}}</p>
      <p>原答 {{trial.status==='blank'?'未作答':trial.raw_value}} · 参考答案 {{trial.standard}}</p>
      <p v-if="trial.process">解题过程 {{trial.process}}</p>
      <p>评分依据 {{trial.basis}}</p>
     </div>
    </section>
    <section>
     <h3>全班分析</h3>
     <div v-if="run" role="status">
      <div class="between">
       <span>运行 {{run.run_id}} · {{states[run.state]}}<template v-if="run.state==='running'"> · {{steps[run.step]}}</template></span>
       <span>{{run.done}} / {{run.total}} 项</span>
      </div>
      <progress v-if="inProgress(run)" :value="run.done" :max="run.total" aria-label="全班分析进度"/>
      <p v-if="run.state==='failed'" class="failure">{{run.error.message}}</p>
      <p v-if="run.report">初判总分 {{run.report.earned}} / {{run.report.max_score}}</p>
     </div>
     <div class="controls" v-if="!inProgress(run)">
      <label v-if="snap.dataset==='demo'">分析方式
       <select v-model="mode" :disabled="busy"><option value="off">仅规则</option><option value="replay">离线模拟回放</option></select>
      </label>
      <span v-else>仅规则</span>
      <button :class="space.view?'plain':'solid'" :disabled="busy" @click="emit('start',mode)">{{run?'重新分析全班':'开始全班分析'}}</button>
     </div>
    </section>
    <section v-if="space.view||space.otherDraft||space.release">
     <h3>复核与发布</h3>
     <p v-if="space.activeDraftId">复核稿 {{space.activeDraftId}} · 修订 {{space.draft.rev}} · 来自运行 {{space.draft.run_id}}</p>
     <div v-if="space.otherDraft" class="between">
      <p>复核稿来自快照 {{space.otherDraft}}</p>
      <button class="link" :disabled="busy" @click="emit('snapshot',space.otherDraft)">打开复核稿来源</button>
     </div>
     <div v-if="space.release" class="between">
      <p>已发布第 {{space.release.release_no}} 版 · 来自快照 {{space.release.snap_id}}</p>
      <button v-if="space.release.snap_id!==snap.snap_id" class="link" :disabled="busy" @click="emit('snapshot',space.release.snap_id)">打开发布来源</button>
     </div>
     <small v-if="space.release">更正须沿用已发布版本的快照和运行。重新发布前，学生仍看到当前版本。</small>
     <small v-else-if="replacing&&run?.state==='succeeded'">替换将归档原稿，按运行 {{run.run_id}} 的初判重新建稿，原稿的修订和确认不会带入。</small>
     <div class="actions">
      <button v-if="space.view" class="plain" @click="emit('show',false)">{{space.activeDraftId?'查看复核稿':space.draft?'查看发布结果':'查看分析结果'}}</button>
      <button v-if="space.runView" class="plain" @click="emit('show',true)">查看当前运行初判</button>
      <button v-if="!space.release&&run?.state==='succeeded'" :class="replacing?'plain':'solid'" :disabled="locked" @click="emit('draft')">{{replacing?'替换复核稿':'创建复核稿'}}</button>
      <button v-if="!replacing&&space.release?.snap_id===snap.snap_id" class="solid" :disabled="locked" @click="emit('correct')">创建更正稿</button>
     </div>
    </section>
   </template>
  </template>
 </div>
</dialog>
</template>

<style scoped>
.dialog.import-panel{width:min(500px,100%);height:100dvh;max-width:100%;max-height:100dvh;margin:0 0 0 auto;border-radius:0;overflow-wrap:anywhere;--pad:24px}
.import-panel[open]{display:flex;flex-direction:column;animation:none}
header{padding:14px var(--pad);border-bottom:1px solid var(--line)}
.contents{overflow:auto;overscroll-behavior:contain;padding:0 var(--pad) env(safe-area-inset-bottom)}
.notice{padding:12px var(--pad);background:var(--pale);max-height:25dvh;overflow:auto;font-size:14px}
.notice[role=alert],.failure{color:#a32923}
section{display:grid;grid-template-columns:minmax(0,1fr);gap:10px;padding:19px 0;font-size:14px}
section+section{border-top:1px solid var(--line)}
.dialog input[hidden]{display:none}
label{font-weight:600;min-width:0}
.controls,.actions{display:flex;align-items:end;gap:10px}
.controls span,.controls label{flex:1}
.actions{flex-wrap:wrap}
button{flex:none}
progress{display:block;width:100%;height:8px;margin-top:6px;accent-color:var(--blue)}
@media(max-width:500px){
 .dialog.import-panel{--pad:17px}
 .controls{flex-wrap:wrap}
 .controls label{flex-basis:42%}
 .controls button{flex:1 0 100%}
 .actions button{flex:1 0 auto}
}
</style>
