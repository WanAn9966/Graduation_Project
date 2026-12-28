import {test} from 'node:test'
import assert from 'node:assert/strict'
import {effectScope} from 'vue'
import {useWorkspace} from './runtime/useWorkspace.js'

function instance(t){
  const scope=effectScope()
  t.after(()=>scope.stop())
  return scope.run(()=>useWorkspace())
}

const anonymous=()=>Response.json({csrf_token:'anonymous'},{status:401})
const authenticated=()=>Response.json({user_id:'T',class_id:'C',role:'teacher',student_code:null,
  can_adjust:false,csrf_token:'authenticated'})

test('旧的会话恢复先结束时继续等待最新会话',async t=>{
  const reads=[]
  t.mock.method(globalThis,'fetch',()=>new Promise(resolve=>reads.push(resolve)))
  const state=instance(t)

  const old=state.restore()
  const latest=state.restore()
  reads[0](anonymous())
  await old
  assert.equal(state.busy.value,true)
  assert.equal(state.error.value,'')

  reads[1](anonymous())
  await latest
  assert.equal(state.busy.value,false)
  assert.equal(state.ready.value,true)
  assert.equal(state.error.value,'')
})

test('重复点击只退出一次，且退出成功后立即通知其他标签页',async t=>{
  const broadcast=t.mock.method(BroadcastChannel.prototype,'postMessage')
  const deletes=[]
  const reconnect=Promise.withResolvers(), reconnectStarted=Promise.withResolvers()
  let firstRead=true
  t.mock.method(globalThis,'fetch',(path,{method})=>{
    if(method==='DELETE')return new Promise(resolve=>deletes.push(resolve))
    if(path==='/api/works')return Response.json([])
    if(firstRead){
      firstRead=false
      return authenticated()
    }
    reconnectStarted.resolve()
    return reconnect.promise
  })
  const state=instance(t)
  await state.restore()

  const logout=state.logout()
  const duplicate=state.logout()
  assert.equal(deletes.length,1)
  deletes[0](new Response(null,{status:204}))
  await reconnectStarted.promise
  assert.equal(broadcast.mock.callCount(),1)
  assert.equal(state.actor.value,null)

  reconnect.resolve(anonymous())
  await Promise.all([logout,duplicate])
  assert.equal(state.ready.value,true)
})

test('登录回执断线后重新读取已提交的会话',async t=>{
  const broadcast=t.mock.method(BroadcastChannel.prototype,'postMessage')
  let loggedIn=false, logins=0
  t.mock.method(globalThis,'fetch',(path,{method})=>{
    if(method==='POST'){
      logins++
      loggedIn=true
      return {status:200,ok:true,json:async()=>{throw new TypeError('响应读取中断')}}
    }
    if(path==='/api/works')return Response.json([])
    return loggedIn?authenticated():anonymous()
  })
  const state=instance(t)
  await state.restore()
  await state.login('T','password')

  assert.equal(state.actor.value?.user_id,'T')
  assert.equal(state.error.value,'')
  assert.equal(logins,1)
  assert.equal(broadcast.mock.callCount(),1)
})

test('退出回执断线时，手动重连确认退出后通知其他标签页',async t=>{
  const broadcast=t.mock.method(BroadcastChannel.prototype,'postMessage')
  let loggedIn=true, online=true
  t.mock.method(globalThis,'fetch',(path,{method})=>{
    if(method==='DELETE'){
      loggedIn=false
      online=false
    }
    if(!online)throw new TypeError('网络连接中断')
    if(path==='/api/works')return Response.json([])
    return loggedIn?authenticated():anonymous()
  })
  const state=instance(t)
  await state.restore()
  await state.logout()
  assert.equal(state.ready.value,false)
  assert.equal(broadcast.mock.callCount(),0)

  online=true
  await state.restore()
  assert.equal(state.actor.value,null)
  assert.equal(state.ready.value,true)
  assert.equal(broadcast.mock.callCount(),1)
})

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


test('登录回执断线后遇到另一账号，按服务端会话展示并说明账号已切换',async t=>{
  const channel=t.mock.method(BroadcastChannel.prototype,'postMessage')
  let signed=false
  t.mock.method(globalThis,'fetch',(path,{method})=>{
    if(method==='POST'){
      signed=true
      throw new TypeError('登录回执中断')
    }
    if(path==='/api/works')return Response.json([])
    return signed?authenticated():anonymous()
  })
  const state=instance(t)
  await state.restore()
  await state.login('Other','password')
  assert.equal(state.actor.value.user_id,'T')
  assert.match(state.error.value,/当前会话已切换为 T/)
  assert.equal(channel.mock.callCount(),0)
})
