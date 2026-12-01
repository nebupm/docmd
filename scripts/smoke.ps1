<#
.SYNOPSIS
  Smoke-test a running docmd instance by posting every fixture in tests\fixtures\.

.DESCRIPTION
  PowerShell equivalent of smoke.sh, for developers (not end users). Valid fixtures must
  return 200 with non-empty Markdown; the deliberately bad ones (corrupt, renamed, legacy)
  must be rejected with 415 unsupported_type. Uploads use curl.exe (included with
  Windows 10 and 11) because multipart upload in Windows PowerShell 5.1 is awkward.

.EXAMPLE
  powershell -ExecutionPolicy Bypass -File scripts\smoke.ps1
  $env:DOCMD_PORT = 8081; powershell -ExecutionPolicy Bypass -File scripts\smoke.ps1
#>
$ErrorActionPreference = 'Stop'
Set-Location (Join-Path $PSScriptRoot '..')

$hostName = if ($env:DOCMD_SMOKE_HOST) { $env:DOCMD_SMOKE_HOST } else { '127.0.0.1' }
$port = if ($env:DOCMD_PORT) { $env:DOCMD_PORT } else { '8080' }
$base = "http://${hostName}:${port}"

if (-not (Get-Command curl.exe -ErrorAction SilentlyContinue)) {
    Write-Host 'curl.exe was not found. It ships with Windows 10 (1803 and later) and Windows 11.'
    exit 1
}

$auth = @()
if ($env:DOCMD_AUTH_USER -and $env:DOCMD_AUTH_PASSWORD) {
    $auth = @('-u', "$($env:DOCMD_AUTH_USER):$($env:DOCMD_AUTH_PASSWORD)")
}

$tmp = Join-Path ([IO.Path]::GetTempPath()) ("docmd-smoke-" + [Guid]::NewGuid().ToString('N'))
New-Item -ItemType Directory -Path $tmp | Out-Null
$script:passed = 0
$script:failed = 0

function Pass($message) { Write-Host "  PASS  $message"; $script:passed++ }
function Fail($message) { Write-Host "  FAIL  $message"; $script:failed++ }

# Runs curl.exe, writes the body to $out, returns the HTTP status code as a string.
function Invoke-Curl([string]$out, [string[]]$curlArgs) {
    $status = & curl.exe -s @auth -o $out -w '%{http_code}' @curlArgs
    return "$status".Trim()
}

function Expected-Status([string]$name) {
    switch ($name) {
        'corrupt.docx' { return '415' }
        'renamed.pdf' { return '415' }
        'legacy.doc' { return '415' }
        default { return '200' }
    }
}

try {
    Write-Host "Waiting for $base/healthz " -NoNewline
    $up = $false
    for ($i = 0; $i -lt 60; $i++) {
        & curl.exe -sf -o NUL "$base/healthz" 2>$null
        if ($LASTEXITCODE -eq 0) { $up = $true; break }
        Write-Host '.' -NoNewline
        Start-Sleep -Seconds 1
    }
    if (-not $up) { Write-Host "`nNo response from $base after 60 s."; exit 1 }
    Write-Host ' ok'

    Write-Host "`nInfo"
    $out = Join-Path $tmp 'info.json'
    $code = Invoke-Curl $out @("$base/api/info")
    if ($code -eq '200' -and (Get-Content $out -Raw) -match '"markitdown"') {
        Pass '/api/info lists the markitdown engine'
    } else { Fail "/api/info (HTTP $code)" }

    Write-Host "`nConverting fixtures"
    foreach ($file in Get-ChildItem -File -Path 'tests\fixtures' | Where-Object { -not $_.Name.StartsWith('.') } | Sort-Object Name) {
        $name = $file.Name
        $want = Expected-Status $name
        $out = Join-Path $tmp 'out'
        $got = Invoke-Curl $out @('-F', "file=@$($file.FullName)", "$base/api/convert")
        $size = if (Test-Path $out) { (Get-Item $out).Length } else { 0 }
        if ($got -ne $want) {
            Fail "${name}: expected HTTP $want, got $got"
        } elseif ($want -eq '415' -and -not ((Get-Content $out -Raw) -match '"unsupported_type"')) {
            Fail "${name}: 415 without the unsupported_type error code"
        } elseif ($want -eq '200' -and -not $name.StartsWith('empty.') -and $size -eq 0) {
            Fail "${name}: 200 but the Markdown is empty"
        } else {
            Pass "$name -> HTTP $got, $size bytes"
        }
    }

    Write-Host "`nBatch and bundle"
    Add-Type -AssemblyName System.IO.Compression.FileSystem
    $zipPath = Join-Path $tmp 'batch.zip'
    $code = Invoke-Curl $zipPath @(
        '-F', "files=@$((Resolve-Path 'tests\fixtures\sample.csv').Path)",
        '-F', "files=@$((Resolve-Path 'tests\fixtures\corrupt.docx').Path)",
        "$base/api/convert/batch")
    $reportOk = $false
    if ($code -eq '200') {
        $zip = [IO.Compression.ZipFile]::OpenRead($zipPath)
        try {
            $entry = $zip.GetEntry('_report.json')
            if ($entry) {
                $reader = New-Object IO.StreamReader($entry.Open())
                $reportOk = $reader.ReadToEnd() -match '"failed": 1'
                $reader.Dispose()
            }
        } finally { $zip.Dispose() }
    }
    if ($reportOk) { Pass 'batch with one corrupt file -> 200, failure recorded in _report.json' }
    else { Fail "batch (HTTP $code)" }

    $bundlePath = Join-Path $tmp 'bundle.zip'
    $bodyPath = Join-Path $tmp 'bundle.json'
    [IO.File]::WriteAllText($bodyPath, '{"files":[{"name":"a.md","content":"# a"}]}')
    $code = Invoke-Curl $bundlePath @('-H', 'Content-Type: application/json', '--data-binary', "@$bodyPath", "$base/api/bundle")
    $bundleOk = $false
    if ($code -eq '200') {
        $zip = [IO.Compression.ZipFile]::OpenRead($bundlePath)
        try { $bundleOk = $null -ne $zip.GetEntry('a.md') } finally { $zip.Dispose() }
    }
    if ($bundleOk) { Pass 'bundle -> 200, zip contains a.md' } else { Fail "bundle (HTTP $code)" }

    Write-Host ("`n{0} passed, {1} failed" -f $script:passed, $script:failed)
} finally {
    Remove-Item -Recurse -Force $tmp -ErrorAction SilentlyContinue
}
if ($script:failed -gt 0) { exit 1 }
exit 0
