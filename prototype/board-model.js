import {compareScore} from './runtime/shapes.js'

// 只为展示计算均分和条形长度。把两个十进制数对齐后做整数除法，最后四舍五入。
function scaledRatio(value,max,scale){
  const [v,vd='']=value.split('.')
  const [m,md='']=max.split('.')
  const places=Math.max(vd.length,md.length)
  const numerator=BigInt(v+vd.padEnd(places,'0'))
  const denominator=BigInt(m+md.padEnd(places,'0'))
  return (numerator*scale+denominator/2n)/denominator
}

export function meanScore(total,count){
  if(typeof total==='number')return (total/count).toFixed(2)
  const cents=scaledRatio(total,String(count),100n)
  return cents/100n+'.'+String(cents%100n).padStart(2,'0')
}

export function scoreShare(value,max){
  if(typeof value==='number')return value/max
  return Number(scaledRatio(value,max,1000000n))/1000000
}

export function gradebook(people,kind,band){
  const marks=new Map()
  const {max}=people[0].stat
  if(typeof max==='number')for(let i=0;i<=max;i++)marks.set(i,0)
  for(const {stat:{total}} of people){
    const count=marks.get(total)
    marks.set(total,count===undefined?1:count+1)
  }
  const bins=[...marks.keys()].sort(compareScore).map(score=>({score,count:marks.get(score)}))
  const roster=people.filter(p=>band===null||p.stat.total===band).map(p=>{
    const visible=p.rows.filter(r=>kind==='all'||r.k===kind)
    return {...p,visible,total:p.stat.total,stat:kind==='all'?p.stat:p.byConcept[kind]}
  })
  const rows=roster.flatMap(p=>p.visible)
  const counts=[0,0,0]
  for(const r of rows)counts[r.blank?2:r.score===r.max?0:1]++
  return {bins,roster,counts}
}
