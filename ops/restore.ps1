#requires -Version 7.0
[CmdletBinding()]
param(
    [Parameter(Mandatory)]
    [ValidatePattern('\A[a-z0-9][a-z0-9_-]*\z', Options = 'None')]
    [string]$ProjectName,

    [Parameter(Mandatory)]
    [string]$ArchivePath,

    [ValidatePattern('\A[a-z0-9][a-z0-9_-]*\z', Options = 'None')]
    [string]$SourceProject,

    [string]$ComposeFile = (Join-Path $PSScriptRoot '../compose.deploy.yaml'),

    [string]$EnvFile
)

Set-StrictMode -Version Latest
$ErrorActionPreference = 'Stop'
$PSNativeCommandUseErrorActionPreference = $false

function Invoke-Docker {
    param([string]$Step, [string[]]$Arguments)

    # Do not surface Compose interpolation messages or database diagnostics.
    $output = & docker @Arguments 2>$null
    if ($LASTEXITCODE -ne 0) {
        throw "$Step failed (exit $LASTEXITCODE)."
    }
    return $output
}

function Assert-ApplicationStopped {
    $containers = @(Invoke-Docker 'Checking the API and worker' ($composeArguments +
        @('ps', '--all', '--quiet', 'api', 'worker')))
    if ($containers.Count -gt 0) {
        $states = Invoke-Docker 'Checking API and worker states' (
            @('inspect', '--type', 'container', '--format', '{{.State.Status}}') + $containers)
        if ($states -match '\A(running|paused|restarting)\z') {
            throw 'Stop the target API and worker before restoring.'
        }
    }
}

function Assert-EmptyDatabase {
    $query = @'
SELECT EXISTS (
    SELECT 1 FROM pg_catalog.pg_class AS c
    JOIN pg_catalog.pg_namespace AS n ON n.oid = c.relnamespace
    WHERE c.relkind IN ('r', 'p', 'f', 'v', 'm', 'S')
      AND n.nspname NOT IN ('pg_catalog', 'information_schema')
      AND n.nspname !~ '^pg_(toast|temp)'
);
'@
    $hasRelations = Invoke-Docker 'Checking the target database' (@('exec', $db, 'psql') + $connection +
        @('--no-psqlrc', '--tuples-only', '--no-align', '--set=ON_ERROR_STOP=1', '--command', $query))
    if ($hasRelations -cne 'f') {
        throw 'The target database must have no application tables or other relations.'
    }
}

$compose = (Resolve-Path -LiteralPath $ComposeFile).ProviderPath
$composeArguments = @('compose', '--project-directory', (Split-Path -Parent $compose),
    '--file', $compose, '--project-name', $ProjectName)
if ($PSBoundParameters.ContainsKey('EnvFile')) {
    $composeArguments += @('--env-file', (Resolve-Path -LiteralPath $EnvFile).ProviderPath)
}
$archive = (Resolve-Path -LiteralPath $ArchivePath).ProviderPath
try {
    $record = Get-Content -LiteralPath "$archive.json" -Raw | ConvertFrom-Json -AsHashtable
} catch {
    throw 'The backup metadata could not be read as JSON.'
}
if ($record -isnot [System.Collections.IDictionary] -or $record['version'] -cne 1 -or
    $record['source_project'] -cnotmatch '\A[a-z0-9][a-z0-9_-]*\z' -or
    $record['sha256'] -notmatch '\A[0-9a-f]{64}\z') {
    throw 'The backup metadata must provide its version, source project and SHA-256.'
}
if ($PSBoundParameters.ContainsKey('SourceProject') -and $SourceProject -cne $record['source_project']) {
    throw 'SourceProject differs from the project recorded in the backup metadata.'
}
if ($ProjectName -ceq $record['source_project']) {
    throw 'Restore requires a different Compose project from the backup source.'
}

Get-Command docker | Out-Null
$connection = @('--host=/var/run/postgresql', '--no-password', '-U', 'zhixu', '-d', 'zhixu_local')
$containerArchive = "/tmp/zhixu-restore-$([guid]::NewGuid().ToString('N')).dump"
$openedArchive = [IO.File]::Open($archive, 'Open', 'Read', 'Read')
$copyAttempted = $false
try {
    $hash = (Get-FileHash -InputStream $openedArchive -Algorithm SHA256).Hash
    if ($hash -ne $record['sha256']) {
        throw 'The archive SHA-256 differs from the backup metadata.'
    }

    $databases = @(Invoke-Docker 'Finding the target DB container' ($composeArguments +
        @('ps', '--status', 'running', '--quiet', 'db')))
    if ($databases.Count -ne 1) {
        throw 'The target project must have exactly one running DB container.'
    }
    $db = $databases[0]
    $mounts = Invoke-Docker 'Inspecting target DB mounts' (
        @('inspect', '--type', 'container', '--format', '{{json .Mounts}}', $db)) | ConvertFrom-Json
    $dataVolume = @($mounts | Where-Object {
        $_.Destination -ceq '/var/lib/postgresql/data' -and $_.Type -ceq 'volume' -and $_.RW
    })
    if ($dataVolume.Count -ne 1) {
        throw 'The target DB container must mount a writable PostgreSQL data volume.'
    }
    $volumeLabels = Invoke-Docker 'Inspecting the target DB volume' (
        @('volume', 'inspect', '--format', '{{json .Labels}}', $dataVolume[0].Name)) | ConvertFrom-Json -AsHashtable
    if ($null -eq $volumeLabels -or $volumeLabels['com.docker.compose.project'] -cne $ProjectName -or
        $volumeLabels['com.docker.compose.volume'] -cne 'zhixu_pg') {
        throw 'The PostgreSQL data volume must belong to the target Compose project.'
    }

    Assert-ApplicationStopped
    Assert-EmptyDatabase

    Push-Location -LiteralPath (Split-Path -Parent $archive)
    try {
        $copyAttempted = $true
        Invoke-Docker 'Copying the backup to the target DB container' (
            @('cp', "./$(Split-Path -Leaf $archive)", "${db}:$containerArchive")) | Out-Null
    } finally {
        Pop-Location
    }

    Assert-ApplicationStopped
    Assert-EmptyDatabase
    Invoke-Docker 'Restoring the target database' (@('exec', $db, 'pg_restore') + $connection +
        @('--single-transaction', '--exit-on-error', '--no-owner', '--no-acl', $containerArchive)) | Out-Null
} finally {
    $openedArchive.Dispose()
    if ($copyAttempted) {
        & docker exec $db rm -f -- $containerArchive *> $null
        if ($LASTEXITCODE -ne 0) {
            Write-Warning "Could not confirm removal of temporary container file $containerArchive."
        }
    }
}

Write-Output "Restored $archive to Compose project $ProjectName."
