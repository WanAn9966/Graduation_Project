import {summary} from './model.js'

export function gradebook(people,kind,band){
  const grades=people.map(p=>({...p,total:summary(p.rows).total}))
  const marks=new Set(Array.from({length:summary(people[0].rows).max+1},(_,i)=>i))
  for(const p of grades)marks.add(p.total)
  const bins=[...marks].sort((a,b)=>a-b).map(score=>({score,count:grades.filter(p=>p.total===score).length}))
  const roster=grades.filter(p=>band===null||p.total===band).map(p=>{
    const visible=p.rows.filter(r=>kind==='all'||r.k===kind)
    return {...p,visible,stat:summary(visible)}
  })
  const rows=roster.flatMap(p=>p.visible)
  const counts=[rows.filter(r=>r.score===r.max).length,
    rows.filter(r=>!r.blank&&r.score<r.max).length,rows.filter(r=>r.blank).length]
  return {bins,roster,counts}
}
