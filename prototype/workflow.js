import {normal} from './runtime/shapes.js'

export function queueRows(rows,roster,{mode,question,term}){
 const needle=term.trim().toLowerCase()
 const names=new Map(roster.map(p=>[p.student,p.name]))
 const selected=rows.filter(r=>{
  if(mode==='pending'&&r.ok||mode==='done'&&!r.ok)return false
  if(question!=='all'&&r.q!==question)return false
  return [r.student,names.get(r.student),r.cause,r.pointId??r.q].some(value=>value.toLowerCase().includes(needle))
 })
 return mode==='pending'?selected.sort((a,b)=>Number(normal(a))-Number(normal(b))):selected
}

export function stepFrom(list,id){
 const at=list.findIndex(r=>r.id===id)
 return list[at+1]?.id??list[at-1]?.id
}

export function publishedFor(state,student){
 if(!state.published)return null
 return state.published.filter(r=>r.student===student)
  .map(({id,q,k,max,blank,score,advice,value,standard,process,cause,publicBasis})=>
    ({id,q,k,max,blank,score,advice,value,standard,process,cause,publicBasis}))
}
