import test from 'node:test'
import assert from 'node:assert/strict'
import { demo, bulk, confirmOne } from './model.js'
import { queueRows, publishedFor, stepFrom } from './workflow.js'

const roster = ['林知夏','陈屿','许清禾'].map((name,n)=>({student:'S0'+(n+1),name,n}))
const filter = {mode:'pending',question:'all',term:''}

test('待复核队列优先失分，搜索姓名、题号、学号、错因，已确认与全部可切换',()=>{
 const s=demo(true)
 const list=f=>queueRows(s.rows,roster,{...filter,...f})
 assert.deepEqual(list().slice(0,2).map(r=>r.id),['S01-Q2','S02-Q1'])
 assert.deepEqual(list({question:'Q1',term:'陈'}).map(r=>r.id),['S02-Q1'])
 assert.equal(list({term:'s01'}).length,4)
 assert.equal(list({term:'混用'}).length,1)
 assert.equal(list({term:'无此人'}).length,0)
 bulk(s)
 assert.equal(list({mode:'all'}).length,12)
 assert.equal(list({mode:'done'}).length,10)
 assert.equal(stepFrom(list(),'S01-Q2'),'S02-Q1')
 assert.equal(stepFrom(list(),'S02-Q1'),'S01-Q2')
 confirmOne(s,'S01-Q2')
 assert.equal(stepFrom(list(),'S02-Q1'),undefined)
})
test('学生只接收本人当前发布版，首次发布前无反馈，不透传原判与复核字段',()=>{
 const s=demo()
 s.rows[0].score=0
 const published=publishedFor(s,'S01')
 assert.equal(published.length,4)
 assert.equal(published[0].score,2)
 assert.ok(published.every(r=>r.id.startsWith('S01-')))
 for(const key of ['ok','student','reason','initialCause','original','changed'])assert.equal(key in published[1],false)
 assert.equal(publishedFor(demo(true),'S01'),null)
})
