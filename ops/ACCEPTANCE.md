# T13 验收矩阵

在仓库根目录执行。使用装有后端依赖的私有 Python 虚拟环境和本机 Docker。pytest 自建一次性 PostgreSQL 16，退出后清理容器。合并选择器可让 A01–A08 共用一次测试会话。输出中的用例名和临时目录中的 JUnit XML 用于逐组记录结果。

```powershell
$py = (Resolve-Path -LiteralPath '.venv/Scripts/python.exe').Path
$verify = [ordered]@{
    A01 = @(
        'tests/test_snapshot.py::test_empty_workspace_and_unordered_import'
        'tests/test_snapshot.py::test_incomplete_or_replaced_answers_leave_no_rows'
        'tests/test_snapshot.py::test_reject_duplicate_json_keys_before_decoding'
        'tests/test_import.py::test_inconsistent_keys_and_rules[missing_rule]'
        'tests/test_import_transactions.py::test_rollback_and_retry_after_storage_failure'
        'tests/test_scoring.py::test_hand_calculation_is_the_oracle_not_an_input'
    )
    A02 = @(
        'tests/test_run_api.py::test_preview_scores_only_selected_answers_without_writes'
        'tests/test_run_api.py::test_request_id_conflicts_across_commands_and_changed_parameters'
        'tests/test_runs.py::test_queue_replay_projection_and_frozen_results'
        'tests/test_runs.py::test_numeric_original_does_not_turn_zero_into_blank'
    )
    A03 = @(
        'tests/test_scoring.py::test_hand_calculation_is_the_oracle_not_an_input'
        'tests/test_scoring.py::test_omitting_a_wrong_answer_changes_coverage_not_total'
        'tests/test_scoring.py::test_no_evidence_is_not_zero'
    )
    A04 = @(
        'tests/test_agent.py'
        'tests/test_diagnosis.py::test_rule_and_manual_preserve_scores_and_only_save_verified_evidence'
        'tests/test_replay_runs.py::test_replay_preserves_all_marks_and_history_never_calls_gateway'
    )
    A05 = @(
        'tests/test_replay_runs.py::test_review_timeout_leaves_a_complete_batch_for_the_teacher'
        'tests/test_runs.py::test_invalid_results_leave_no_marks'
        'tests/test_live_probe.py::test_local_simulation_reports_verified_replay_and_no_raw_material'
    )
    A06 = @(
        'tests/test_drafts.py::test_partial_credit_recomputes_both_reports_and_preserves_initial_mark'
        'tests/test_drafts.py::test_advice_edit_invalidates_item_and_whole_draft_only'
        'tests/test_drafts.py::test_two_connections_editing_same_revision_only_one_commits'
        'tests/test_publish.py::test_publication_requires_confirmation_and_current_revision'
    )
    A07 = @(
        'tests/test_access.py'
        'tests/test_session.py'
        'tests/test_report_access.py'
        'tests/test_drafts.py::test_student_and_other_teacher_cannot_review_or_create'
        'tests/test_drafts.py::test_teacher_without_adjustment_grant_can_only_edit_feedback'
        'tests/test_drafts.py::test_adjustment_replay_after_grant_revocation'
        'tests/test_review_inputs.py::test_review_inputs_require_current_teacher_and_visible_dataset'
    )
    A08 = @(
        'tests/test_draft_edges.py::test_recover_draft_without_knowing_id_and_inspect_original_before_change'
        'tests/test_publish.py::test_atomic_release_rollback_lost_response_and_late_retry'
        'tests/test_publish.py::test_failure_at_postgres_commit_returns_no_success_receipt'
        'tests/test_publish_races.py::test_concurrent_publications_share_one_version_and_event'
    )
}
$nodes = @($verify.Values | ForEach-Object { $_ } | Select-Object -Unique)
$paths = @($nodes | ForEach-Object { "backend/$_" })
$report = Join-Path ([IO.Path]::GetTempPath()) ("zhixu-t13-{0}.xml" -f [guid]::NewGuid())
& $py -B -m pytest -p no:cacheprovider -v "--junitxml=$report" @paths
if ($LASTEXITCODE -ne 0) { throw "pytest 退出码 $LASTEXITCODE，报告路径 $report" }
$report
```

只复验一项时，把 `$nodes` 的赋值换成 `$nodes = $verify.A03` 之类的对应项。记录对应选择器通过、失败和跳过的用例数。另运行后端全套 `python -B -m pytest backend/tests -q`、前端全套 `npm.cmd --prefix prototype test`，以及 `npm.cmd --prefix prototype run build:server` 和 `npm.cmd --prefix prototype run build`。

| 编号 | 通过条件 | 需保存的证据 |
| --- | --- | --- |
| A01 | 独立清单核对为 3 人、3 题、4 点、12 条。Q3 的两个评分点各 3 分。缺整题、缺整人、重复或缺规则均拒绝。 | 导入收据、清单的逐项满分字段、错误位置和拒绝后数据库行数。保留模拟故障后整批回滚及重试结果。 |
| A02 | 试批只读。原号原参复用收据，异参冲突，换号重跑逐项同分。S01/Q1 的 5.0 得满分，0 仍计已答。 | 试批前后运行、成绩行数，以及两次正式运行号、原号重试收据、逐项分和已答分母。 |
| A03 | 原表 K1 为 80.0%，S03 无证据。K2 少答后 10/12→10/10，覆盖 5/6→4/6。全班 K1 未答时无比例。 | 内核断言和正式看板三个快照的分母、覆盖及「证据不足」截图。统计变体可用独立夹具。 |
| A04 | 方法匹配保留候选，不匹配转人工，无过程零调用，跨人引文和工具请求被拦截，逐项分数不变。 | 29 组用例中重点保存 G01、G04、G06、G08、G09、G16、G17。记录决策、工具执行、停止码、得分和外部调用数。 |
| A05 | 模拟超时后保留 12 条原判，S01/Q2 转人工。越界或合计错误使运行失败，无成绩、报告或复核稿。 | 超时与越界的运行状态、停止码和行数。对越界失败的运行号额外发建稿请求，记录 `POST /api/works/W01/drafts` 返回 409。 |
| A06 | S02 改后为 6/10，班级为 19/30，K1 为 90.0%。只改建议分数不变。两种编辑均撤销本项和整稿确认，旧修订发布返回 409。 | 修改前后分数、确认状态及重新确认后的发布收据。用 T12 浏览器验收补录旧页修订、重读及输入保留。 |
| A07 | 匿名、学生、非任课教师和无改分授权账号的越权操作被拒绝，状态不变。学生仅查看本人已发布内容，响应不含内部字段。 | 记录管理员停用旧会话、同班非任课教师、跨班同代号、越权读取与写入的状态码，以及公开投影字段。 |
| A08 | 已保存修订重开可查，重复发布仅一版。提交中断后保留原版，原号重试后班报和个人反馈同时切换。 | 保存提交前中断、提交后响应丢失、原号重试和延迟重试的版本及行数对照。T12 浏览器验收补录发布前后视图。 |
| A09 | 从独立空库关模型运行，独立部署可启动，重启和异库恢复后仍可重新登录并查到原发布版本。 | 记录冷启动、同卷重启和异库恢复的结果。 |

A04、A05 的模拟使用本地回放或本地故障注入。另可运行 `python -m ops.live_probe --simulate`，观察 7 个场景、8 次模拟传输和 `live_calls=0`。按 [README 的 T12 浏览器验收](../README.md#运行-t12-浏览器验收) 配置隔离库和凭据，测试从第 1 版开始并将夹具更正至第 2 版。

## 2026-12-28 实测

33 个去重选择器覆盖 A01–A08，共 99 项。追加健康检查、空库引导及异库归档共 4 项，合计 103 项通过。教师与学生的两段 Chrome 端到端流程实际执行并通过。运行条件见 [部署手册](DEPLOY.md)。

| 编号 | 结果 | 锁定的验收证据 |
| --- | --- | --- |
| A01 | 通过 | 部署中的浏览器导入缺一整题、缺一整人和重复评分项的作答包，三次均返回 422，无快照。正式首发快照 1 为 3 人、3 题、4 点、12 条。清单 Q3 为 3+3，缺规则在隔离测试中被拒。 |
| A02 | 通过 | 只读试批、同请求重放、异参 409 及不同请求号重算逐项一致通过。5.0 得满分，0 仍计已答，正式运行 1 按原始清单锁定。 |
| A03 | 通过 | 正式看板单独复测快照 2、3、4。原表 K1 为 8/10（80.0%），S03 显示证据不足。少答后 K2 从 10/12（83.3%）到 10/10（100.0%），覆盖从 5/6 到 4/6。全班 K1 均未答时为 0/6 点且不显示百分比。 |
| A04 | 通过 | 本地 29 组 Agent 用例通过。匹配可提候选，不匹配、无过程、跨人请求按规则保留初判并中止相关取证。主部署使用仅规则。 |
| A05 | 通过 | 离线模拟探针 7 个场景、8 次模拟传输、真实模型 0 次。二轮超时仍有 12 条初判并转人工。越界故障不留初判，直接建稿返回 409。 |
| A06 | 通过 | 浏览器实测旧修订 409、重读 503 后表单原值保留。教师核对新版再补分，S02 由 5 到 6、班级由 18 到 19，K1 为 90.0%。只改建议与旧修订发布失败由实有后端用例复核。 |
| A07 | 通过 | 同班、跨班、会话停用及权限限制用例通过。正式浏览器的 U02 只请求本人已发布报告和补练，无内部理由、他人记录或参考答案字段。普通补练只返回正误。 |
| A08 | 通过 | 独立 PostgreSQL 的提交失败、重复发布、并发、丢失响应与重试用例通过。部署中学生未发布时返回 404，整稿确认后学生仍见第 1 版。单独发布后班报及本人反馈同为第 2 版和同一发布时间。 |
| A09 | 通过 | 从独立空卷初始化后完成规则模式首发和更正。重启同卷与恢复空卷后重新登录，仍读到第 2 版与同一发布时间。离线环境从独立运行目录使用预置镜像启动，无外网默认路由。 |

### A09 恢复取证

- 源环境空卷初始有 5 个模拟账号，快照、初判及个人报告均 0 条。镜像准备完成后，初始化并启动耗时 13.20 秒。API 和 worker 使用同一镜像，容器执行 UID 均为 10001，数据库不发布宿主机端口。
- 首发使用快照 1、运行 1，正式模式 `official / rule_only / off`。班级 18/30，S02 5/10。更正至第 2 版后为 19/30 与 6/10。两级报告发布时间均为 2026-12-28 07:59:28.413645 UTC。该运行仍可查完整 12 条程序初判，模型调用 0 次。
- 同一卷 down/up 后重新登录，版本、发布时间、快照、运行号和本人反馈一致，耗时 22.94 秒。备份与 SHA-256 元数据生成耗时 8.59 秒。
- 另一 Compose 项目使用新空卷和独立数据库口令及签名密钥。在同一台主机的独立运行目录用 `--no-build --pull never` 还原并启动，耗时 13.06 秒。API 和 worker 均无默认外网路由，未公开 API 端口。容器内验证正式页面 200，并以两个独立会话核对到同样的发布号、时间、班级分、个人分、原判及补练响应。
- 两个卷不同。恢复库共 6 份个人报告，第 1 版 3 份、S02 为 5，第 2 版 3 份、S02 为 6。恢复脚本拒绝源项目、运行中的目标服务、停机但非空的目标库。
- 桌面 1440 与手机 390、320 实走四页。核对原答、统计、复核与反馈，以及键盘、模拟触屏、换行和横溢。代码对比确认 T12 的 Vue、CSS、运行时与离线预览一致。

Impeccable 复核记录显示，移动端抽查的主要操作控件与输入区满足当前尺寸要求。桌面学生页沿用的作业下拉控件高度实测为 19 像素，低于项目的桌面目标。T13 部署补丁未调整界面尺寸。
