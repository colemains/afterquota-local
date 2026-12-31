param([switch]$Remove, [ValidateRange(1,16)][int]$Workers = 2)
$ErrorActionPreference = 'Stop'
$Path = Join-Path ([Environment]::GetFolderPath('Startup')) 'AfterQuota Local.lnk'
$WShell = New-Object -ComObject WScript.Shell
if ($Remove) {
    if (Test-Path -LiteralPath $Path) {
        $Old = $WShell.CreateShortcut($Path)
        if ($Old.Description -ne 'AfterQuota Local scheduler') { throw 'Unrecognized shortcut. Left it alone.' }
        Remove-Item -LiteralPath $Path
    }
    Write-Output 'Startup disabled. This does not stop a running scheduler.'
    return
}
if (Test-Path -LiteralPath $Path) { throw 'Shortcut exists. Use -Remove first.' }
if (Get-Command py -ErrorAction SilentlyContinue) {
    $Python = & py -3 -c "import sys; assert sys.version_info >= (3,11); print(sys.executable)"
} else {
    $Python = & python -c "import sys; assert sys.version_info >= (3,11); print(sys.executable)"
}
if (-not $Python -or -not (Test-Path -LiteralPath $Python)) { throw 'Install Python 3.11 or newer first.' }
$Link = $WShell.CreateShortcut($Path)
$Link.TargetPath = $Python
$Link.WorkingDirectory = Split-Path -Parent $PSScriptRoot
$Link.Arguments = "-m afterquota --no-open --workers $Workers"
$Link.WindowStyle = 7
$Link.Description = 'AfterQuota Local scheduler'
$Link.Save()
Write-Output 'AfterQuota will start minimized at your next sign-in. Open http://127.0.0.1:8765/ to manage it.'
