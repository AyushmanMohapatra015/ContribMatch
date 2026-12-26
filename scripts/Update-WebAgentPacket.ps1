param(
    [Parameter(Mandatory=$true)][string]$TaskFile,
    [Parameter(Mandatory=$true)][string]$TaskId,
    [Parameter(Mandatory=$true)][string[]]$EditableFiles,
    [string[]]$ReadOnlyFiles = @()
)
$ErrorActionPreference = 'Stop'
$repoRoot = [IO.Path]::GetFullPath((Join-Path $PSScriptRoot '..'))
$packetPath = Join-Path $repoRoot 'data/evaluation-v1/web-agent/ACTIVE.zip'
$headRevision = (git -C $repoRoot rev-parse HEAD).Trim()
if ($LASTEXITCODE -ne 0) { throw 'Cannot identify Git baseline.' }

function Get-ByteHash([byte[]]$Bytes) {
    $hasher = [Security.Cryptography.SHA256]::Create()
    try { return ([BitConverter]::ToString($hasher.ComputeHash($Bytes))).Replace('-', '').ToLowerInvariant() }
    finally { $hasher.Dispose() }
}

function Read-AllowedFile([string]$RelativePath) {
    if ($RelativePath -notmatch '^[A-Za-z0-9_./-]+$' -or
        $RelativePath -match '(^|/)(\.{1,2}|\.git|\.venv[^/]*|__pycache__|data|\.env[^/]*)(/|$)' -or
        [IO.Path]::GetExtension($RelativePath) -notin @('.py','.md','.toml','.ps1','.html','.js','.css')) {
        throw "Not an allowed source/document path: $RelativePath"
    }
    $fullPath = [IO.Path]::GetFullPath((Join-Path $repoRoot $RelativePath))
    if (-not $fullPath.StartsWith($repoRoot + [IO.Path]::DirectorySeparatorChar, [StringComparison]::OrdinalIgnoreCase)) {
        throw 'Source path leaves the repository.'
    }
    $item = Get-Item -LiteralPath $fullPath
    if ($item.PSIsContainer -or ($item.Attributes -band [IO.FileAttributes]::ReparsePoint)) { throw 'Require a regular file.' }
    # The caller must review the explicit allowlist for sensitive content.
    return ,([IO.File]::ReadAllBytes($fullPath))
}

$payloads = [ordered]@{}
$sourceEntries = @()
foreach ($role in @('editable','read-only')) {
    $paths = if ($role -eq 'editable') { $EditableFiles } else { $ReadOnlyFiles }
    foreach ($relativePath in $paths) {
        if ($payloads.Contains('baseline/' + $relativePath)) { throw 'Duplicate source path.' }
        $bytes = Read-AllowedFile $relativePath
        $headBlob = git -C $repoRoot rev-parse "$($headRevision):$relativePath"
        if ($LASTEXITCODE -ne 0) { throw "Source is not in the baseline commit: $relativePath" }
        $workingBlob = git -C $repoRoot hash-object -- $relativePath
        if ($LASTEXITCODE -ne 0) { throw 'Could not hash working source.' }
        $payloads['baseline/' + $relativePath] = $bytes
        $sourceEntries += [ordered]@{
            path=$relativePath; role=$role; git_head=$headRevision; head_blob=$headBlob.Trim();
            working_tree_modified=($headBlob.Trim() -ne $workingBlob.Trim());
            sha256=(Get-ByteHash $bytes); bytes=$bytes.Length
        }
    }
}
$payloads['TASK.md'] = Read-AllowedFile $TaskFile
$payloads['WORKFLOW.md'] = Read-AllowedFile 'planning/WEB_AGENT_WORKFLOW.md'
$documentEntries = foreach ($name in @('TASK.md','WORKFLOW.md')) {
    [ordered]@{ path=$name; sha256=(Get-ByteHash $payloads[$name]) }
}
$snapshotText = ($payloads.Keys | Sort-Object | ForEach-Object { $_ + ':' + (Get-ByteHash $payloads[$_]) }) -join "`n"
$manifest = [ordered]@{
    format_version=3; task_id=$TaskId; packet_type='STATIC_NOT_RUNNABLE';
    baseline_kind='GIT_HEAD_PLUS_CURRENT_WORKING_TREE_OVERLAY'; git_head=$headRevision;
    snapshot_id=(Get-ByteHash ([Text.Encoding]::UTF8.GetBytes($snapshotText)));
    baseline_note='Snapshot bytes are authoritative; preserve earlier uncommitted proposals.';
    source_files=$sourceEntries; packet_documents=@($documentEntries);
    verification='Only packet hashes/membership checked; no Python, tests, network or publication performed.'
}
$payloads['MANIFEST.json'] = [Text.Encoding]::UTF8.GetBytes(($manifest | ConvertTo-Json -Depth 7))
New-Item -ItemType Directory -Path (Split-Path -Parent $packetPath) -Force | Out-Null
Add-Type -AssemblyName System.IO.Compression.FileSystem
$existing = Test-Path -LiteralPath $packetPath
$mode = if ($existing) { [IO.Compression.ZipArchiveMode]::Update } else { [IO.Compression.ZipArchiveMode]::Create }
$archive = [IO.Compression.ZipFile]::Open($packetPath, $mode)
$changed = $reused = $removed = 0
try {
    if ($existing) {
        foreach ($entry in @($archive.Entries)) {
            if (-not $payloads.Contains($entry.FullName)) { $entry.Delete(); $removed++ }
        }
    }
    foreach ($name in $payloads.Keys) {
        $entry = if ($existing) { $archive.GetEntry($name) } else { $null }
        if ($null -ne $entry) {
            $stream = $entry.Open()
            $hasher = [Security.Cryptography.SHA256]::Create()
            try { $previousHash = ([BitConverter]::ToString($hasher.ComputeHash($stream))).Replace('-', '').ToLowerInvariant() }
            finally { $stream.Dispose(); $hasher.Dispose() }
            if ($previousHash -eq (Get-ByteHash $payloads[$name])) { $reused++; continue }
            $entry.Delete()
        }
        $entry = $archive.CreateEntry($name, [IO.Compression.CompressionLevel]::Optimal)
        $stream = $entry.Open()
        try { $stream.Write($payloads[$name], 0, $payloads[$name].Length) }
        finally { $stream.Dispose() }
        $changed++
    }
} finally { $archive.Dispose() }
$check = [IO.Compression.ZipFile]::OpenRead($packetPath)
try {
    if ($check.Entries.Count -ne $payloads.Count) { throw 'Archive membership mismatch.' }
    foreach ($entry in $check.Entries) {
        if (-not $payloads.Contains($entry.FullName)) { throw 'Unexpected archive entry.' }
        $stream = $entry.Open()
        $hasher = [Security.Cryptography.SHA256]::Create()
        try { $actualHash = ([BitConverter]::ToString($hasher.ComputeHash($stream))).Replace('-', '').ToLowerInvariant() }
        finally { $stream.Dispose(); $hasher.Dispose() }
        if ($actualHash -ne (Get-ByteHash $payloads[$entry.FullName])) { throw 'Archive content hash mismatch.' }
    }
} finally { $check.Dispose() }
[ordered]@{ packet=$packetPath; task_id=$TaskId; source_files=$sourceEntries.Count;
    updated_entries=$changed; reused_entries=$reused; removed_entries=$removed;
    bytes=(Get-Item -LiteralPath $packetPath).Length;
    sha256=(Get-FileHash -LiteralPath $packetPath -Algorithm SHA256).Hash.ToLowerInvariant()
} | ConvertTo-Json
