# Unit-style checks for update-script decision matrix and dirty-tree (no Docker required).
# Run: powershell -NoProfile -ExecutionPolicy Bypass -File scripts/test_update_decision.ps1
$ErrorActionPreference = 'Stop'
$here = $PSScriptRoot
. (Join-Path $here 'update_common.ps1')

function Get-UpdateDecision([string]$Running, [string]$Files, [string]$Target) {
    # Running empty => stack down / unknown.
    $stackDown = [string]::IsNullOrEmpty($Running)
    $needCheckout = ($Files -ne $Target)
    $needRebuild = $stackDown -or ($Running -ne $Target)
    if (-not $needRebuild) { return 'up_to_date' }
    if (-not $needCheckout) { return 'rebuild_only' }
    return 'checkout_and_rebuild'
}

$cases = @(
    @{ Name = 'running older + files current'; Running = 'v0.9.0'; Files = 'v0.9.1'; Target = 'v0.9.1'; Expect = 'rebuild_only' },
    @{ Name = 'all equal'; Running = 'v0.9.1'; Files = 'v0.9.1'; Target = 'v0.9.1'; Expect = 'up_to_date' },
    @{ Name = 'stack down'; Running = ''; Files = 'v0.9.1'; Target = 'v0.9.1'; Expect = 'rebuild_only' },
    @{ Name = 'files behind'; Running = 'v0.9.0'; Files = 'v0.9.0'; Target = 'v0.9.1'; Expect = 'checkout_and_rebuild' }
)

$failed = 0
foreach ($c in $cases) {
    $got = Get-UpdateDecision -Running $c.Running -Files $c.Files -Target $c.Target
    if ($got -ne $c.Expect) {
        Write-Host "FAIL $($c.Name): got=$got expect=$($c.Expect)"
        $failed++
    } else {
        Write-Host "ok   $($c.Name) -> $got"
    }
}

# Dirty-tree: temp repo (never this checkout).
$tmp = Join-Path $env:TEMP ("hl-update-dirty-" + [guid]::NewGuid().ToString('N').Substring(0, 8))
New-Item -ItemType Directory -Path $tmp | Out-Null
Push-Location $tmp
try {
    git init -q
    git config user.email 'test@example.com'
    git config user.name 'test'
    Set-Content -Path tracked.txt -Value 'a'
    New-Item -ItemType Directory -Path backups | Out-Null
    Set-Content -Path backups\x -Value 'b'
    Set-Content -Path .env -Value 'x=1'
    git add tracked.txt
    git commit -qm 'init'

    Set-Content -Path untracked.txt -Value 'u'
    $blocked = @(Get-UpdateBlockedDirtyLines)
    if ($blocked.Count -ne 0) {
        Write-Host "FAIL untracked alone must not block: $($blocked -join '|')"
        $failed++
    } else {
        Write-Host 'ok   untracked alone -> not blocked'
    }

    Set-Content -Path tracked.txt -Value 'changed'
    $blocked = @(Get-UpdateBlockedDirtyLines)
    if ($blocked.Count -eq 0) {
        Write-Host 'FAIL modified tracked must block'
        $failed++
    } else {
        Write-Host 'ok   modified tracked -> blocked'
    }

    git checkout -q -- tracked.txt
    $blocked = @(Get-UpdateBlockedDirtyLines)
    if ($blocked.Count -ne 0) {
        Write-Host "FAIL .env/backups should be ignored when clean tracked: $($blocked -join '|')"
        $failed++
    } else {
        Write-Host 'ok   .env and backups/ ignored'
    }
} finally {
    Pop-Location
    Remove-Item -Recurse -Force $tmp -ErrorAction SilentlyContinue
}

# Native stderr + Stop must not abort when using Invoke-NativePreferExitCode.
$ErrorActionPreference = 'Stop'
$out = $null
$code = Invoke-NativePreferExitCode {
    cmd /c 'echo warn 1>&2' 2>$null
    $script:out = 'after'
}
if ($out -ne 'after') {
    Write-Host "FAIL stderr-safe native call: got='$out' exit=$code"
    $failed++
} else {
    Write-Host "ok   stderr-safe native call (exit=$code) -> after"
}

# Get-NativeOutput: soft probes keep stdout and never throw under Stop.
$lines = Get-NativeOutput { cmd /c 'echo hello && echo warn 1>&2' }
if (($lines -join '|') -notmatch 'hello') {
    Write-Host "FAIL Get-NativeOutput: got='$($lines -join '|')'"
    $failed++
} else {
    Write-Host "ok   Get-NativeOutput soft probe -> $($lines -join '|')"
}

if ($failed -gt 0) { exit 1 }
Write-Host "All decision and dirty-tree cases passed."
