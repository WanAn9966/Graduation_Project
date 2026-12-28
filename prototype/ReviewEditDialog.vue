<script setup>
import {computed,nextTick,onMounted,reactive,ref,useId} from 'vue'
import {X} from 'lucide-vue-next'
import {compareScore,decimalKey} from './runtime/shapes.js'

const props=defineProps({
 row:{type:Object,required:true},draft:{type:Object,required:true},writable:Boolean,busy:Boolean,canAdjust:Boolean,
 save:{type:Function,required:true},reload:{type:Function,required:true}
})
const emit=defineEmits(['close'])
const dialog=ref(),firstField=ref(),basisField=ref()
const base=ref(snapshot()),sending=ref(false),reloading=ref(false),conflicted=ref(false),uncertain=ref(null),error=ref('')
const initial=base.value.row
const form=reactive({score:initial.score,advice:initial.advice??'',basis:initial.publicBasis,reason:'',diagnosis:'keep'})
const title=useId(),scope=useId(),diagnosisLabel=useId()

const sameItem=computed(()=>base.value.draftId===props.draft?.draft_id&&base.value.row.id===props.row.id)
const newer=computed(()=>sameItem.value&&base.value.rev!==props.draft.rev)
const needsReview=computed(()=>!uncertain.value&&(conflicted.value||newer.value))
const locked=computed(()=>reloading.value||sending.value||!!uncertain.value||!props.writable||!sameItem.value)
const canSave=computed(()=>props.writable&&sameItem.value&&!props.busy&&!sending.value&&!reloading.value&&!needsReview.value)
const score=computed(()=>{
 const entered=form.score.trim()
 return /^[0-9]+(?:\.[0-9]+)?$/.test(entered)&&entered.length<=256?decimalKey(entered):null
})
const scoreChanged=computed(()=>score.value!==null&&score.value!==base.value.row.score)
const scoreInRange=computed(()=>score.value!==null&&compareScore(score.value,base.value.row.max)<=0)
const lost=computed(()=>scoreInRange.value&&!base.value.row.blank&&compareScore(score.value,base.value.row.max)<0)
const dirty=computed(()=>form.score!==base.value.row.score||form.basis!==base.value.row.publicBasis||
 form.advice!==(base.value.row.advice??'')||form.reason!==''||form.diagnosis!=='keep')

function snapshot(){
 return {draftId:props.draft.draft_id,rev:props.draft.rev,row:{...props.row}}
}
function focusEditor(){
 const field=firstField.value?.disabled?basisField.value:firstField.value
 field?.focus({preventScroll:true})
}
onMounted(()=>{
 dialog.value.showModal()
 focusEditor()
 dialog.value.scrollTop=0
})
function closeEditor(){
 dialog.value?.close()
 emit('close')
}
async function reloadDraft(){
 if(props.busy||sending.value||reloading.value)return
 reloading.value=true
 try{
  const result=await props.reload()
  error.value=result.ok?'':result.error||'未能读取最新复核稿。请重试。'
 }finally{
  reloading.value=false
 }
}
function dismiss(){
 if(sending.value||reloading.value)return
 if(uncertain.value){
  if(!window.confirm('保存结果未确认。确定关闭并放弃在这里重试吗？'))return
 }else if(dirty.value&&!window.confirm('本次修改尚未保存。确定放弃修改并关闭吗？'))return
 closeEditor()
}
function rebase(){
 if(!props.writable||!newer.value||props.busy||sending.value||reloading.value||uncertain.value)return
 const before=base.value.row
 const latest=props.row
 if(score.value===before.score)form.score=latest.score
 if(form.basis===before.publicBasis)form.basis=latest.publicBasis
 if(form.advice===(before.advice??''))form.advice=latest.advice??''
 base.value=snapshot()
 conflicted.value=false
 error.value=''
 nextTick(focusEditor)
}
function makeChange(){
 const {row}=base.value
 const reason=form.reason.trim()
 const publicBasis=form.basis.trim()
 const advice=form.advice.trim()||null
 if(!scoreInRange.value||row.blank&&score.value!=='0')return '请输入 0 到满分之间的有效分数，未答项保留 0 分。'
 if(scoreChanged.value&&!props.canAdjust)return '当前账号没有改分权限。'
 if(!publicBasis)return '请填写公开评分依据。'
 if(scoreChanged.value&&publicBasis===row.publicBasis.trim())return '改分时请更新公开评分依据。'
 if(!reason)return '请填写修改理由。'
 const fields={}
 if(scoreChanged.value)fields.score=form.score.trim()
 if(publicBasis!==row.publicBasis.trim())fields.public_basis=publicBasis
 if(lost.value&&form.diagnosis==='unknown')fields.diagnosis='unknown'
 if(advice!==(row.advice??null)||advice&&(scoreChanged.value||fields.diagnosis&&row.cause))fields.advice=advice
 if(!Object.keys(fields).length)return '请至少修改一项复核内容。'
 return {sub_id:row.subId,point_id:row.pointId,reason,...fields}
}
async function submit(){
 if(!canSave.value)return
 const pending=uncertain.value
 const change=pending?pending.change:makeChange()
 if(typeof change==='string'){error.value=change;return}
 const rev=pending?pending.rev:base.value.rev
 error.value=''
 sending.value=true
 try{
  const result=await props.save(change,rev,pending?.requestId)
  if(result.ok){closeEditor();return}
  conflicted.value=!!result.conflict
  uncertain.value=result.requestId&&!result.conflict?{change,rev,requestId:result.requestId}:null
  if(uncertain.value)error.value='保存结果未确认。请重试本次保存，系统将沿用原请求。'
  else error.value=result.error||'保存修订失败，请核对后重试。'
 }finally{
  sending.value=false
 }
}
</script>

<template>
 <dialog ref="dialog" class="dialog tall connected-editor" :aria-labelledby="title" :aria-describedby="scope" @cancel.prevent="dismiss">
  <div class="dialog-body">
   <div class="spread">
    <h2 :id="title">修改复核结果</h2>
    <button type="button" class="ic" aria-label="关闭" :disabled="sending||reloading" @click="dismiss"><X/></button>
   </div>
   <form class="edit-form" @submit.prevent="submit">
    <p :id="scope" class="sub">{{base.row.student}} · {{base.row.pointId}}　初判 {{base.row.original}} / {{base.row.max}} 分</p>
    <p v-if="!sameItem||!writable" class="warning" role="alert">{{sameItem?'当前复核稿已无法编辑。':'原评分项或复核稿已切换，保留的输入只能核对。'}}</p>
    <div v-else-if="needsReview" class="review-conflict" role="status">
     <b>{{newer?'复核稿已更新':'请读取最新复核稿'}}</b>
     <dl v-if="newer">
      <dt>当前修订</dt><dd>{{draft.rev}}</dd>
      <dt>得分</dt><dd>{{row.score}} / {{row.max}} 分</dd>
      <dt>公开依据</dt><dd>{{row.publicBasis}}</dd>
      <dt>学生评语</dt><dd>{{row.advice??'尚无评语'}}</dd>
      <dt v-if="!row.blank&&row.score!==row.max">错因</dt><dd v-if="!row.blank&&row.score!==row.max">{{row.cause||'无法归因'}}</dd>
     </dl>
     <button v-if="newer" class="btn outline" type="button" :disabled="busy||reloading" @click="rebase">按最新版重新核对</button>
     <button v-else class="btn outline" type="button" :disabled="busy||reloading" @click="reloadDraft">{{reloading?'正在加载…':'重新加载复核稿'}}</button>
    </div>
    <fieldset class="edit-fields" :disabled="locked">
     <div class="fields">
      <label>复核得分（满分 {{base.row.max}}）
       <input ref="firstField" v-model="form.score" type="text" inputmode="decimal" :disabled="!canAdjust||base.row.blank" required>
      </label>
      <div v-if="lost">
       <label :for="diagnosisLabel">错因</label>
       <select :id="diagnosisLabel" v-model="form.diagnosis">
        <option value="keep">{{scoreChanged?'按改分结果清除错因':base.row.cause?'保留'+base.row.cause:'维持当前判断'}}</option>
        <option value="unknown">标记为无法归因</option>
       </select>
      </div>
      <p v-else-if="base.row.blank" class="note">未答项保留 0 分。</p>
      <p v-else-if="scoreInRange" class="note">满分项不保留错因。</p>
     </div>
     <label>公开评分依据 <span>学生可见</span>
      <textarea ref="basisField" v-model="form.basis" rows="2" required></textarea>
     </label>
     <label>给学生的评语 <span>学生可见</span>
      <textarea v-model="form.advice" rows="2"></textarea>
     </label>
     <label>修改理由 <span>仅教师可见</span>
      <input v-model="form.reason" required>
     </label>
    </fieldset>
    <p v-if="scoreInRange&&scoreChanged" class="sub">分数变更　{{base.row.score}} → {{score}} 分</p>
    <p v-if="draft?.state==='confirmed'&&sameItem" class="sub">保存后需重新确认本项和整稿。</p>
    <p v-if="error" class="warning" role="alert">{{error}}</p>
    <div class="dialog-actions">
     <button type="button" class="btn outline" :disabled="sending||reloading" @click="dismiss">取消</button>
     <button class="btn primary" type="submit" :disabled="!canSave">{{sending?'正在保存…':uncertain?'重试本次保存':'保存修订'}}</button>
    </div>
   </form>
  </div>
 </dialog>
</template>

<style scoped>
.warning,.review-conflict{white-space:pre-wrap;overflow-wrap:anywhere}
.connected-editor{overscroll-behavior:contain}
.edit-fields{display:grid;gap:14px;border:0;padding:0;margin:0;min-inline-size:0}
.edit-fields .fields>*{min-width:0}
.connected-editor .dialog-actions{margin-top:2px}
.review-conflict{padding:12px;border:1px solid #e4cc9c;border-radius:7px;background:#fffaf0}
.review-conflict dl{display:grid;grid-template-columns:auto minmax(0,1fr);gap:5px 12px;margin:8px 0}
.review-conflict dt{font-weight:600}
.review-conflict dd{margin:0}
@media(max-width:900px),(pointer:coarse){
 .dialog-actions .btn,.review-conflict .btn{min-height:44px}
 .connected-editor input,.connected-editor select,.connected-editor textarea{font-size:16px}
}
</style>
