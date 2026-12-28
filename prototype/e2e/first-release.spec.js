import assert from 'node:assert/strict'
import {mkdir} from 'node:fs/promises'
import {join} from 'node:path'
import {fileURLToPath} from 'node:url'
import test from 'node:test'
import {chromium} from 'playwright'
import config from '../playwright.config.js'

const workPath='/api/works/W01'
const mine='/api/me/reports/W01'
const packet=fileURLToPath(new URL('../../docs/superpowers/specs/examples/descriptive-statistics/answers.json',import.meta.url))
const screenshotDir=process.env.ZHIXU_E2E_SCREENSHOT_DIR
const adviceByPoint={
  Q1:'先把三个数相加，再用总和除以 3。',
  Q2:'先把三个数从小到大排列，再取正中间的数。',
  Q3a:'把四个数相加，再用总和除以 4。',
  Q3b:'先排序，再把中间两个数相加并除以 2。'
}
const button=(root,name)=>root.getByRole('button',{name,exact:typeof name==='string'})
const needsFeedback=mark=>mark.status==='blank'||Number(mark.score)<Number(mark.max_score)
const itemKey=({sub_id,point_id})=>({sub_id,point_id})

async function login(page,user){
  await page.goto(config.origin)
  await page.getByLabel('账号').fill(user)
  await page.getByLabel('密码').fill(config.password)
  await button(page,'登录').click()
  await button(page,'退出登录 '+user).waitFor()
}

async function write(page,action,method,path,status){
  const [response]=await Promise.all([
    page.waitForResponse(r=>r.request().method()===method&&new URL(r.url()).pathname===path),
    action()
  ])
  assert.equal(response.status(),status,`${method} ${path}`)
  return response
}

async function read(page,path){
  const response=await page.request.get(path)
  assert.equal(response.status(),200,`GET ${path}`)
  return response.json()
}

async function chooseItem(page,mark){
  await button(page.getByRole('navigation',{name:'页面导航'}),'工作台').click()
  const matrix=page.getByRole('group',{name:'按学生和题目查看复核状态'})
  await button(matrix,`${mark.student_code} ${mark.point_id} 待复核`).click()
  return page.getByRole('complementary',{name:'评分与反馈'})
}

async function confirmDialog(page,trigger,title,submit,path,status,preview){
  await trigger.click()
  const dialog=page.getByRole('dialog',{name:title})
  if(preview){
    await dialog.getByText('班级 18 / 30 分',{exact:true}).waitFor()
    await dialog.getByText('预览本稿个人反馈',{exact:true}).click()
    await dialog.getByRole('combobox',{name:'选择学生'}).selectOption('S02')
    await dialog.getByText('个人总分 5 / 10 分',{exact:true}).waitFor()
    await dialog.getByText(adviceByPoint.Q3b,{exact:true}).waitFor()
  }
  const response=await write(page,()=>button(dialog,submit).click(),'POST',path,status)
  await dialog.waitFor({state:'hidden'})
  return response
}

async function screenshot(page,name){
  if(!screenshotDir)return
  await mkdir(screenshotDir,{recursive:true})
  await page.screenshot({path:join(screenshotDir,name+'.png')})
}

test('T13 从空库导入 M01、仅规则分析并首发反馈', {timeout:config.testTimeout},async t=>{
  assert.ok(config.origin&&config.password,'配置 ZHIXU_E2E_ORIGIN 和 ZHIXU_E2E_PASSWORD，使用已初始化的隔离空库')
  const browser=await chromium.launch(config.launch)
  try{
    const [teacher,student]=await Promise.all(['T01','U02'].map(async user=>{
      const context=await browser.newContext({baseURL:config.origin,...config.context})
      context.setDefaultTimeout(config.actionTimeout)
      const page=await context.newPage()
      await login(page,user)
      return page
    }))
    const initial=await read(teacher,workPath+'/workspace')
    assert.deepEqual([initial.snapshot,initial.latest_run],[null,null])
    assert.equal(Object.hasOwn(initial,'active_draft'),false)
    assert.equal(Object.hasOwn(initial,'current_release'),false)
    await student.getByRole('heading',{name:'暂无可访问的作业'}).waitFor()
    assert.equal((await student.request.get(mine)).status(),404)

    await button(teacher.getByRole('banner'),'作业管理').click()
    const manage=teacher.getByRole('dialog',{name:'作业管理'})
    const work=manage.getByLabel('选择作业')
    if(await work.inputValue()!=='W01')await work.selectOption('W01')
    await manage.getByRole('heading',{name:'尚未导入作答'}).waitFor()
    const imported=await write(teacher,async()=>{
      const [chooser]=await Promise.all([
        teacher.waitForEvent('filechooser'),button(manage,'导入作答包').click()
      ])
      await chooser.setFiles(packet)
    },'POST',workPath+'/imports',201)
    const {snap_id}=await imported.json()
    await manage.getByRole('heading',{name:'快照 '+snap_id}).waitFor()
    await manage.getByText('共 12 项作答，已答 9 项，未答 3 项',{exact:true}).waitFor()
    await manage.getByLabel('分析方式').selectOption({label:'仅规则'})
    const started=await write(teacher,()=>button(manage,'开始全班分析').click(),'POST','/api/runs',202)
    const {purpose,strategy,mode}=started.request().postDataJSON()
    assert.deepEqual([purpose,strategy,mode],['official','rule_only','off'])
    const {run_id}=await started.json()
    await manage.getByText(`运行 ${run_id} · 分析完成`,{exact:true}).waitFor({timeout:30_000})
    const runPath='/api/runs/'+run_id
    const run=await read(teacher,runPath)
    assert.deepEqual([run.snap_id,run.manifest_id,run.state,run.purpose,run.strategy,run.mode,run.plan.model_calls],
      [snap_id,'M01','succeeded','official','rule_only','off',0])
    assert.deepEqual([run.report.earned,run.report.max_score,run.marks.length],['18','30',12])
    for(const mark of run.marks){
      assert.deepEqual([mark.trace.model_calls,mark.trace.method_checks],[0,0],`${mark.sub_id} ${mark.point_id}`)
    }
    await screenshot(teacher,'first-release-rule-run')

    const created=await write(teacher,()=>button(manage,'创建复核稿').click(),'POST',workPath+'/drafts',201)
    const {draft_id}=await created.json()
    const draftPath='/api/drafts/'+draft_id
    const confirmPath=draftPath+'/confirmations'
    await button(manage,'查看复核稿').click()
    await manage.waitFor({state:'hidden'})
    const individual=run.marks.filter(needsFeedback)
    const missingAdvice=individual.filter(mark=>!mark.candidate?.advice)
    assert.equal(individual.length,5)
    assert.equal(missingAdvice.length,4)
    for(const mark of missingAdvice){
      const review=await chooseItem(teacher,mark)
      await review.getByText('尚无评语',{exact:true}).waitFor()
      await button(review,'修改结果').click()
      const editor=teacher.getByRole('dialog',{name:'修改复核结果'})
      const advice=adviceByPoint[mark.point_id]
      assert.ok(advice,`缺少 ${mark.point_id} 的练习建议`)
      await editor.getByLabel(/^给学生的评语/).fill(advice)
      await editor.getByLabel(/^修改理由/).fill('首发复核补充练习建议')
      const saved=await write(teacher,()=>button(editor,'保存修订').click(),'PATCH',draftPath+'/items',200)
      const change=saved.request().postDataJSON()
      assert.deepEqual(itemKey(change),itemKey(mark))
      assert.equal(change.advice,advice)
      assert.equal(Object.hasOwn(change,'score'),false)
      await editor.waitFor({state:'hidden'})
      await review.getByText(advice,{exact:true}).waitFor()
    }

    for(const [index,mark] of individual.entries()){
      const review=await chooseItem(teacher,mark)
      const accepted=await write(teacher,()=>button(review,/^确认(?:此项|并查看下一项)$/).click(),
        'POST',confirmPath,200)
      const {scope,items}=accepted.request().postDataJSON()
      assert.deepEqual([scope,items],['single',[itemKey(mark)]])
      await button(teacher,'待复核 '+(run.marks.length-index-1)).waitFor()
    }
    const ordinary=run.marks.filter(mark=>!needsFeedback(mark))
    const batch=await confirmDialog(teacher,button(teacher,'批量确认全班 7 项'),
      '批量确认','批量确认',confirmPath,200)
    const batchBody=batch.request().postDataJSON()
    assert.equal(batchBody.scope,'batch')
    assert.deepEqual(batchBody.items,ordinary.map(itemKey))
    await button(teacher,'待复核 0').waitFor()
    const confirmed=await confirmDialog(teacher,button(teacher,'确认整稿'),
      '确认整稿','确认整稿',confirmPath,200,true)
    assert.equal(confirmed.request().postDataJSON().scope,'all')
    assert.equal((await confirmed.json()).state,'confirmed')

    await student.reload()
    await student.getByRole('heading',{name:'反馈尚未发布'}).waitFor()
    assert.equal((await student.request.get(mine)).status(),404)
    await screenshot(student,'first-release-student-before')
    const published=await confirmDialog(teacher,button(teacher,'发布反馈'),
      '发布学习反馈','确认发布',draftPath+'/publish',201,true)
    const publication=await published.json()
    assert.deepEqual([publication.draft_id,publication.snap_id,publication.run_id,publication.release_no],
      [draft_id,snap_id,run_id,1])
    await teacher.getByText('第 1 版已发布',{exact:true}).waitFor()
    const classReport=await read(teacher,workPath+'/published')
    assert.deepEqual([classReport.release_no,classReport.published_at,classReport.report.earned,classReport.report.max_score],
      [1,publication.published_at,'18','30'])
    assert.deepEqual(await read(teacher,workPath+'/drafts/active'),{draft_id:null})
    assert.deepEqual(await read(teacher,runPath),run)
    await screenshot(teacher,'first-release-teacher-published')

    await student.reload()
    await student.getByText(/^第 1 版 · 已答/).waitFor()
    assert.match(await student.locator('.student-score').innerText(),/^5\s*\/\s*10 分$/)
    const report=await read(student,mine)
    assert.deepEqual([report.release_no,report.published_at,report.report.earned,report.report.max_score],
      [1,publication.published_at,'5','10'])
    await button(student,'Q3b 未答').click()
    await student.getByText(adviceByPoint.Q3b,{exact:true}).waitFor()
    await button(student,'Q1 0 / 2 分').click()
    await student.getByLabel(/^再试一次/).fill('5')
    const practice=await write(student,()=>button(student,'核对答案').click(),'POST',mine+'/practice',200)
    assert.deepEqual(practice.request().postDataJSON(),{point_id:'Q1',release_no:1,answer:'5'})
    assert.deepEqual(await practice.json(),{correct:true})
    await student.getByRole('status').filter({hasText:'回答正确。'}).waitFor()
    assert.deepEqual(await read(student,mine),report)
    await screenshot(student,'first-release-student-practice')
    t.diagnostic(`M01 快照 ${snap_id}，运行 ${run_id}，首发第 1 版，班级 18/30，S02 5/10，12 项模型及方法比对调用均为 0，补练 correct=true`)
  }finally{
    await browser.close()
  }
})
