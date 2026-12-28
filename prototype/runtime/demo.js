import {concepts,exercises,points,summary} from '../model.js'
export {classroom} from '../classroom.js'

export const catalog={
  title:'描述统计',course:'统计学基础',classId:'C01',concepts,exercises,points,paperSource:'模拟原答 · 文字排版',
  labels:Object.fromEntries(points.map(q=>[q,q]))
}

export function demoStats(rows){
  return Object.entries(concepts).map(([k,name])=>({k,name,...summary(rows.filter(r=>r.k===k))}))
}

export function demoPeople(state){
  return state.roster.map(person=>{
    const rows=state.rows.filter(r=>r.student===person.student)
    const byConcept=Object.fromEntries(demoStats(rows).map(s=>[s.k,s]))
    return {...person,rows,stat:summary(rows),byConcept}
  })
}
