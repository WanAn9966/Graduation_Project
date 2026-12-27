import manifest from '../docs/superpowers/specs/examples/descriptive-statistics/manifest.json' with {type:'json'}
import answers from '../docs/superpowers/specs/examples/descriptive-statistics/answers.json' with {type:'json'}

export const concepts=manifest.concepts
export const students=manifest.roster
export const points=manifest.points.map(p=>p.point_id)
export const exercises={
  Q1:'计算 2、4、9 的算术平均数。',
  Q2:'计算 2、4、9 的中位数。',
  Q3a:'计算 1、3、8、12 的算术平均数。',
  Q3b:'计算 1、3、8、12 的中位数。'
}
const advice={
  Q1:'把三个数相加得到 15，再检查 15 ÷ 3 的结果。',
  Q2:'将 2、4、9 从小到大排列，取中间位置的数。注意区分平均数和中位数。',
  Q3a:'先将 1、3、8、12 相加，再用总和除以数据的个数。',
  Q3b:'四个数已经按大小排列，取中间两个数 3 和 8，再求它们的平均数。'
}

// 与 numeric-v1 一样，只规范比较用的副本，保留原答中的小数位。
export function decimalKey(raw){
  if(typeof raw!=='string'||!/^[-+]?[0-9]+(?:\.[0-9]+)?$/.test(raw))return null
  const [whole,fraction='']=raw.replace(/^[+-]/,'').split('.')
  const integer=whole.replace(/^0+(?=[0-9])/,'')
  let end=fraction.length
  while(end&&fraction[end-1]==='0')end--
  const digits=fraction.slice(0,end)
  const negative=raw.startsWith('-')&&(integer!=='0'||digits.length>0)
  return (negative?'-':'')+integer+(digits?'.'+digits:'')
}

export function original(s,a){
  const p=manifest.points.find(p=>p.point_id===a.point_id)
  const q=a.point_id, student=s.student_code, max=Number(p.max_score)
  const blank=a.status==='blank'
  const value=decimalKey(a.raw_value),standard=decimalKey(p.standard)
  if(standard===null)throw Error('参考答案应为普通十进制字符串')
  if(!blank&&value===null)throw Error('作答应为普通十进制字符串')
  const right=!blank&&value===standard
  const score=right?max:0
  const cause=right||blank||!a.process?'':q==='Q1'?'计算结果不符':q==='Q2'?'混用均值与中位数':''
  const publicBasis=blank?'本题未作答，作业计 0 分，不计入已答得分率。':
    right?'数值与参考答案一致，得满分。':'作答 '+a.raw_value+'，与参考值 '+p.standard+' 不符，按数值匹配规则计 0 分。'
  return {id:student+'-'+q,q,student,k:p.concept_id,blank,max,value:a.raw_value,process:a.process,
    standard:p.standard,original:score,score,cause,initialCause:cause,advice:right?'计算准确，继续保持。':advice[q],
    publicBasis,ok:blank||right,changed:false,everAdjusted:false}
}

const copyRows=rows=>rows.map(r=>({...r}))
export function demo(fresh=false){
  const rows=answers.submissions.flatMap(s=>s.answers.map(a=>original(s,a)))
  if(fresh)rows.forEach(r=>r.ok=false)
  return {rows,published:fresh?null:rows.map(r=>({...r,ok:true})),version:fresh?0:1,rev:1,approved:false,locked:false,history:[]}
}

export function summary(rows){
  const done=rows.filter(r=>!r.blank)
  const max=rows.reduce((v,r)=>v+r.max,0)
  const total=done.reduce((v,r)=>v+r.score,0)
  const answeredMax=done.reduce((v,r)=>v+r.max,0)
  return {total,max,answered:done.length,answeredMax,lost:answeredMax-total,blankMax:max-answeredMax,
    points:rows.length,people:new Set(done.map(r=>r.student)).size,
    rate:answeredMax===0?null:Math.round(1000*total/answeredMax)/10}
}
export const percent=n=>n===null?'证据不足':n.toFixed(1)+'%'
export const label=q=>q.replace('Q','第 ').replace('3a','3（1）').replace('3b','3（2）')+' 题'
export const normal=r=>!r.changed && !r.everAdjusted && (r.blank||r.score===r.max)
export function edit(s,id,f,reason){
  const r=s.rows.find(x=>x.id===id)
  if(s.locked || !r)throw Error('请先创建更正稿')
  if(!Number.isFinite(f.score)||f.score<0||f.score>r.max||(r.blank&&f.score!==0)) throw Error('分数超出范围')
  if(!reason.trim())throw Error('请填写内部修改理由')
  if(!f.publicBasis.trim()||(r.score!==f.score&&f.publicBasis.trim()===r.publicBasis))throw Error('改分后请填写新的公开评分依据')
  if(!f.advice.trim())throw Error('请填写学习建议')
  const patch={score:f.score,publicBasis:f.publicBasis.trim(),advice:f.advice.trim(),cause:r.blank||f.score===r.max?'':f.cause}
  const keys=Object.keys(patch).filter(k=>patch[k]!==r[k])
  if(!keys.length)throw Error('尚未修改内容')
  s.rev++
  s.approved=false
  s.history.unshift({id,time:new Date().toLocaleString('zh-CN',{hour12:false}),rev:s.rev,version:s.version+1,reason:reason.trim(),before:{...r},after:patch,keys})
  Object.assign(r,patch,{ok:false,changed:true,everAdjusted:r.everAdjusted||keys.includes('score')})
}
export function confirmOne(s,id){
  if(s.locked)throw Error('已发布版本只读')
  s.rows.find(r=>r.id===id).ok=true
}
export function bulk(s){
  if(s.locked)throw Error('已发布版本只读')
  s.rows.filter(normal).forEach(r=>r.ok=true)
}
export function approve(s){
  if(s.locked||!s.rows.every(r=>r.ok))throw Error('仍有未确认项')
  s.approved=true
}
export function release(s){
  if(!s.approved || s.locked || !s.rows.every(r=>r.ok))throw Error('请先确认整稿')
  s.published=copyRows(s.rows)
  s.locked=true
  s.version++
}
export function correct(s){
  if(!s.locked)throw Error('已有在审稿件')
  s.rows=s.published.map(r=>({...r,ok:false,changed:false}))
  s.approved=false;s.locked=false;s.rev=1
}
