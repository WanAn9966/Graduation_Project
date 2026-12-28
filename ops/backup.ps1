#requires -Version 7.0
[CmdletBinding()]
param(
    [Parameter(Mandatory)]
    [ValidatePattern('\A[a-z0-9][a-z0-9_-]*\z', Options = 'None')]
    [string]$ProjectName,

    [Parameter(Mandatory)]
    [string]$ArchivePath,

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

$compose = (Resolve-Path -LiteralPath $ComposeFile).ProviderPath
$composeArguments = @('compose', '--project-directory', (Split-Path -Parent $compose),
    '--file', $compose, '--project-name', $ProjectName)
if ($PSBoundParameters.ContainsKey('EnvFile')) {
    $composeArguments += @('--env-file', (Resolve-Path -LiteralPath $EnvFile).ProviderPath)
}
$archive = $ExecutionContext.SessionState.Path.GetUnresolvedProviderPathFromPSPath($ArchivePath)
$metadata = "$archive.json"
$archiveDirectory = Split-Path -Parent $archive
if (-not (Test-Path -LiteralPath $archiveDirectory -PathType Container)) {
    throw 'The archive directory must already exist.'
}
if ((Test-Path -LiteralPath $archive) -or (Test-Path -LiteralPath $metadata)) {
    throw 'The archive or its metadata already exists.'
}

Get-Command docker | Out-Null
$databases = @(Invoke-Docker 'Finding the source DB container' ($composeArguments +
    @('ps', '--status', 'running', '--quiet', 'db')))
if ($databases.Count -ne 1) {
    throw 'The source project must have exactly one running DB container.'
}
$db = $databases[0]
$mounts = Invoke-Docker 'Inspecting source DB mounts' (
    @('inspect', '--type', 'container', '--format', '{{json .Mounts}}', $db)) | ConvertFrom-Json
$dataVolume = @($mounts | Where-Object {
    $_.Destination -ceq '/var/lib/postgresql/data' -and $_.Type -ceq 'volume' -and $_.RW
})
if ($dataVolume.Count -ne 1) {
    throw 'The source DB container must mount a writable PostgreSQL data volume.'
}
$labels = Invoke-Docker 'Inspecting source DB volume' (
    @('volume', 'inspect', '--format', '{{json .Labels}}', $dataVolume[0].Name)) | ConvertFrom-Json -AsHashtable
if ($null -eq $labels -or $labels['com.docker.compose.project'] -cne $ProjectName -or
    $labels['com.docker.compose.volume'] -cne 'zhixu_pg') {
    throw 'The source PostgreSQL volume must belong to the specified Compose project.'
}
$temporaryName = "zhixu-backup-$([guid]::NewGuid().ToString('N')).dump"
$containerArchive = "/tmp/$temporaryName"
$stagedArchive = Join-Path $archiveDirectory $temporaryName
$stagedMetadata = "$stagedArchive.json"
$archivePublished = $false
$metadataPublished = $false

Push-Location -LiteralPath $archiveDirectory
try {
    Invoke-Docker 'PostgreSQL backup' @('exec', $db, 'pg_dump',
        '--host=/var/run/postgresql', '--no-password', '-Fc', '--no-owner', '--no-acl',
        '-U', 'zhixu', '-d', 'zhixu_local', '-f', $containerArchive) | Out-Null
    Invoke-Docker 'Copying the backup from the DB container' @('cp', "${db}:$containerArchive", "./$temporaryName") |
        Out-Null

    $hash = (Get-FileHash -LiteralPath $stagedArchive -Algorithm SHA256).Hash.ToLowerInvariant()
    $record = [ordered]@{ version = 1; source_project = $ProjectName; sha256 = $hash }
    [IO.File]::WriteAllText($stagedMetadata, ($record | ConvertTo-Json))
    [IO.File]::Move($stagedArchive, $archive)
    $archivePublished = $true
    [IO.File]::Move($stagedMetadata, $metadata)
    $metadataPublished = $true
} finally {
    try {
        & docker exec $db rm -f -- $containerArchive *> $null
        if ($LASTEXITCODE -ne 0) {
            Write-Warning "Could not confirm removal of temporary container file $containerArchive."
        }
    } finally {
        Pop-Location
        Remove-Item -LiteralPath $stagedArchive, $stagedMetadata -Force -ErrorAction SilentlyContinue
        if ($archivePublished -and -not $metadataPublished) {
            Remove-Item -LiteralPath $archive -Force
        }
    }
}

Write-Output "Backup saved to $archive with metadata at $metadata."
