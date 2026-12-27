import { demo, original, points, students } from './model.js'

const names='林知夏 陈屿 许清禾 张远 周亦辰 姜宁 宋予安 李沐然 方晨 卢清 王念 顾言 刘初 彭安琪 杨可 邵原 胡语桐 齐川 吴悠 赵晨 蔡可心 范思远 林烁 陶若涵 叶承宇 乔沐 孙亦扬 康平 金一凡 温文 方南 董浩'.split(' ')
// S04–S32，按评分点顺序用 1、0、- 表示正确、错误和未答。
const marks=[
  '1001','0101','1110','1101','0011','1101','1001','0111','0110','0100','1011','1001','0111',
  '1011','1111','1111','1111','1010','11-1','1111','0111','1111','1111','1110','1111','1111','0101','1111','1111'
]
const cases={
  'S04-Q3a':{process:'12 + 8 + 3 + 1 = 24，再除以 3',value:'8',cause:'数据个数有误',advice:'有 4 个数据，先数清个数再作除法。'},
  'S05-Q1':{process:'( 2 + 4 + 9 ) ÷ 3 = 6',value:'6',cause:'计算结果不符',advice:'列式正确，请重新计算 15 ÷ 3。'},
  'S06-Q3b':{process:'中间的两个数取左边的 3',value:'3',cause:'只取一个中间数',advice:'偶数个数据有两个中间数，求出它们的平均数。'},
  'S07-Q3a':{process:'( 1 + 3 + 8 + 12 ) ÷ 4 = 5',value:'5',cause:'计算结果不符',advice:'列式正确，请核对 24 ÷ 4。'},
  'S08-Q2':{process:'相加是 15，一共有 3 个数',value:'5',cause:'混用均值与中位数',advice:'中位数要按顺序找中间的位置。'},
  'S09-Q3a':{process:'把中间的两个数加起来除以 2',value:'5.5',cause:'混用均值与中位数',advice:'平均数需要使用全部数据。'}
}

export function classroom(size=32,fresh=false){
  const state=demo(fresh)
  state.roster=names.slice(0,size).map((name,n)=>({student:'S'+String(n+1).padStart(2,'0'),name,n}))
  for(const {student,n} of state.roster.slice(students.length)){
    points.forEach((q,i)=>{
      const evidence=cases[student+'-'+q]
      const mark=marks[n-students.length][i]
      const value=evidence?evidence.value:{'1':state.rows[i].standard,'0':['4','5','5.5','6'][i],'-':null}[mark]
      const row=original({student_code:student},{point_id:q,status:mark==='-'?'blank':'answered',
        raw_value:value,process:evidence?evidence.process:null})
      if(evidence){
        row.initialCause=row.cause=evidence.cause
        row.advice=evidence.advice
      }else row.advice=row.blank?'尚未作答。':mark==='1'?'数值正确。':'请按题意重新计算。'
      row.ok=!fresh&&!evidence
      state.rows.push(row)
      state.published?.push({...row,ok:true})
    })
  }
  return state
}
