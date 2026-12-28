# 知序 · 基于 Agentic AI 的智能学情分析

教师可以从班级统计定位到一道错题，核对学生原答和评分依据，修订后发布个人反馈。学生可以查看自己的作答、错因和练习建议。

**T12 正式工作区**使用 Vue 3、FastAPI 和 PostgreSQL。教师登录后可导入、试批、分析、从看板下钻、修订评分、预览、确认与发布。学生以本人账号查看当前发布版，失分或未答项可在线核对补练。Python 判分内核也可独立运行。

[离线四页演示](output/preview/index.html) 使用 32 人模拟班或 3 人样例，可切换模拟身份、演练改分和发布。正式版和演示版分别构建。

![教师工作台](output/preview/home.png)

## 运行判分内核

在仓库根目录用 PowerShell 执行以下命令。已验证 Python 3.13。开发依赖锁定在项目虚拟环境内，判分和复算不需要联网、数据库或模型。

```powershell
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r backend/requirements-dev.lock
.\.venv\Scripts\python.exe -m pytest backend/tests -m "not postgres" -q
$sample = "docs/superpowers/specs/examples/descriptive-statistics"
.\.venv\Scripts\python.exe -X utf8 -m backend.app --manifest "$sample/manifest.json" --answers "$sample/answers.json" --independent
```

`--independent` 表示调用方已核实清单独立于作答来源。随附两份合成文件演练这一分支。默认不加此选项时仅做包内核对。来源不独立或完整性标志不全时，`unsubmitted` 为 null。缺失已知记录、重复、归属冲突或数值非法时，整批拒绝，退出码 2，标准错误给出位置，标准输出不产生部分报告。

- [导入与校验](backend/app/domain/imports.py) 解析 mock-1，数值使用普通十进制字符串，禁止重复字段。0 表示已答，未答显式传 blank。
- [确定性判分](backend/app/domain/scoring.py) 只按标准值判分。[统计与核验](backend/app/domain/report.py) 区分分数、分母、覆盖与未答。测试预期文件不参与业务计算。
- [M01 实际运行结果](output/verification/M01-initial-report.json) 包含 12 条初判及两级统计。按提交号 B01–B03 定位个人，再用 students 映射学生代号。rate 是保留一位小数的百分比字符串，分母为零时为 null。输出仅供本地教师侧核验，不能直接用作学生 API。

## 独立部署与恢复

[T13 部署手册](ops/DEPLOY.md)包括 Compose 空卷引导、同一发布版重启、封闭网络启动和异库恢复。[A01–A09 验收矩阵与记录](ops/ACCEPTANCE.md)列出复现命令及实测结果。

[T14 模拟评测手册](ops/EVALUATION.md)包括教师独立标注、冻结、离线双组盲评及封存核对。

## 启动作业服务

在仓库根目录用 PowerShell 配置上面的虚拟环境。需要 Docker 引擎和 PostgreSQL 16 镜像。开发库仅监听本机，以下示例使用 55432 端口。本地演练使用合成数据。授权前模型保持关闭或使用受限离线回放。

### 构建教师工作区

使用 Node.js 22 和仓库中的锁文件，在启动 API 前执行以下命令。

```powershell
npm.cmd --prefix prototype ci
npm.cmd --prefix prototype run build:server
```

该命令生成 `prototype/dist`。API 启动时检测到该目录下的 `index.html` 后，在同一地址提供页面和接口。首次构建前已启动服务时，请重启 API。

### 第一次初始化

使用自己的私有配置管理数据库口令和签名密钥。以下命令在当前终端生成独立随机值，**只在第一次建库时执行**。在关闭终端前用本机凭据管理工具妥善保存这些值。已有卷应使用原数据库口令，重新生成环境变量不会更改库内口令。

```powershell
$py = ".\.venv\Scripts\python.exe"
$env:ZHIXU_PG_ADMIN_PASSWORD = & $py -c "import secrets; print(secrets.token_urlsafe(36))"
$env:ZHIXU_DB_PASSWORD = & $py -c "import secrets; print(secrets.token_urlsafe(36))"
$env:ZHIXU_SESSION_SECRET = & $py -c "import secrets; print(secrets.token_urlsafe(36))"
```

### 连接及运行

新终端启动前恢复上面的三个私有值。使用 URL 安全的数据库口令，或对连接串中的特殊字符进行 URL 编码。以下角色 `zhixu` 在空卷初始化时创建，无超级用户权限。

```powershell
$py = ".\.venv\Scripts\python.exe"
$env:ZHIXU_ORIGIN = "http://127.0.0.1:8000"
$env:ZHIXU_ACCOUNTS_FILE = Join-Path $HOME "zhixu-local.credentials.json"
$env:ZHIXU_DB_PORT = "55432"
$env:ZHIXU_DATABASE_URL = "postgresql+psycopg://zhixu:$($env:ZHIXU_DB_PASSWORD)@127.0.0.1:$($env:ZHIXU_DB_PORT)/zhixu_local"
docker compose up -d --wait db
& $py -m alembic -c backend/alembic.ini upgrade head
# 仅在第一次使用空成员库时执行下一行。逐个输入演示账号的私有口令。
& $py -m backend.app.bootstrap
$env:ZHIXU_IMPORTS_FILE = (Resolve-Path -LiteralPath "backend/demo-imports.json").Path
& $py -m uvicorn backend.app.main:create_app --factory --host 127.0.0.1 --port 8000
```

- 预置 T01 为 C01 的 W01 教师，T02 为另一班教师，U01–U03 为学生。文件仅存 Argon2id 哈希，保持私有。初始化不覆盖已有凭据或成员，不创建作答。学生和 T02 在初始库查不到 W01。
- [本地接口说明](http://127.0.0.1:8000/docs)只提供接口规格。登录使用同一个支持 Cookie 的客户端，先 GET `/api/session`，匿名时以 401 返回预登录 Cookie 和 `csrf_token`。POST 同一路径并提交 JSON 字段 `user_id`、`password`。所有写请求携带与配置完全一致的 `Origin` 及 `X-CSRF-Token`，登录后使用返回的新令牌。
- 登录后 GET `/api/works` 查看作业清单，GET `/api/works/W01` 查看一份作业的基本信息。无权查看的对象返回 404。DELETE `/api/session` 注销该账号的全部会话，返回 204。切换账号先退出。默认一小时有效，线上只允许 HTTPS，本机回环地址可用 HTTP。
- 用 `docker compose stop db` 停止本地数据库并保留数据卷。不要用开发库练习回退迁移。

### 用浏览器完成一次分析

在另一个终端使用同一数据库的私有 `ZHIXU_DATABASE_URL`，从仓库根目录启动一个后台进程 `.\.venv\Scripts\python.exe -m backend.app.worker`。打开[教师工作区](http://127.0.0.1:8000/)，使用初始化时为 T01 设置的口令登录。

1. 打开「作业管理」，选择 W01，导入[三人模拟作答包](docs/superpowers/specs/examples/descriptive-statistics/answers.json)。上传文件须为原始作答 JSON。服务端根据作业选择独立清单，重复字段和缺项会返回错误。
2. 选择 S02 的 Q1 并点「试批此项」。结果为 0/2，试批不保存。选择「仅规则」或在演示快照上选择「离线模拟回放」，再点「开始全班分析」。排队中可检查后台进程是否启动。
3. 分析完成后查看初判或创建复核稿。M01 班级总分为 18/30，已答得分率为 18/22。在看板点击分数筛选名单，点击矩阵单元格回到该生该项原答。点「分析轨迹」查看实际决策、取证次数和停止原因。
4. 导入新快照后可通过作业管理打开旧稿或发布来源。重新运行生成的初判可单独查看。替换首发前的草稿需核对原稿，新建更正稿沿用发布来源。导入、运行和建稿遇到响应丢失时用「重试上次操作」复用原请求号。
5. 未配置展示姓名时，页面显示学生代号。教师明细由 `GET /api/snapshots/{snap_id}/review-inputs` 按快照顺序返回。学生入口只查本人已发布的数据。

本地热更新使用 `npm.cmd --prefix prototype run dev:app`。将 API 的 `ZHIXU_ORIGIN` 设置为浏览器实际打开的 Vite 地址，`/api` 由 Vite 代理至 `127.0.0.1:8000`。离线演示沿用 `npm.cmd --prefix prototype run build` 和 `npm.cmd --prefix prototype run dev`。

## 导入作答与恢复工作区

服务端通过 `ZHIXU_IMPORTS_FILE` 指向私有的作业配置文件。仓库内 [示例配置](backend/demo-imports.json) 仅登记 W01，清单文件路径相对该配置解析，`dataset=demo`，用两份合成文件模拟独立核对。T04 只接收 demo 或 dev，禁止把演示清单标成 dev。不设置配置时仍能登录和读取历史，但不能新导入。修改配置后重启 API 生效。

以下 PowerShell 7 示例在新终端运行。先按上节完成一次空库预置并启动 API。在同一终端再次发送同一请求可验证重试。

```powershell
$origin = "http://127.0.0.1:8000"
$auth = Invoke-RestMethod "$origin/api/session" -SessionVariable browser -SkipHttpErrorCheck
$headers = @{ Origin = $origin; "X-CSRF-Token" = $auth.csrf_token }
$cred = Get-Credential -UserName "T01" -Message "请输入预置教师的本地口令"
$login = @{ user_id = $cred.UserName; password = $cred.GetNetworkCredential().Password } | ConvertTo-Json
$me = Invoke-RestMethod "$origin/api/session" -WebSession $browser -Method Post -Headers $headers -ContentType "application/json" -Body $login
Remove-Variable login,cred
$headers["X-CSRF-Token"] = $me.csrf_token
$work = "$origin/api/works/W01"
$packet = Get-Content -LiteralPath "docs/superpowers/specs/examples/descriptive-statistics/answers.json" -Raw -Encoding utf8 | ConvertFrom-Json
$body = @{ request_id = [guid]::NewGuid().ToString(); packet = $packet } | ConvertTo-Json -Depth 10
$saved = Invoke-RestMethod "$work/imports" -WebSession $browser -Method Post -Headers $headers -ContentType "application/json; charset=utf-8" -Body $body
$saved
Invoke-RestMethod "$work/workspace" -WebSession $browser
Invoke-RestMethod "$work/workspace?snap_id=$($saved.snap_id)" -WebSession $browser
```

- `POST /api/works/{work_id}/imports` 接收 UTF-8 JSON，只有 `request_id` 和 `packet` 两个顶层字段。请求号 1–128 个非空白字符，packet 是完整的 mock-1 作答对象。不要上传清单、权限、分数或学生账号绑定。示例命令只适用于已知无重复键的样本，实际上传须保留原始 JSON 字段以便服务端检测重键。
- 成功返回 201 和字符串 `snap_id`。M01 为 3 人、3 题、4 个评分点、12 条作答，其中 9 条已答、3 条未答。无效输入返回 422，写入失败整批回滚。请求号、登录者、作业和规范内容都相同则返回原结果；对象字段、提交和评分点排列顺序不影响去重。数值原文或过程改变必须换请求号，同号改包返回 409。新请求不会改写旧快照。
- `GET /api/works/{work_id}/workspace` 仅任课教师可读，返回作业信息、导入与改分能力、最新成功导入的非实验快照计数。首次导入前 snapshot 为 null。可传 snap_id 查询原版本，越班、其他作业或不可见快照返回 404。工作区不返回原答、标准答案、他人的账号或模型记录。
- 服务器内部用 [load_snapshot](backend/app/services/snapshots.py) 从已冻结的输入回读，复用评分内核核算。导入只保存输入，教师需要另行发起全批分析。

## 试批、调度与追溯

先按上节执行 `alembic upgrade head`，再启动 API。已运行过 001 的开发库可依次升级到 003，无需重新初始化账号。002 增加 `analysis_run` 和 `mark`，保留作答和历史快照。请勿对业务库降级，回退 002 会删除初判、运行和对应的启动收据。

在另一个终端恢复同一数据库的私有 `ZHIXU_DATABASE_URL`，从仓库根目录启动单个[后台进程](backend/app/worker.py)。它不需要教师口令、签名密钥或导入配置。默认持续轮询，空队列每秒检查一次。添加 `--once` 可完成一次恢复检查并最多处理一项后退出。

```powershell
.\.venv\Scripts\python.exe -m backend.app.worker
```

以下示例在前面已登录并获得 `$saved` 的 PowerShell 7 终端运行。可先单独试批陈屿对应的 B02 第 1 题，再启动整份快照。试批结果可能含原答，请只在获授权的教师环境查看。

```powershell
$post = @{ WebSession = $browser; Method = "Post"; Headers = $headers; ContentType = "application/json" }
$trial = @{ items = @(@{ sub_id = "B02"; point_id = "Q1" }) } | ConvertTo-Json -Depth 4
Invoke-RestMethod "$origin/api/snapshots/$($saved.snap_id)/preview" @post -Body $trial

$runBody = @{
    request_id = [guid]::NewGuid().ToString()
    snap_id = $saved.snap_id
    purpose = "official"
    strategy = "rule_only"
    mode = "off"
} | ConvertTo-Json
$receipt = Invoke-RestMethod "$origin/api/runs" @post -Body $runBody
$runUrl = "$origin/api/runs/$($receipt.run_id)"
for ($i = 0; $i -lt 30; $i++) {
    $run = Invoke-RestMethod $runUrl -WebSession $browser
    $run | Select-Object run_id, snap_id, state, step, done, total, error
    if ($run.state -in "succeeded", "failed") { break }
    Start-Sleep -Seconds 1
}
$run.progress_log
if ($run.state -eq "succeeded") {
    $run.marks | Select-Object sub_id, point_id, status, score, max_score, basis, outcome
    $run.report.by_concept
}
```

| 接口或场景 | 执行规则 |
| --- | --- |
| `POST /api/snapshots/{s}/preview` | 只读。按提交号和评分点选取非空、不重复的作答集合。不会生成运行号、保存初判或影响正式统计。 |
| `POST /api/runs` | 返回 202 和字符串编号。demo/dev 支持 official、rule_only、off。仅 demo 另支持 official、assisted、replay。相同操作者原号原参返回最初的 queued 收据，当前进度以查询接口为准。同号异参返回 409，主动重跑换新号。 |
| `GET /api/runs/{r}` | 状态从 queued 进入 running，终态为 succeeded 或 failed。返回计划、版本、步骤日志、时间及失败原因。只有成功时才返回逐项依据、停止原因和按提交号、知识点汇总的报告。 |
| `GET /api/works/{w}/workspace` | `latest_run` 是所选快照最近一次正式运行的摘要，暂无运行时为 null。可传 `snap_id` 查旧快照。重跑不覆盖历史初判。 |
| 排队超过 30 秒 | 上面的查询示例停止轮询，任务依然有效。检查进程和数据库连接，继续查询原编号。 |
| 进程异常退出 | 原进程不能换连接续写。重新启动进程后，持锁者先将中断任务标为 failed，再处理下一项。核实原因后用新请求号重跑。 |

## 规则诊断与证据工具

运行上一节的整批分析后，教师可以在 `GET /api/runs/{r}` 的 `marks` 中逐点查看初判、候选和停止原因。复用上一节的 `$run` 查看两条失分作答。

```powershell
$run.marks | Where-Object outcome -ne "skip" | Select-Object sub_id, point_id, score, outcome, @{ Name="stop"; Expression={ $_.trace.stop } }
$review = $run.marks | Where-Object outcome -eq "rule"
$review.candidate | ConvertTo-Json -Depth 6
$review.trace.events | Format-Table
```

| M01 模拟输入 | 结果与证据 | 教师需要核对什么 |
| --- | --- | --- |
| B02/Q1 写下 `(2+4+9)÷3=4` | 0/2，`rule_hit`。题干、三个操作数、除数和作答右端相符，左式复算为 5。提供 `calculation_mismatch` 候选与原文定位 | 是否采纳“计算结果不符”的说明与复算建议 |
| B01/Q2 写下“把三个数相加再除以 3” | 0/2，`model_off`。未命中列式规则，转人工 | 核对完整语境。仅提到均值步骤不能断定采用了均值 |
| 7 个满分项、3 个未答项 | `full_mark` 或 `blank`，跳过诊断 | 未答计零，不计入已答分母 |

**计分与建议分开。** 原表仍是 18/30，已答 18/22，K2 为 83.3%。程序在诊断前后分别核对分数、判分依据和汇总。候选仅供教师复核，不改分、不发布。缺少过程时记 `no_process`，证据核验不通过记 `candidate_rejected`。未经核验的内容不写入候选列。

**规则范围。** [模拟规则包](backend/app/policies/numeric-v1.json) 与 [列式核对](backend/app/agent/rules.py) 当前只覆盖三数算术平均数的完整规范列式。题目及提交可改编号。数字按十进制精确复算，单个数值文本超过 128 字符时不作列式推断。学生输入不作为代码执行。新运行在入队时冻结规则包、摘要和清单版本。服务端无法读取规则包时新请求返回 503，已入队运行继续使用冻结内容。仅规则运行的冻结诊断配置失效时失分项转人工，快照或数值完整性错误仍使整批失败。

**受限工具。** [单点契约](backend/app/agent/contracts.py) 由服务端绑定作业、快照、运行、提交和评分点。引文只取该点过程中的唯一连续原文，按 Unicode 码点记录左闭右开区间。[方法比对](backend/app/agent/tools.py) 只允许请求比对或放弃。禁止传入其他对象、分数和工具地址。每点最多实际比对一次，无匹配或歧义也消耗该次额度。工具只返回命中的方法与步骤，不直接产生错因。在 `rule_only/off` 下，模型与方法工具调用均为零。方法工具的行为可用本地测试独立复现。

```powershell
.\.venv\Scripts\python.exe -m pytest backend/tests/test_agent_contracts.py backend/tests/test_rules.py backend/tests/test_tools.py -q
```

**升级。** 先执行 `alembic upgrade head`，迁移至 003。部署时同时更新 API 和 worker，并保留规则包。T05 的 `full-v1` 旧任务仍按旧计划处理，历史初判不回填候选。需要新诊断时，用新的请求号对原快照运行 `full-v2`。T07 的离线辅助运行使用 `full-v3`，保留规则模式的既有请求和初判。003 新增复核稿、明细、操作事件和个人报告表。降级会删除复核数据，仅在隔离测试库演练。

## 两轮决策与独立核验

先完成上方 M01 导入并启动 worker。使用同一个已登录教师终端，为同一快照另起一次模拟回放。只在本机运行，网关使用固定的模拟响应。无需模型密钥。

```powershell
$replayBody = @{
    request_id = [guid]::NewGuid().ToString()
    snap_id = $saved.snap_id
    purpose = "official"
    strategy = "assisted"
    mode = "replay"
} | ConvertTo-Json
$ticket = Invoke-RestMethod "$origin/api/runs" @post -Body $replayBody
for ($i = 0; $i -lt 30; $i++) {
    $replay = Invoke-RestMethod "$origin/api/runs/$($ticket.run_id)" -WebSession $browser
    if ($replay.state -in "succeeded", "failed") { break }
    Start-Sleep -Seconds 1
}
$replay | Select-Object run_id, state, mode, error
$point = $replay.marks | Where-Object { $_.sub_id -eq "B01" -and $_.point_id -eq "Q2" }
$point.trace.events | Format-Table seq, actor, action, status, evidence_ref
$point.candidate | ConvertTo-Json -Depth 6
```

**怎样复现不同决定**　保留 M01 的题干和数值 5，只改变 B01/Q2 的 `process`，每次用新请求号重新导入、对新快照发起回放。服务器按完整题干、目标、作答原文和过程选择[本地脚本](backend/app/policies/statistics-replay-v1.json)。没有匹配脚本时不猜测模型响应。客户端不能上传脚本，`dev`、`eval` 均不可请求回放。

| 模拟原答过程 | 模拟请求 / 工具次数 | 结果 |
| --- | --- | --- |
| 把三个数相加再除以 3 | 2 / 1 | 工具找到 K1，独立核验通过，生成待教师确认的均值与中位数混用候选 |
| 我没有用“把三个数相加再除以 3”，最后猜了 5。 | 2 / 1 | 工具仍找到 K1，二轮撤回，记 `model_withdrew` |
| 我猜答案是 5。 | 1 / 0 | 首轮放弃，记 `model_deferred` |
| 有人说把三个数相加再除以 3，我最后猜了 5。 | 2 / 1 | 回放仍提议归因，程序拦截，记 `context_conflict` |

[控制器](backend/app/agent/controller.py) 在规则不足且材料获准时才开放取证或放弃。工具报告事实，观测与假设冲突时不发二轮。只有获得支持才允许提议或撤回。[核验器](backend/app/agent/verify.py) 检查实际比对记录、原句唯一位置、题干、原答、方法、全文语境和建议。当前只允许两种获准均值步骤表达与三数中位数题型，题目标准值和学生结果必须能分别复算为中位数和均值。证据不充分转人工。

**追溯与边界**　每点最多两次模拟请求、一次工具比对，整批最多 60 次请求。每次、每点及整批诊断限时分别为 12、25、180 秒。每次请求前后和工具前重新核权。发生超时或单点授权撤回时保分转人工，失去进程锁或任课权限时禁止整批写回。历史查询只核对冻结证据和已保存事件，不重发请求。轨迹中的 `model_calls` 统计模拟尝试，`live_calls` 为 0。所有示例保持原题 0/2 和全班 18/30。

**故障复查**　如果冻结计划缺少必要的版本或输入摘要，worker 将本次运行标为 `failed/snapshot_invalid`，回滚全部初判，继续处理队列。运行详情遇到无法核对的计划会返回 409。先核对快照及计划来源，用新请求号重新发起。已完成的回放按原计划读取，排队中的回放在执行前再核对当前权限。

**证据边界**　数字引文不可截断带分组空白、上标、比率或指数的数值。例如过程中的“除以 3 000”不能只引到“3”。筛查在副本上规范化全角字符和不可见格式字符，结合本批提交号和学生代号识别明显的身份信息。原文和引文位置保留。该检查仅针对获准的本地模拟材料，真实调用仍须完成授权和脱敏审核。

**复验 29 组用例**　测试逐例重建作答及方法资料，把模拟响应交给网关，实际执行规则、工具与独立核验。预期值仅用于末端断言。回放可验证控制流程，不能证明真实模型具备自主取证能力。

```powershell
.\.venv\Scripts\python.exe -m pytest backend/tests/test_agent.py -v
.\.venv\Scripts\python.exe -m pytest backend/tests/test_replay_runs.py -q
```

## 自动化验证

```powershell
.\.venv\Scripts\python.exe -m pytest backend/tests -q
```

完整套件单独创建临时 PostgreSQL 16 容器，端口随机且仅绑定回环地址。先核对库名，再验证迁移、复合外键、停用、撤权、跨班同号、导入冲突、并发重试、故障回滚及工作区恢复。测试结束自动清理。显式选择 `-m "not postgres"` 只验证不依赖数据库的部分。

## 体验四页原型

下载并解压仓库，双击打开 [output/preview/index.html](output/preview/index.html)。该文件已内嵌脚本和样式，可以单独复制到本地离线打开。刷新页面会恢复初始数据。

| 页面 | 可以尝试的操作 | 预览 |
| --- | --- | --- |
| 教师工作台 | 按姓名、学号、错因或题号查找原答。通过成绩册看个人反馈，点进度格进入复核 | [桌面](output/preview/home.png) · [手机](output/preview/mobile-home.png) |
| 学情看板 | 按分数和知识点筛选，点姓名看个人与班级对照，点分数回看对应原答 | [桌面](output/preview/board.png) · [手机](output/preview/mobile-board.png) |
| 作答复核 | 用上下键切换作答，核对原答和初评分，修订分数、依据、错因与建议 | [桌面](output/preview/review.png) · [手机](output/preview/mobile-review.png) |
| 学生反馈 | 点题号查看本人已发布的批注与补练。第 2 题可拖动数轴对比平均数与中位数 | [桌面](output/preview/student.png) · [手机](output/preview/mobile-student.png) |

## 演示一次教师改分

1. 右上角选择「3 人样例」。在工作台选择陈屿（S02）的第 1 题，点「复核此项」。
2. 点「修改结果」，选择「采用示例 · 列式正确给 1 分」。在[变更预览](output/preview/adjust.png)核对个人得分从 5 变为 6、班级总分从 18 变为 19，保存修订。
3. 切换到学生视角。此时 S02 仍能看到第 1 版的 5 分，教师的内部修改理由不会显示在反馈中。
4. 返回教师视角，确认剩余项，依次点「确认整稿」和「发布反馈」。在学生视角切换到 S02，个人得分更新为 6 分。

两套样例默认第 1 版已发布，第 2 版在审。右上角头像可切换演示身份，也可选择「从首次复核开始」体验发布前的空状态。此操作只清空当前模拟班的修改。

| 模拟班 | 初始总分 | 已答评分项 | 已答得分率 | 第 2 版待复核 |
|---|---|---|---|---|
| 32 人 | 236 / 320 | 124 / 128 | 236 / 309，76.4% | 8 项 |
| 3 人 | 18 / 30 | 9 / 12 | 18 / 22，81.8% | 2 项 |

32 人班沿用原 3 人的作答，补充 29 份虚构作答。初始草稿假定已确认 120 项，剩余 8 项有解题过程。切换到首次复核后，94 项满分与 4 项未答可批量确认，30 项已答失分需逐条确认。工作台的字体模拟手写效果，内容按提交文本排版。

在复核页直接选分或输入评语会暂存待修改内容。选择「核对并保存修订」填写内部理由，改分还需更新公开依据，确认整稿和发布前会检查未保存的修改。

**统计口径**　未答项在作业中计零分，计算已答得分率时排除。某知识点全部未答时显示「证据不足」。

## T08 模型网关故障演练

在仓库根目录执行 `python -m ops.live_probe --simulate`。探针用 M01 合成材料检查两轮决策、超时、撤回、非法动作和熔断。预期输出为 7 个场景、8 次模拟调用、`live_calls=0`。可通过执行记录核对提示版本、工具观测和调用预算。模型故障时保留程序初判，交教师复核。

`runs` 记录四次独立演练的预算与实际模拟传输次数，依次为 1、2、2、3。前三次分别演练超时、候选通过核验和主动撤回。第四次在内存中从 M01 第 2 题生成四个不同的同类评分点，前三项连续收到非法动作，第四项触发熔断并直接转人工。每项最多请求两次，重新绑定同一运行的同一项也受此限制。

当前仅提供本地模拟传输。D05 授权待定，默认执行或传入 `--live` 均拒绝出站并返回退出码 2。A11 真实调用待验。

## T09 教师复核

沿用上方 M01 三人样例的登录会话，在 W01 的正式运行成功后执行。示例为新稿的第一次修改，教师只改建议。

```powershell
$create = @{ request_id = [guid]::NewGuid().ToString(); run_id = $receipt.run_id } | ConvertTo-Json
$draft = Invoke-RestMethod "$origin/api/works/W01/drafts" @post -Body $create
$draftUrl = "$origin/api/drafts/$($draft.draft_id)"
$edit = @{
    request_id = [guid]::NewGuid().ToString()
    expected_rev = $draft.rev
    reason = "补充计算步骤"
    advice = "先核对三个数的和。"
} | ConvertTo-Json
Invoke-RestMethod "$draftUrl/items/B02/Q1" -Method Patch -WebSession $browser -Headers $headers -ContentType "application/json" -Body $edit
Invoke-RestMethod "$draftUrl/checks" -WebSession $browser
```

重新登录后，`GET /api/works/W01/workspace` 在选定快照有活跃稿时返回 `active_draft` 摘要。用 `GET /api/works/W01/drafts/active` 恢复明细。用 `POST /api/drafts/{draft_id}/confirmations` 做单项、批量或整稿确认，成功响应的 `blockers` 列出该次确认后仍待处理的评分项。每次新操作使用新的请求号，重试同一操作沿用原请求号和原请求体。遇到 409 时重新读取当前稿，核对他人修改后再提交。

对已答失分项，教师可提交 `diagnosis="unknown"` 明确标记无法归因，重开后通过 `diagnosis_unknown` 读取。旧稿可从已有修订事件恢复这一决定。仅获改分权限的教师可改分，须同时填写公开依据和内部理由。实际改分后，响应的 `impact` 按修改前、修改后列出该项分数、学生总分、班级总分和知识点得分。改分或改建议后，本项和整稿需要重新确认。

## T10 报告发布与教师更正

使用数据库版本 003。沿用上方教师会话，补齐失分和未答项的公开依据及建议，完成逐项确认后，再确认整稿。教师核对班级和个人预览后单独发布。

| 操作 | 请求 | 成功结果 |
|---|---|---|
| 教师检查 | `GET /api/drafts/{draft_id}/checks` | `can_publish` 和阻塞项 |
| 教师发布 | `POST /api/drafts/{draft_id}/publish` | 201，返回 `draft_id`、修订号、`release_no` 和发布时间等 |
| 教师查看班报 | `GET /api/works/W01/published` | 当前发布号和班级统计。工作区的 `current_release` 提供版本摘要 |
| 教师核对个人反馈 | `GET /api/works/W01/published/submissions/B02` | 与本人看到的内容一致。包含路径特殊字符的提交号可用 `/api/works/W01/published/submissions?sub_id=...` |
| 学生查询 | `GET /api/me/reports/W01` | 由登录账号、班级、学号和当前发布快照定位，返回本人的逐题反馈与统计。无可见报告时返回 404 |

已确认整稿后，在 PowerShell 7 的教师终端执行。发生断线时，使用同一个 `$publishBody` 重试最后一条命令。

```powershell
$checks = Invoke-RestMethod "$draftUrl/checks" -WebSession $browser
if (-not $checks.can_publish) { throw "请先核对复核稿和确认状态" }
$publishBody = @{
    request_id = [guid]::NewGuid().ToString()
    expected_rev = $checks.rev
} | ConvertTo-Json
$release = Invoke-RestMethod "$draftUrl/publish" @post -Body $publishBody
```

更正时向 `POST /api/works/W01/drafts` 提交新请求号和 `base_draft_id`，取值为当前发布收据的 `draft_id`。更正稿继承原快照、运行、有效分数、评语和曾改分标记。逐项及整稿确认重新开始。发布成功前学生继续查看上一版。若收到 409，重新获取工作区核对当前稿、修订号和发布号。

发布事务同时保存班报、全部个人报告、操作事件、收据和版本指针。失败时整笔回滚。相同稿件和修订号重复发布返回原发布号，迟到请求不能切回旧版。个人反馈按公开字段生成，包含本人原答、评分依据和已确认的建议。教师内部理由、诊断候选、标准答案字段和模型日志仅供内部处理。

运行 `python -m pytest backend/tests/test_publish.py backend/tests/test_publish_races.py backend/tests/test_report_access.py backend/tests/test_corrections.py -q`，使用独立 PostgreSQL 测试容器复现故障回滚、并发重试、跨班隔离和更正。四页原型继续使用本地模拟数据。

## T12 复核、发布与学生补练

1. 教师在「作业复核」选择一项并点击「修改结果」。获改分授权的教师可修改分数，并填写新的公开评分依据。填写给学生的评语和内部修改理由后保存。遇到 409，先在弹窗里重读并核对当前修订，再提交保留的输入。网络断线导致结果不明时，使用弹窗中的重试复用原请求。
2. 逐项确认，未修改的普通满分项和未答项可批量确认。整稿确认前可按学生预览该稿的公开反馈。发布是单独的操作，班报和个人反馈一起生效。
3. 学生以本人账号进入「学习反馈」。已发布反馈按评分点切换。对失分和未答项，可输入数值核对练习，结果仅提示是否正确。补练不改变发布版或分数。只有明确授权模板的模拟题才显示均值和中位数数轴。较早导入的模拟快照仍可正常查看和补练，需用带模板的清单重新导入才会出现数轴。

### 运行 T12 浏览器验收

使用一个独立的新测试库，按上文启动、导入 M01、发起分析并建稿。用教师页面补齐公开评语和确认后首发，保持 B02 为 5/10、班级为 18/30。验收从第 1 版开始，测试结束库中保留第 2 版。再次执行时新建隔离夹具。请为该隔离库的 T01 和 U02 设置同一个专用测试口令。

```powershell
$env:ZHIXU_E2E_ORIGIN = "http://127.0.0.1:8000"
$env:CHROME_PATH = "C:/Program Files/Google/Chrome/Application/chrome.exe"
npm.cmd --prefix prototype run test:e2e
```

运行前通过本地环境设置 `ZHIXU_E2E_PASSWORD`。使用已安装的 Playwright Chromium 时可省略 `CHROME_PATH`。单元测试和两类构建见下文。

## 原型开发与验证

已在 Node.js 22.20 环境下验证。进入仓库根目录后执行以下命令。

```bash
cd prototype
npm ci
npm test
npm run dev
```

打开终端输出的本地地址。运行 `npm run build` 可重新生成 `output/preview/index.html`，已有截图保持不变。

- [界面源码](prototype/) 包含四个页面、图表和交互样式。
- [评分与复核逻辑](prototype/model.js) 负责得分统计、教师修订、确认和发布。
- [模拟班构建](prototype/classroom.js)、[队列与发布字段](prototype/workflow.js)和[看板统计](prototype/board-model.js)各自有单元测试。
- [模拟数据](docs/superpowers/specs/examples/descriptive-statistics/) 包含作业清单、模拟作答及手算预期。源码会直接引用这些文件，请保留目录结构。

原型在浏览器内保存本次操作。角色切换仅用于演示，离线文件含全部模拟作答。请勿在此版本中录入真实学生信息。
