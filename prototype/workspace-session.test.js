import {test} from 'node:test'
import assert from 'node:assert/strict'
import {effectScope} from 'vue'
import {useWorkspace} from './runtime/useWorkspace.js'

function instance(t){
  const scope=effectScope()
  t.after(()=>scope.stop())
  return scope.run(()=>useWorkspace())
}

test('已登录但读取作业时过期，清空旧身份并重新取得匿名令牌',async t=>{
  const state=instance(t)
  let calls=0
  state.api.session=async()=>++calls===1?{user_id:'T',class_id:'C',role:'teacher'}:null
  state.api.get=async()=>{throw Object.assign(new Error('登录已失效'),{status:401})}
  await state.restore()
  assert.equal(state.actor.value,null)
  assert.equal(calls,2)
  assert.equal(state.ready.value,true)
})

test('写入后响应体断线，重试保留原始作答和请求号',async t=>{
  const state=instance(t)
  const receipts=[]
  state.api.importPacket=async(...args)=>{
    receipts.push(args.slice(0,3))
    throw Object.assign(new Error('读取中断'),{status:201})
  }
  state.workId.value='W'
  await state.upload(new Blob(['{"packet":1}']))
  assert.equal(typeof state.retry.value,'function')
  await state.retry.value()
  assert.equal(receipts.length,2)
  assert.ok(receipts[0][2])
  assert.deepEqual(receipts[0],receipts[1])
})

test('运行期间禁止提交与终态刷新冲突的导入',async t=>{
  const state=instance(t)
  state.space.value={run:{state:'running'}}
  let calls=0
  state.api.importPacket=async()=>{calls++}
  await state.upload(new Blob(['{}']))
  assert.equal(calls,0)
})
