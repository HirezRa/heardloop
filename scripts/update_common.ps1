# Shared helpers for scripts/update.ps1 and scripts/test_update_decision.ps1.
# Dot-source only; do not run this file alone.

function Get-UpdateBlockedDirtyLines {
    # Tracked changes block an update. Untracked files do not (git status -uno).
    # Local-only tracked paths that operators keep around are allowed through.
    # Emit matching lines on the pipeline so @(Get-UpdateBlockedDirtyLines) is empty when none.
    $porcelain = @(git status --porcelain --untracked-files=no)
    foreach ($line in $porcelain) {
        if (-not $line -or -not $line.Trim()) { continue }
        $path = $line.Substring(3).Trim().Trim('"')
        if ($path -in @('docker-compose.override.yml', '.env') -or $path -like 'backups/*' -or $path -like 'backups\*') {
            continue
        }
        $line
    }
}

function Invoke-NativePreferExitCode {
    # Windows PowerShell 5.1: stderr + $ErrorActionPreference Stop + redirect can terminate.
    # Run the native call under Continue and let the caller read $LASTEXITCODE.
    param([scriptblock]$Script)
    $prev = $ErrorActionPreference
    $ErrorActionPreference = 'Continue'
    try {
        & $Script
        return $LASTEXITCODE
    } finally {
        $ErrorActionPreference = $prev
    }
}
