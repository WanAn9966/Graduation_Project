# 知序 · 基于 Agentic AI 的智能学情分析

教师可以从班级统计定位到一道错题，核对学生原答和评分依据，修订后发布个人反馈。学生可以查看自己的作答、错因和练习建议。

当前有三个独立入口。**T04 作业服务**通过 FastAPI 访问 PostgreSQL，提供会话、作业查询、作答导入、快照持久化及工作区恢复。**Python 判分内核**可从清单和原答计算真实结果。**四页交互原型 v0.3** 使用 Vue 3、ECharts、Lucide 和 Vite。默认打开 32 人模拟班，右上角可切换原始 3 人样例。每人 3 道题、4 个评分项。两个班级分别保留本次修改。分析轨迹使用预设结果回放。原型仍使用前端模拟数据，尚未与 Python 内核、数据库、真实身份和模型服务连接。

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

## 启动作业服务

在仓库根目录用 PowerShell 配置上面的虚拟环境。需要 Docker 引擎和 PostgreSQL 16 镜像。开发库仅监听本机，以下示例使用 55432 端口。本地 API 已支持教师导入。线上部署、后台分析、Agent 和正式发布仍待接入。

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
- 服务器内部用 [load_snapshot](backend/app/services/snapshots.py) 从已冻结的输入回读，复用评分内核核算。HTTP 导入只保存输入，本阶段不启动后台分析、不创建复核稿或发布报告。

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
