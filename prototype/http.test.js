import {test} from 'node:test'
import assert from 'node:assert/strict'
import {createHttp} from './runtime/http.js'

const user={user_id:'T01',class_id:'C01',role:'teacher',student_code:null,can_adjust:true}
const anonymous=()=>Response.json({csrf_token:'anon'},{status:401})
const signedIn=()=>Response.json({...user,csrf_token:'signed'})

function exchange(...responses){
  const sent=[]
  const http=createHttp(async(url,options)=>{
    sent.push({url,...options})
    return responses.shift()
  })
  return {sent,http}
}

test('匿名会话只给登录提供令牌，登录后写入和退出使用新令牌',async()=>{
  const {signal}=new AbortController()
  const {http,sent}=exchange(anonymous(),signedIn(),Response.json([]),
    Response.json({run_id:'8'},{status:202}),new Response(null,{status:204}))
  assert.equal(await http.session(signal),null)
  assert.deepEqual(await http.login('T01',' pass ',signal),user)
  assert.deepEqual(await http.get('/works',signal),[])
  assert.deepEqual(await http.post('/runs',{snap_id:'1'},signal),{run_id:'8'})
  assert.equal(await http.logout(signal),undefined)
  assert.deepEqual(sent.map(r=>[r.method,r.url,new Headers(r.headers).get('X-CSRF-Token')]),[
    ['GET','/api/session',null],['POST','/api/session','anon'],['GET','/api/works',null],
    ['POST','/api/runs','signed'],['DELETE','/api/session','signed']
  ])
  for(const r of sent){
    assert.equal(r.credentials,'same-origin')
    assert.equal(r.cache,'no-store')
    assert.equal(r.signal,signal)
    if(r.method==='POST')assert.equal(new Headers(r.headers).get('Content-Type'),'application/json')
  }
  assert.deepEqual(JSON.parse(sent[1].body),{user_id:'T01',password:' pass '})
  assert.deepEqual(JSON.parse(sent[3].body),{snap_id:'1'})
  await assert.rejects(http.post('/runs',{}),{status:401})
  assert.equal(sent.length,5)
})

test('登录失败不回显口令，手动重登仍使用同一匿名令牌',async()=>{
  const {http,sent}=exchange(anonymous(),Response.json({detail:'口令有误 abc123'},{status:401}),signedIn())
  await http.session()
  await assert.rejects(http.login('T01','abc123'),error=>{
    assert.equal(error.status,401)
    assert.match(error.message,/账号|口令/)
    assert.doesNotMatch(error.message,/abc123/)
    return true
  })
  assert.equal(sent.length,2)
  assert.deepEqual(await http.login('T01','changed'),user)
  assert.equal(new Headers(sent[2].headers).get('X-CSRF-Token'),'anon')
})

test('业务请求 401 强制重新登录，匿名响应必须提供有效令牌',async()=>{
  const {http,sent}=exchange(signedIn(),Response.json({detail:'请先登录'},{status:401}),
    Response.json({},{status:401}))
  assert.deepEqual(await http.session(),user)
  await assert.rejects(http.get('/works'),{status:401,message:/登录/})
  await assert.rejects(http.post('/runs',{}),{status:401})
  assert.equal(sent.length,2)
  await assert.rejects(http.session(),{status:401})
})

test('保留可用的业务说明与状态码，隐藏错误页和非法响应',async()=>{
  const {http}=exchange(signedIn(),Response.json({detail:'复核稿已变化，请重新加载'},{status:409}),
    new Response('<html>proxy error</html>',{status:502}),new Response('<html>login</html>'))
  await http.session()
  await assert.rejects(http.post('/drafts/1/publish',{}),{status:409,message:/复核稿已变化/})
  for(const status of [502,200]){
    await assert.rejects(http.get('/works'),error=>{
      assert.equal(error.status,status)
      assert.match(error.message,/服务|响应/)
      assert.doesNotMatch(error.message,/html/i)
      return true
    })
  }
})

test('中断保持 AbortError，断网明确提示且不重试',async()=>{
  let count=0
  const http=createHttp(async()=>{
    count++
    if(count===1)throw new DOMException('已取消','AbortError')
    throw new TypeError('Failed to fetch')
  })
  await assert.rejects(http.session(),{name:'AbortError'})
  await assert.rejects(http.session(),/网络/)
  assert.equal(count,2)
})

test('旧会话的延迟响应和过期错误不能改变当前令牌',async()=>{
  let finishSession,finishGet
  const oldSession=new Promise(resolve=>{finishSession=resolve})
  const oldGet=new Promise(resolve=>{finishGet=resolve})
  const {http,sent}=exchange(oldSession,oldGet,signedIn(),new Response(null,{status:204}))
  const pending=[http.session(),http.get('/works')]
  assert.deepEqual(await http.session(),user)
  finishSession(anonymous())
  finishGet(Response.json({detail:'请先登录'},{status:401}))
  await Promise.all(pending.map(result=>assert.rejects(result,{name:'AbortError'})))
  await http.logout()
  assert.equal(new Headers(sent.at(-1).headers).get('X-CSRF-Token'),'signed')
})

test('请求取消后晚到的登录响应不能写入令牌',async()=>{
  const {http}=exchange(anonymous(),signedIn())
  await http.session()
  const controller=new AbortController()
  const pending=http.login('T01','pass',controller.signal)
  controller.abort()
  await assert.rejects(pending,{name:'AbortError'})
})

test('原样传递重复字段交由服务端检查，作业号和请求号分别编码',async()=>{
  const {http,sent}=exchange(signedIn(),Response.json({
    detail:'JSON 字段重复：$.packet.source',missing:[],duplicates:[]
  },{status:422}))
  const raw='{\n "source":"甲", "source":"乙", "n":9007199254740995\n}'
  await http.session()
  await assert.rejects(http.importPacket('W?1#',raw,'a"b'),{status:422,message:/字段重复/})
  const upload=sent[1]
  assert.equal(upload.url,'/api/works/W%3F1%23/imports')
  assert.equal(upload.method,'POST')
  assert.equal(new Headers(upload.headers).get('X-CSRF-Token'),'signed')
  assert.ok(upload.body.includes(raw))
  assert.equal(JSON.parse(upload.body).request_id,'a"b')
})

test('文档必须是单个 JSON 值，不能混入外层字段',async()=>{
  const {http,sent}=exchange(signedIn())
  await http.session()
  await assert.rejects(http.importPacket('W','{},"request_id":"other"','input'),/JSON/)
  assert.equal(sent.length,1)
})

test('会话缺少身份信息时禁止沿用旧身份或令牌',async()=>{
  const {http,sent}=exchange(signedIn(),Response.json({...user,role:undefined,csrf_token:'other'}))
  await http.session()
  await assert.rejects(http.session(),/会话/)
  await assert.rejects(http.post('/runs',{}),{status:401})
  assert.equal(sent.length,2)
})
