# 知序部署与恢复

使用 PowerShell 7.4+ 和运行 Linux 容器的 Docker Engine（Windows 可用 Docker Desktop）。首次准备镜像需要联网。下文在仓库根目录的新 PowerShell 终端运行，避免继承本机开发时设置的 `ZHIXU_*` 变量。在同一终端完成各节，以复用项目名、路径和参数。部署练习使用独立空卷和 M01 合成作答，源库端口为 `18080`，恢复库端口为 `18081`。请先确认两个回环端口可用。

## 准备运行目录和镜像

运行目录建在当前 Windows 用户的本机资料目录下。Compose 配置和 PostgreSQL 初始化 SQL 保留原来的相对路径，私有配置和账号哈希放在 `private`。运行目录只需这两份部署文件和私有文件。备份和恢复时另从仓库调用运维脚本。

```powershell
$ErrorActionPreference = 'Stop'
$PSNativeCommandUseErrorActionPreference = $true
$repo = (Get-Location).ProviderPath
$runtimeRoot = Join-Path ([Environment]::GetFolderPath('LocalApplicationData')) 'Zhixu'
$sourceProject = 'zhixu-t13-source'
$targetProject = 'zhixu-t13-restore'
$composeName = 'compose.deploy.yaml'
# Compose 优先使用当前进程环境。为本次部署清除可能继承的同名设置。
$deploymentKeys = 'ZHIXU_PG_ADMIN_PASSWORD','ZHIXU_DB_PASSWORD','ZHIXU_SESSION_SECRET',
    'ZHIXU_HTTP_PORT','ZHIXU_ORIGIN','ZHIXU_ACCOUNTS_FILE','ZHIXU_IMAGE','ZHIXU_IMPORTS_FILE'
foreach ($key in $deploymentKeys) {
    [Environment]::SetEnvironmentVariable($key, $null, 'Process')
}
$env:ZHIXU_IMPORTS_FILE = '/app/backend/demo-imports.json'

function New-ZhixuRuntime($project, $port) {
    $existing = docker volume ls --quiet --filter "label=com.docker.compose.project=$project"
    $physical = docker volume ls --quiet --filter "name=^${project}_zhixu_pg$"
    if ($existing -or $physical) { throw "项目 $project 已有卷，请选用新的项目名。" }
    $run = Join-Path $runtimeRoot $project
    New-Item -ItemType Directory -Path $run | Out-Null
    New-Item -ItemType Directory -Path (Join-Path $run 'backend'), (Join-Path $run 'private') | Out-Null
    Copy-Item -LiteralPath (Join-Path $repo $composeName) -Destination $run
    Copy-Item -LiteralPath (Join-Path $repo 'backend/db-init.sql') -Destination (Join-Path $run 'backend')
    $settings = @(
        "ZHIXU_PG_ADMIN_PASSWORD=$([Convert]::ToHexString([Security.Cryptography.RandomNumberGenerator]::GetBytes(32)))"
        "ZHIXU_DB_PASSWORD=$([Convert]::ToHexString([Security.Cryptography.RandomNumberGenerator]::GetBytes(32)))"
        "ZHIXU_SESSION_SECRET=$([Convert]::ToHexString([Security.Cryptography.RandomNumberGenerator]::GetBytes(32)))"
        "ZHIXU_HTTP_PORT=$port"
        "ZHIXU_ORIGIN=http://127.0.0.1:$port"
        'ZHIXU_ACCOUNTS_FILE=./private/credentials.json'
        'ZHIXU_IMAGE=zhixu-app:t13'
    )
    [IO.File]::WriteAllLines((Join-Path $run 'private/deploy.env'), [string[]]$settings)
    return $run
}

$sourceRun = New-ZhixuRuntime $sourceProject 18080
$sourceFile = Join-Path $sourceRun $composeName
$sourceEnv = Join-Path $sourceRun 'private/deploy.env'
$source = @('compose', '--project-directory', $sourceRun, '--file', $sourceFile,
    '--project-name', $sourceProject, '--env-file', $sourceEnv)
$build = @('compose', '--project-directory', $repo, '--file', (Join-Path $repo $composeName),
    '--project-name', $sourceProject, '--env-file', $sourceEnv)
docker @build pull db
docker @build build --pull api
```

完成后，镜像保存在当前 Docker 引擎中。运行目录可在准备好同一应用镜像及 Compose 指定的 PostgreSQL 摘要镜像的引擎上使用。运行命令显式使用 `--no-build --pull never`，因此断网时仍可启动，镜像缺失时应回到准备阶段。`ZHIXU_IMPORTS_FILE` 指向镜像内置的合成清单配置，另开终端时重新设定该变量，并使用原项目名、运行目录和 `deploy.env`。数据库口令在创建空卷时生效，保留原配置供之后启动。私有目录限定为当前操作账号可访问，避免把配置内容、账号哈希和备份写入仓库或共享记录。

## 首次启动与规则分析

先等空卷数据库健康。用 `worker` 镜像运行一次引导，交互设置 `T01`、`T02` 和 `U01`–`U03` 的模拟账号口令。该命令运行迁移、创建模拟成员和 W01，并以容器内 UID/GID `10001:10001` 把 Argon2id 哈希写到私有目录。私有目录在这一步需要允许该容器用户写入。Linux 宿主机应给该 UID/GID 授权，生成的文件供同一 UID 读取。常驻 API 以只读方式挂载账号文件。

```powershell
docker @source up -d --wait --no-build --pull never db
$privateDir = (Join-Path $sourceRun 'private').Replace('\', '/')
docker @source run --rm --no-deps --pull never --volume "${privateDir}:/run/zhixu-bootstrap" `
    worker python -m ops.bootstrap --accounts /run/zhixu-bootstrap/credentials.json
docker @source up -d --wait --no-build --pull never api worker
docker @source ps
Invoke-RestMethod 'http://127.0.0.1:18080/api/health'
```

`db` 和 `api` 应显示健康，`worker` 应处于运行状态。健康接口应返回 `status=ready`。数据库走 Compose 网络，页面和 API 共用 `http://127.0.0.1:18080`。请使用这个准确地址登录。若改宿主端口，同时更新 `ZHIXU_HTTP_PORT` 和 `ZHIXU_ORIGIN`。

若账号引导在写出凭据文件后异常退出，先在这个隔离库核对成员是否已提交。已有成员时使用原凭据。仅当库内仍无成员且确认为本次失败留下的文件时，在私有目录内将它改名保管，再次执行引导。

1. 以 `T01` 打开工作区的「作业管理」，选 W01，通过「导入作答包」上传 [M01 模拟作答](../docs/superpowers/specs/examples/descriptive-statistics/answers.json)。清单在镜像里，上传作答包即可。
2. 选择「仅规则」，点「开始全班分析」。API 对应 `purpose=official`、`strategy=rule_only`、`mode=off`。这一模式的模型调用次数为零，部署无需设置模型密钥。等待 12 项处理完成，记录快照号与运行号。
3. 创建复核稿，补齐已答失分与未答项的公开依据和建议，确认评分项及整稿，预览后发布。按 M01 初判首发时，班级应为 `18/30`，以 `U02` 重新登录后应看到 S02 本人的第 1 版 `5/10`。
4. 切回 `T01`，沿已发布版本「创建更正稿」，在 S02 的 `Q1` 将 `0/2` 修订为 `1/2`，填写公开依据和内部理由。重新确认并发布后核对第 2 版，班级应为 `19/30`，S02 应为 `6/10`。教师和学生可使用彼此独立的浏览器会话。

### 从空库连续运行首发与更正浏览器验收

按前文初始化专用空库，给模拟 T01 和 U02 设置同一个测试口令。本节自动完成首次导入与发布。随后运行 T12 用例生成第 2 版。两个用例会写数据，每次重跑时使用新项目和空卷。

```powershell
npm.cmd --prefix prototype ci
$env:ZHIXU_E2E_ORIGIN = 'http://127.0.0.1:18080'
$env:CHROME_PATH = 'C:/Program Files/Google/Chrome/Application/chrome.exe'
node --test prototype/e2e/first-release.spec.js
npm.cmd --prefix prototype run test:e2e
```

先在当前进程设置 `ZHIXU_E2E_PASSWORD`。可设置 `ZHIXU_E2E_SCREENSHOT_DIR` 将首发截图保存到本机；使用 Playwright 管理的 Chromium 时可省略 `CHROME_PATH`。

## 重启同一环境

使用原运行目录、项目名、私有配置和账号文件。默认 `down` 会保留数据库命名卷。镜像准备好后，可以断开宿主机外部网络再执行重启。此时仍可在宿主机通过回环地址验收。

```powershell
docker @source down
docker @source up -d --wait --no-build --pull never db api worker
Invoke-RestMethod 'http://127.0.0.1:18080/api/health'
```

用 `T01` 和 `U02` 重新登录，核对重启前后的快照号、运行号、班报及本人发布号。重启直接使用已经迁移的数据库和现有账号文件。

### 封闭容器网络验收

如需同时隔离容器外部网络，用支持 `!reset` 的 Compose v2。以下覆盖把默认网络标为内部网络，同时移除 API 的宿主端口映射。先停止原网络下的服务，再合并配置启动。宿主机无法访问这组服务的 HTTP 端口，通过 `exec` 在 API 容器内检查页面和健康接口。

```powershell
$internalFile = Join-Path $sourceRun 'private/internal.yaml'
@'
services:
  api:
    ports: !reset []
networks:
  default:
    internal: true
'@ | Set-Content -LiteralPath $internalFile -Encoding utf8
$internal = $source + @('--file', $internalFile)
docker @source down
docker @internal up -d --wait --no-build --pull never db api worker
docker @internal exec -T api python -c "from urllib.request import urlopen; print(urlopen('http://127.0.0.1:8000/', timeout=5).status); print(urlopen('http://127.0.0.1:8000/api/health', timeout=5).read().decode())"
docker @internal down
docker @source up -d --wait --no-build --pull never db api worker
```

## 备份并恢复到另一空库

在源库第 2 版已经发布后执行。备份产出 PostgreSQL 自定义归档 `.dump` 和同名 `.dump.json` 元数据，恢复时需要两件文件。数据库归档含作答和发布记录。登录用的 `credentials.json` 单独保管，并为目标环境保留相同的账号哈希。

```powershell
$archive = Join-Path $sourceRun 'private/w01-release-2.dump'
& (Join-Path $repo 'ops/backup.ps1') -ProjectName $sourceProject -ArchivePath $archive `
    -ComposeFile $sourceFile -EnvFile $sourceEnv

$targetRun = New-ZhixuRuntime $targetProject 18081
$targetFile = Join-Path $targetRun $composeName
$targetEnv = Join-Path $targetRun 'private/deploy.env'
$target = @('compose', '--project-directory', $targetRun, '--file', $targetFile,
    '--project-name', $targetProject, '--env-file', $targetEnv)
Copy-Item -LiteralPath (Join-Path $sourceRun 'private/credentials.json') `
    -Destination (Join-Path $targetRun 'private/credentials.json')

docker @target up -d --wait --no-build --pull never db
& (Join-Path $repo 'ops/restore.ps1') -ProjectName $targetProject -SourceProject $sourceProject `
    -ArchivePath $archive -ComposeFile $targetFile -EnvFile $targetEnv
docker @target up -d --wait --no-build --pull never api worker
Invoke-RestMethod 'http://127.0.0.1:18081/api/health'
```

恢复使用由目标项目新建的空卷。只启动 `db`，由 SQL 创建 PostgreSQL 应用角色，再由归档恢复业务表和数据。归档已经包含迁移记录、成员和 W01，直接从上面的恢复命令进入启动步骤。脚本会核对校验值、源项目、目标卷归属和空库条件，并在单事务内导入。

在 `http://127.0.0.1:18081` 用新的浏览器会话登录。核对 `T01` 所见的 W01 快照号、运行号、班报与第 2 版发布号，再以 `U02` 核对本人第 2 版 `6/10`。用下列只读查询核对源库和目标库。W01 当前发布号应为 `2`，两次发布累计应有 `6` 份个人报告。

```powershell
$check = @'
SELECT a.work_id, d.snap_id, d.run_id, d.release_no,
       (SELECT count(*) FROM personal_report p JOIN draft r ON r.draft_id = p.draft_id
        WHERE r.work_id = a.work_id) AS report_count
FROM assignment a JOIN draft d ON d.draft_id = a.current_release_id
WHERE a.work_id = 'W01';
'@
docker @source exec -T db psql -U zhixu -d zhixu_local -v ON_ERROR_STOP=1 -c $check
docker @target exec -T db psql -U zhixu -d zhixu_local -v ON_ERROR_STOP=1 -c $check
```

## 本机开发

源码开发继续使用 [README 的本机启动和热更新说明](../README.md#启动作业服务)。开发方式用根目录 `compose.yaml` 启动数据库，并在宿主机运行 Python API、worker 和前端热更新。部署命令始终指定 `compose.deploy.yaml` 和各自的项目名，使两个部署卷与开发卷各自独立。
