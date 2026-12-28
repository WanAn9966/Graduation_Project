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


export function requireData(condition,message){
  if(!condition)throw new Error('工作区数据不完整，'+message+'。请刷新后重试。')
}

export function identifier(value){
  requireData(typeof value==='string' && /^\S+$/.test(value),'缺少有效编号')
  return value
}

// 正式成绩是规范的非负十进制字符串。整数位数相同才可按字典序比较。
export function compareScore(a,b){
  if(typeof a==='number')return a-b
  return a.split('.')[0].length-b.split('.')[0].length||(a<b?-1:a>b?1:0)
}

function decimal(raw){
  const value=decimalKey(raw)
  requireData(value!==null && !value.startsWith('-'),'分值无效')
  return value
}

function coverage(pair){
  requireData(Array.isArray(pair) && pair.length===2 && pair.every(Number.isSafeInteger)
    && pair[0]>=0 && pair[0]<=pair[1],'覆盖分母无效')
  return pair
}

function matchesSum(total,a,b){
  const parts=[total,a,b].map(value=>value.split('.'))
  const places=Math.max(...parts.map(([,fraction=''])=>fraction.length))
  const [sum,first,second]=parts.map(([whole,fraction=''])=>BigInt(whole+fraction.padEnd(places,'0')))
  return sum===first+second
}

function metrics(data,rows){
  requireData(data && typeof data==='object','缺少统计结果')
  const [answered,points]=coverage(data.point_coverage)
  const [people,submitted]=coverage(data.people_coverage)
  const answeredRows=rows.filter(row=>!row.blank)
  requireData(points===rows.length && answered===answeredRows.length &&
    submitted===new Set(rows.map(row=>row.subId)).size &&
    people===new Set(answeredRows.map(row=>row.subId)).size,'统计覆盖范围与作答不符')
  const total=decimal(data.earned),max=decimal(data.max_score)
  const lost=decimal(data.lost),blankMax=decimal(data.blank_max),answeredMax=decimal(data.answered_max)
  requireData(max!=='0' && matchesSum(max,answeredMax,blankMax) &&
    matchesSum(answeredMax,total,lost) && (answered===0)===(answeredMax==='0') &&
    (answered===points)===(blankMax==='0'),'统计分值无效')
  const rate=data.rate===null?null:decimal(data.rate)
  requireData((rate===null)===(answeredMax==='0') &&
    (rate===null||/^\d+(?:\.\d)?$/.test(rate)&&compareScore(rate,'100')<=0),'已答得分率无效')
  return {total,max,lost,blankMax,answeredMax,rate:rate===null?null:Number(rate),answered,points,people}
}

function requireReportKeys(data,keys){
  requireData(data && typeof data==='object' && !Array.isArray(data) &&
    Object.keys(data).length===keys.length && keys.every(key=>Object.hasOwn(data,key)),'统计分组与快照不符')
}

const causeNames={calculation_mismatch:'计算结果不符',mean_for_median:'混用均值与中位数'}
const pairKey=(sub,point)=>JSON.stringify([sub,point])

function indexRows(rows){
  requireData(Array.isArray(rows),'缺少评分明细')
  const indexed=new Map()
  for(const row of rows){
    const key=pairKey(identifier(row.sub_id),identifier(row.point_id))
    requireData(!indexed.has(key),'存在重复评分项')
    indexed.set(key,row)
  }
  return indexed
}

export function validateInputs(work,snapshot,inputs){
  requireData(inputs.work_id===work.work_id && inputs.snap_id===snapshot.snap_id,'快照与作业不符')
  const {points,submissions,answers,concepts}=inputs
  requireData(Array.isArray(points) && points.length>0 && points.length===snapshot.points &&
    Array.isArray(submissions) && submissions.length>0 && submissions.length===snapshot.submissions &&
    Array.isArray(answers) && answers.length===snapshot.answers && answers.length===points.length*submissions.length,
    '快照计数不一致')
  for(const list of [points.map(p=>p.point_id),submissions.map(s=>s.sub_id),submissions.map(s=>s.student_code)]){
    requireData(new Set(list.map(identifier)).size===list.length,'编号重复')
  }
  for(const p of points){
    identifier(p.question_id)
    identifier(p.concept_id)
    requireData(typeof p.prompt==='string' && p.prompt.trim() && decimalKey(p.standard)!==null &&
      decimal(p.max_score)!=='0' && concepts && Object.hasOwn(concepts,p.concept_id) &&
      typeof concepts[p.concept_id]==='string','题干、满分或知识点缺失')
  }
  const records=indexRows(answers)
  for(const s of submissions){
    for(const p of points){
      const a=records.get(pairKey(s.sub_id,p.point_id))
      requireData(a && (a.status==='blank'?a.raw_value===null && a.process===null:
        a.status==='answered' && decimalKey(a.raw_value)!==null &&
          (a.process===null||typeof a.process==='string')),'作答状态与原文不符')
    }
  }
  return inputs
}

function projectRow(point,student,answer,item,isDraft){
  requireData(answer && item && item.student_code===student.student_code &&
    item.status===answer.status && point.concept_id===item.concept_id &&
    point.question_id===item.question_id && decimal(point.max_score)===decimal(item.max_score),
    '原答与评分项不匹配')
  const max=decimal(point.max_score)
  const score=decimal(item.score)
  const original=isDraft?decimal(item.initial_score):score
  const blank=answer.status==='blank'
  const cause=isDraft?item.diagnosis:item.candidate
  requireData(cause===null || (cause && typeof cause==='object' &&
    typeof cause.category==='string' && Object.hasOwn(causeNames,cause.category)),'评分错因类别无效')
  requireData(compareScore(score,max)<=0 && compareScore(original,max)<=0 &&
    (!blank||score==='0'&&original==='0') && typeof item.basis==='string' &&
    typeof item.trace?.stop==='string','初判、分数或轨迹无效')
  if(isDraft){
    requireData(item.raw_value===answer.raw_value && item.process===answer.process &&
      Number.isSafeInteger(item.item_rev) && (item.ok_rev===null||item.ok_rev===item.item_rev)
      && typeof item.public_basis==='string' && typeof item.ever_adjusted==='boolean','复核状态无效')
  }
  return {
    id:pairKey(student.sub_id,point.point_id),subId:student.sub_id,pointId:point.point_id,
    q:'p:'+point.point_id,k:'k:'+point.concept_id,student:student.student_code,
    blank,value:answer.raw_value,process:answer.process,standard:point.standard,original,max,score,
    cause:cause===null?'':causeNames[cause.category],evidence:cause?.evidence,
    publicBasis:isDraft?item.public_basis:item.basis,advice:isDraft?item.advice:item.candidate?.advice,
    trace:item.trace,outcome:item.outcome,ok:isDraft && item.ok_rev===item.item_rev,
    changed:isDraft && item.item_rev>1,everAdjusted:isDraft && item.ever_adjusted
  }
}

export function projectReview(work,inputs,source){
  requireData(source.work_id===work.work_id && source.snap_id===inputs.snap_id,'结果来自其他快照')
  const isDraft=Object.hasOwn(source,'draft_id')
  const report=source.report
  const answers=indexRows(inputs.answers)
  const results=indexRows(isDraft?source.items:source.marks)
  requireData(answers.size===results.size,'作答和评分数量不符')
  // Prefix UI keys so an imported identifier such as "all" cannot select the filter sentinel.
  const pointKeys=inputs.points.map(p=>'p:'+p.point_id)
  const conceptIds=[...new Set(inputs.points.map(p=>p.concept_id))]
  const catalog={
    title:work.title,course:work.course_code,classId:work.class_id,points:pointKeys,paperSource:'原始作答',
    concepts:Object.fromEntries(conceptIds.map(k=>['k:'+k,inputs.concepts[k]])),
    exercises:Object.fromEntries(inputs.points.map(p=>['p:'+p.point_id,p.prompt])),
    labels:Object.fromEntries(inputs.points.map(p=>['p:'+p.point_id,p.point_id]))
  }
  function conceptsFor(data,rows){
    requireReportKeys(data.by_concept,conceptIds)
    const groups=new Map(conceptIds.map(k=>['k:'+k,[]]))
    for(const row of rows)groups.get(row.k).push(row)
    return Object.fromEntries(conceptIds.map(k=>['k:'+k,metrics(data.by_concept[k],groups.get('k:'+k))]))
  }
  requireReportKeys(report?.by_student,inputs.submissions.map(s=>s.sub_id))
  const people=inputs.submissions.map((student,n)=>{
    const personal=report.by_student[student.sub_id]
    const rows=inputs.points.map(point=>{
      const key=pairKey(student.sub_id,point.point_id)
      return projectRow(point,student,answers.get(key),results.get(key),isDraft)
    })
    return {n,name:student.student_code,student:student.student_code,subId:student.sub_id,rows,
      stat:metrics(personal,rows),byConcept:conceptsFor(personal,rows)}
  })
  const rows=people.flatMap(p=>p.rows)
  const stat=metrics(report,rows)
  const conceptStats=Object.entries(conceptsFor(report,rows)).map(([k,values])=>({k,name:catalog.concepts[k],...values}))
  return {catalog,stat,conceptStats,people,rows}
}
