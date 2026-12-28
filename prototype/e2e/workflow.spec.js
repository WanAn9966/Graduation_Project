import assert from 'node:assert/strict'
import {mkdir} from 'node:fs/promises'
import {join} from 'node:path'
import test from 'node:test'
import {chromium} from 'playwright'
import config from '../playwright.config.js'

const mine='/api/me/reports/W01'
const editPath=/^\/api\/drafts\/[^/]+\/items$/
const confirmPath=/^\/api\/drafts\/[^/]+\/confirmations$/
const publishPath=/^\/api\/drafts\/[^/]+\/publish$/
const workDrafts='/api/works/W01/drafts'
const teacherOnly='仅供复核的更正记录：核对列式过程'
const revised={
  score:'1',
  public_basis:'列式和除数正确，最后计算有误，给过程分。',
  advice:'请先将三个数相加，再将总和除以 3。',
  reason:teacherOnly
}
const button=(root,name)=>root.getByRole('button',{name,exact:typeof name==='string'})
const editor=page=>page.getByRole('dialog',{name:'修改复核结果'})
const fields=dialog=>({
  score:dialog.getByLabel(/^复核得分/),
  public_basis:dialog.getByLabel(/^公开评分依据/),
  advice:dialog.getByLabel(/^给学生的评语/),
  reason:dialog.getByLabel(/^修改理由/)
})

async function login(page,user){
  await page.goto(config.origin)
  await page.getByLabel('账号').fill(user)
  await page.getByLabel('密码').fill(config.password)
  await button(page,'登录').click()
  await button(page,'退出登录 '+user).waitFor()
}

async function clickResponse(page,control,method,path,status){
  const [response]=await Promise.all([
    page.waitForResponse(r=>{
      const pathname=new URL(r.url()).pathname
      return r.request().method()===method&&(typeof path==='string'?pathname===path:path.test(pathname))
    }),
    control.click()
  ])
  assert.equal(response.status(),status,`${method} ${response.url()}`)
  return response
}

async function manage(page){
  await button(page.getByRole('banner'),'作业管理').click()
  const dialog=page.getByRole('dialog',{name:'作业管理'})
  if(await dialog.getByLabel('选择作业').inputValue()!=='W01')
    await dialog.getByLabel('选择作业').selectOption('W01')
  return dialog
}

async function chooseItem(page){
  const matrix=page.getByRole('group',{name:'按学生和题目查看复核状态'})
  await button(matrix,/^S02 Q1 (已确认|待复核)$/).click()
  await page.getByRole('complementary',{name:'评分与反馈'}).waitFor()
}

async function openEdit(page,changes){
  await button(page,'修改结果').click()
  const dialog=editor(page)
  await dialog.getByText(/S02 · Q1/).waitFor()
  const controls=fields(dialog)
  for(const [name,value] of Object.entries(changes))await controls[name].fill(value)
  return dialog
}

async function expectRelease(page,version,total){
  await page.getByText(new RegExp('第 '+version+' 版 · 已答')).waitFor()
  assert.equal(await page.locator('.student-score strong').textContent(),total)
  const response=await page.request.get(mine)
  assert.equal(response.status(),200)
  const report=await response.json()
  assert.equal(report.release_no,version)
  assert.equal(report.report.earned,total)
  assert.doesNotMatch(JSON.stringify(report),/仅供复核的更正记录|S01|S03|B01|B03|U01|U03|"(?:standard|trace|candidate|by_student|reason)"/)
  return report
}

const pendingTab=page=>button(page,/^待复核 \d+$/)
async function pendingCount(page){
  return Number((await pendingTab(page).innerText()).match(/\d+$/)[0])
}

async function confirmItem(page){
  const before=await pendingCount(page)
  const control=button(page,/^确认(?:此项|并查看下一项)$/)
  const response=await clickResponse(page,control,'POST',confirmPath,200)
  const body=response.request().postDataJSON()
  assert.equal(body.scope,'single')
  assert.equal(body.items.length,1)
  await button(page,'待复核 '+(before-1)).waitFor()
  return body.items[0]
}

async function confirmDialog(page,trigger,name,kind,path,status){
  await trigger.click()
  const dialog=page.getByRole('dialog',{name})
  if(kind==='all'){
    await dialog.getByText('预览本稿个人反馈',{exact:true}).click()
    await dialog.getByRole('combobox',{name:/选择学生/}).selectOption('S02')
    assert.match(await dialog.innerText(),/个人总分 6 \/ 10 分/)
    assert.match(await dialog.innerText(),/给过程分/)
    assert.doesNotMatch(await dialog.innerText(),/仅供复核的更正记录/)
  }
  const response=await clickResponse(page,button(dialog,kind==='publish'?'确认发布':name),'POST',path,status)
  await dialog.waitFor({state:'hidden'})
  return response
}

test('T12 草稿冲突、整稿发布和本人补练', {
  timeout:config.testTimeout
},async()=>{
  assert.ok(config.origin && config.password,'配置 ZHIXU_E2E_ORIGIN 和 ZHIXU_E2E_PASSWORD，使用已首发的隔离库')
  const browser=await chromium.launch(config.launch)
  const sessions=[]
  try{
    for(const label of ['teacher','stale-teacher','student']){
      const context=await browser.newContext({baseURL:config.origin,...config.context})
      context.setDefaultTimeout(config.actionTimeout)
      sessions.push({context,label,page:await context.newPage()})
    }
    const [teacher,stale,student]=sessions.map(session=>session.page)
    const studentTraffic=[]
    student.on('request',request=>{
      const {pathname}=new URL(request.url())
      if(pathname.startsWith('/api/'))studentTraffic.push([request.method(),pathname])
    })

    await Promise.all([login(teacher,'T01'),login(stale,'T01'),login(student,'U02')])
    if(config.traceDir){
      await mkdir(config.traceDir,{recursive:true})
      for(const session of sessions){
        await session.context.tracing.start({screenshots:true,snapshots:true,sources:true})
        session.tracing=true
      }
    }

    const actor=await student.request.get('/api/session')
    assert.equal(actor.status(),200)
    const {user_id,role,student_code}=await actor.json()
    assert.deepEqual({user_id,role,student_code},{user_id:'U02',role:'student',student_code:'S02'})
    const initial=await expectRelease(student,1,'5')
    const classPath='/api/works/W01/published'
    const classBefore=await (await teacher.request.get(classPath)).json()
    assert.deepEqual([classBefore.release_no,classBefore.published_at,classBefore.report.earned],
      [initial.release_no,initial.published_at,'18'])

    const work=await manage(teacher)
    const draftResponse=await clickResponse(teacher,button(work,'创建更正稿'),'POST',workDrafts,201)
    const {draft_id}=await draftResponse.json()
    await button(work,'查看复核稿').click()
    await chooseItem(teacher)

    await stale.reload()
    const staleWork=await manage(stale)
    await button(staleWork,'查看复核稿').click()
    await chooseItem(stale)
    const second=await openEdit(stale,revised)
    const first=await openEdit(teacher,{
      public_basis:'列式正确，可以核对中间步骤。',
      advice:'请复算最后一步。',
      reason:'核对初判过程'
    })
    const firstSave=await clickResponse(teacher,button(first,'保存修订'),'PATCH',editPath,200)
    await first.waitFor({state:'hidden'})
    await stale.route('**/api/works/W01/workspace*',route=>
      route.fulfill({status:503,json:{detail:'模拟刷新中断'}}),{times:1})
    const conflict=await clickResponse(stale,button(second,'保存修订'),'PATCH',editPath,409)
    assert.equal(conflict.request().postDataJSON().expected_rev,firstSave.request().postDataJSON().expected_rev)
    await button(second,'重新加载复核稿').waitFor()
    for(const [name,control] of Object.entries(fields(second)))assert.equal(await control.inputValue(),revised[name])
    await button(second,'重新加载复核稿').click()
    await second.getByText('复核稿已更新').waitFor()
    await second.getByText('列式正确，可以核对中间步骤。').waitFor()
    for(const [name,control] of Object.entries(fields(second)))assert.equal(await control.inputValue(),revised[name])
    assert.ok(await button(second,'保存修订').isDisabled())
    await button(second,'按最新版重新核对').click()
    for(const [name,control] of Object.entries(fields(second)))assert.equal(await control.inputValue(),revised[name])
    const saved=await clickResponse(stale,button(second,'保存修订'),'PATCH',editPath,200)
    assert.equal(new URL(saved.url()).pathname,`/api/drafts/${draft_id}/items`)
    const {request_id,...change}=saved.request().postDataJSON()
    assert.notEqual(request_id,conflict.request().postDataJSON().request_id)
    assert.deepEqual(change,{
      ...revised,sub_id:'B02',point_id:'Q1',expected_rev:(await firstSave.json()).rev
    })
    await second.waitFor({state:'hidden'})
    await stale.getByText('1 / 2 分',{exact:true}).waitFor()

    await student.reload()
    assert.deepEqual(await expectRelease(student,1,'5'),initial)

    assert.deepEqual(await confirmItem(stale),{sub_id:'B02',point_id:'Q1'})
    const batch=await confirmDialog(stale,button(stale,/^批量确认全班 \d+ 项$/),'批量确认','batch',confirmPath,200)
    const batchBody=batch.request().postDataJSON()
    assert.equal(batchBody.scope,'batch')
    assert.ok(batchBody.items.length>0)
    assert.ok(!batchBody.items.some(item=>item.sub_id==='B02'&&item.point_id==='Q1'))

    await pendingTab(stale).click()
    const remaining=await pendingCount(stale)
    for(let count=0;count<remaining;count++)await confirmItem(stale)
    const all=await confirmDialog(stale,button(stale,'确认整稿'),'确认整稿','all',confirmPath,200)
    assert.equal(all.request().postDataJSON().scope,'all')
    await student.reload()
    assert.deepEqual(await expectRelease(student,1,'5'),initial)
    const publication=await confirmDialog(stale,button(stale,'发布反馈'),'发布学习反馈','publish',publishPath,201)
    assert.equal((await publication.json()).release_no,2)

    await student.reload()
    const published=await expectRelease(student,2,'6')
    const classAfter=await (await teacher.request.get(classPath)).json()
    assert.deepEqual([classAfter.release_no,classAfter.published_at,classAfter.report.earned],
      [published.release_no,published.published_at,'19'])
    const q1=published.items.find(item=>item.point_id==='Q1')
    assert.deepEqual([q1.score,q1.public_basis,q1.advice],['1',revised.public_basis,revised.advice])
    await button(student,'Q1 1 / 2 分').click()
    await student.getByText(revised.public_basis,{exact:true}).waitFor()
    await student.getByText(revised.advice,{exact:true}).waitFor()
    assert.doesNotMatch(await student.locator('main').innerText(),/仅供复核的更正记录|参考答案/)

    const practice=student.getByLabel(/^再试一次/)
    for(const trial of [
      {answer:'0',correct:false,text:'再想一想，检查计算后重试。'},
      {answer:'5',correct:true,text:'回答正确。'}
    ]){
      await practice.fill(trial.answer)
      const checked=await clickResponse(student,button(student,'核对答案'),'POST',mine+'/practice',200)
      assert.deepEqual(checked.request().postDataJSON(),{answer:trial.answer,point_id:'Q1',release_no:2})
      assert.deepEqual(await checked.json(),{correct:trial.correct})
      await student.getByRole('status').filter({hasText:trial.text}).waitFor()
    }
    assert.deepEqual(await expectRelease(student,2,'6'),published)
    assert.deepEqual(await (await teacher.request.get(classPath)).json(),classAfter)
    for(const path of ['/api/works/W01/published','/api/works/W01/published/submissions/B01']){
      assert.equal((await student.request.get(path)).status(),403,path)
    }
    assert.equal((await student.request.get(mine+'?sub_id=B01')).status(),422)
    const allowed=new Set(['GET /api/session','POST /api/session','GET /api/works','GET '+mine,'POST '+mine+'/practice'])
    assert.ok(studentTraffic.some(parts=>parts.join(' ')==='GET '+mine))
    for(const parts of studentTraffic)assert.ok(allowed.has(parts.join(' ')),parts.join(' '))
  }finally{
    try{
      for(const session of sessions)
        if(session.tracing)await session.context.tracing.stop({path:join(config.traceDir,session.label+'.zip')})
    }finally{
      await browser.close()
    }
  }
})
