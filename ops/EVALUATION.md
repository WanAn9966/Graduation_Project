# T14 模拟教师标注与盲评

T14 使用仓库里的三人描述统计样例 M01。R 组运行现有规则，G 组在相同规则初判上运行离线 Agent 回放。模拟数据用于检验评测流程。教学工作台、学情看板、正式复核和学生反馈仍走现有入口。此阶段通过独立 API 完成评测。

## 准备

在宿主机的仓库根目录执行以下命令。安装 `backend/requirements-dev.lock` 内的依赖，并将 `ZHIXU_DATABASE_URL` 指向宿主可连接的独立 PostgreSQL。首次准备账号和 W01 时启用模拟评阅人 T03。对已有模拟库可改用已启用且与 T01 同班的独立教师。

```powershell
$evalAccounts = Join-Path $env:LOCALAPPDATA "zhixu-evaluation-$([guid]::NewGuid())/credentials.json"
New-Item -ItemType Directory -Path (Split-Path -Parent $evalAccounts) | Out-Null
python -m ops.bootstrap --accounts $evalAccounts --evaluation-reviewer
python -m ops.blind_review --operator T01 --reviewer T03
```

记录返回的 `snap_id`。在同一数据库上启动 API，另开一个设置了相同 `ZHIXU_DATABASE_URL` 的终端运行 `python -m backend.app.worker`。本节评测准备命令通过宿主仓库读取固定合成答卷。T13 容器镜像遵循原部署方式。 [独立部署](DEPLOY.md)

```powershell
$env:ZHIXU_ACCOUNTS_FILE = $evalAccounts
$env:ZHIXU_ORIGIN = 'http://127.0.0.1:8000'
$env:ZHIXU_SESSION_SECRET = [Convert]::ToHexString([Security.Cryptography.RandomNumberGenerator]::GetBytes(32))
python -m uvicorn backend.app.main:create_app --factory --host 127.0.0.1 --port 8000
```

以下路径均在 `/api` 下。T01 与 T03 各自登录，所有 POST 带各自会话的 `Origin` 和 `X-CSRF-Token`，使用独立的 `request_id`。网络中断后原请求可用同一个请求号原样重试。

| 步骤 | 账号 | 请求与记录 |
| --- | --- | --- |
| 读原始作答 | T03 | `GET /snapshots/{snap_id}/references`。返回已答项、原答和细则。 |
| 冻结标注 | T03 | `POST /snapshots/{snap_id}/references`，正文包含 `request_id` 和完整 `items`。每项含 `sub_id`、`point_id`、十进制字符串 `score` 及 `evidence`。可核对依据填 `{"status":"supported","basis":"列式正确，最后一步计算有误。"}`，无法确定时填 `{"status":"undetermined"}`。 |
| 启动两组 | T01 | `POST /snapshots/{snap_id}/experiment-pairs`，正文含 `request_id`、`pair_id`。同快照两组入队，由 worker 执行。 |
| 建立盲评批次 | T01 | `POST /snapshots/{snap_id}/evaluations`，正文含 `request_id`、`pair_ids`。两组均已成功才能创建。将返回的 `batch_id` 交给 T03。 |
| 评阅原候选 | T03 | `GET /evaluations/{batch_id}/items` 取盲号及候选。每个有候选的盲号向 `POST /evaluations/{batch_id}/ratings` 提交 `request_id`、`token`、`evidence_ok`、`cause_ok`、`advice_ok`。三项独立填写布尔值。 |
| 封存候选评阅 | T03 | `POST /evaluations/{batch_id}/ratings/seal`，正文含 `request_id`。遗漏项保留未审状态。 |
| 编辑实验稿 | T03 | 再次读取 `GET /evaluations/{batch_id}/items`。所有已答项均可看，包括无候选项。向 `POST /evaluations/{batch_id}/edits` 提交 `request_id`、`token`、`expected_rev`、`reason` 和需改字段。字段沿用复核契约 `score`、`public_basis`、`diagnosis`、`advice`。旧修订用当前结果重新核对后提交。 |
| 封存与核对 | T03、T01 | T03 用 `POST /evaluations/{batch_id}/seal` 提交 `request_id`。T01 此后用 `GET /evaluations/{batch_id}/results` 对照双组分数、冻结依据、盲号顺序、原候选三项评阅和更改日志。 |

运行中创建批次会返回 409。等待 worker 完成后可用原请求号重试。配对失败时查隔离库的 worker 日志和运行状态，排除故障后使用新配对号重新启动。已有批次占用的配对不能重复建批。导出中，`candidate` 为空代表无候选，只有存在候选但 `rating` 为空才代表未审。`false` 是评阅人明确提交的否定。

盲评阶段内，读条目只给随机盲号、作答、细则、候选及本人的判断。进入编辑阶段后给实验稿评分和修订所需字段。展示内容可能令熟悉样例的人推测组别，正式实验还需独立评阅人和获准的留出数据。实验标注、运行、实验稿和审计记录由快照与配对号关联，正式稿发布指针由原教学流程维护。

004 降级到 003 会删除冻结标注、候选评阅和盲号映射。需要恢复原评测时使用降级前的数据库备份。重建评测时生成新快照并重新标注。正式和实验运行及稿件仍由原表保存。

## 重跑验收

```powershell
python -m pytest backend/tests/test_references.py backend/tests/test_experiment_runs.py backend/tests/test_evaluation.py backend/tests/test_migration.py -q
```

## 2026-12-28 模拟验收记录

使用临时 PostgreSQL 16、FastAPI 及正常领取任务的 worker。两个 R/G 配对用于验证跨批次权限。10 位子 Agent 分批参与方案讨论、实现与独立复核。

| 验收点 | 实测结果 |
| --- | --- |
| 独立标注 | 原答入口只返回 9 个已答项及细则。操作员和其他账号读不到独立标注。 |
| 冻结完整性 | 漏标返回 422，冻结前启动分析返回 409。相同请求重放返回原收据，替换分数或依据返回 409。直接更新冻结记录被数据库拒绝。 |
| 同输入对照 | 两组处理同一快照，各写 12 条初判，逐点分数和评分依据一致。R 有 1 个原候选，G 有 2 个。 |
| 盲评和记录 | 评阅阶段展示 3 个候选。相同作答在两组有不同盲号，提交相反的三项判断后各保存一条记录。跨批次盲号、第三位教师和学生均被拒绝。 |
| 编辑与封存 | 评阅先封存，再开放 18 个已答盲号。一次候选建议编辑及一次无候选项编辑各留一条日志。旧修订与封存后编辑均返回 409。原候选和原评阅保留。 |
| 分组与发布隔离 | 评阅响应无分组、运行号和证据内部标识。操作员只在最终封存后取得映射。实验稿没有改变正式作业指针。从导入到学生反馈的既有正式路径在 Chrome 通过。 |
| 迁移回归 | 004 升降级检查保留正式指针和既有运行。随 003 审计保留的已用实验编辑请求号仍会被拒绝复用。 |

后端全套 736 项通过，最后一次 T14 专项与迁移复测 56 项通过，前端单测 62 项通过，正式构建与 Chrome 首发回归通过。真实外部模型调用为 0。本记录验证模拟链路和结构性盲化，真实教师、获准留出数据及 A12 指标留待后续。
