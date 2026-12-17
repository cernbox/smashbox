<#
.SYNOPSIS
Run the smashbox tests on Windows against one or more sync clients, then write the results document.

.DESCRIPTION
  smashbox-run.ps1 -Clients cernbox-sync,nextcloud [-Output FILE] [-- smash arguments]

Put "--" before the smash arguments, so that PowerShell does not read them as its own options.

Each client gets a column in the results document. Without smash arguments, run the standard tests.

Environment:
  SMASHBOX_USER, SMASHBOX_PASSWORD      the account. If not set: the account of the cernbox-syncd of this session.
  SMASHBOX_USER_B, SMASHBOX_PASSWORD_B  the second account for the sharing tests.
  SMASHBOX_SERVER                       default cernbox.cern.ch/cernbox/desktop.
  SMASHBOX_DIR                          default %USERPROFILE%\smashdir. Results are in SMASHBOX_DIR\CLIENT\.
  SMASHBOX_VENV                         default %LOCALAPPDATA%\smashbox\venv. Created if it does not exist.
  SMASHBOX_PYTHON                       the Python for the venv, default C:\Program Files\Python312\python.exe.

The results document is SMASHBOX_DIR\results-windows-RUNID.md, or -Output. Exit code 0 if all tests pass.
#>
[CmdletBinding(PositionalBinding = $false)]
param(
    [Parameter(Mandatory = $true)][string[]]$Clients,
    [string]$Output,
    [Parameter(ValueFromRemainingArguments = $true)][string[]]$SmashArgs
)

# Continue: Windows PowerShell turns the stderr lines of native commands into errors
$ErrorActionPreference = 'Continue'
# powershell -File gives "a,b" as one string
$Clients = $Clients | ForEach-Object { $_ -split ',' } | Where-Object { $_ }
foreach ($c in $Clients) { if ($c -notin 'cernbox-sync', 'nextcloud') { throw "unknown client: $c (cernbox-sync or nextcloud)" } }
$Root = Split-Path -Parent $PSScriptRoot
$Tests = 'test_basicSync', 'test_mtimes', 'test_unicodejam', 'test_cat_basic', 'test_cat_move', 'test_cat_names',
    'test_cat_conflicts', 'test_cat_sharing', 'test_cat_sharing2', 'test_cat_etag', 'test_cat_trash', 'test_cat_locks',
    'test_cat_hidden', 'test_cat_bandwidth', 'test_cat_during', 'test_cat_daemon', 'test_cat_manyfiles', 'test_cat_bigfiles'

$Venv = if ($env:SMASHBOX_VENV) { $env:SMASHBOX_VENV } else { Join-Path $env:LOCALAPPDATA 'smashbox\venv' }
$BasePython = if ($env:SMASHBOX_PYTHON) { $env:SMASHBOX_PYTHON } else { 'C:\Program Files\Python312\python.exe' }
$Python = Join-Path $Venv 'Scripts\python.exe'
$SmashDir = if ($env:SMASHBOX_DIR) { $env:SMASHBOX_DIR } else { Join-Path $env:USERPROFILE 'smashdir' }

# the venv, with the packages of requirements.txt
$ready = $false
if (Test-Path $Python) {
    & $Python -c 'import pycurl, requests, dateutil, owncloud' 2>$null
    $ready = $LASTEXITCODE -eq 0
}
if (-not $ready) {
    if (-not (Test-Path $Python)) {
        & $BasePython -m venv $Venv
        if ($LASTEXITCODE -ne 0) { throw "cannot create the venv $Venv" }
    }
    & $Python -m pip install --quiet --disable-pip-version-check -r (Join-Path $Root 'requirements.txt')
    if ($LASTEXITCODE -ne 0) { throw 'pip install failed' }
}

# smash needs its main config file; the settings are in windows\smashbox.conf
$MainConf = Join-Path $Root 'etc\smashbox.conf'
if (-not (Test-Path $MainConf)) { Set-Content -Path $MainConf -Value '# see windows\smashbox.conf' -Encoding ascii }

if (-not $env:SMASHBOX_USER -or -not $env:SMASHBOX_PASSWORD) {
    $account = & $Python (Join-Path $Root 'clients\smash-cernbox-sync.py') --account
    if ($LASTEXITCODE -ne 0) { throw 'no SMASHBOX_USER and SMASHBOX_PASSWORD, and no account in cernbox-syncd' }
    $env:SMASHBOX_USER, $env:SMASHBOX_PASSWORD = $account
}

if (-not $SmashArgs) {
    $SmashArgs = @('--keep-going') + ($Tests | ForEach-Object { Join-Path $Root "lib\$_.py" })
}

$env:SMASHBOX_ROOT = $Root
$env:PYTHONUTF8 = '1'
$runid = Get-Date -Format 'yyMMdd-HHmmss'
$columns = @()
$rc = 0
foreach ($client in $Clients) {
    $env:SMASHBOX_CLIENT = $client
    & $Python (Join-Path $Root 'bin\smash') -c (Join-Path $Root 'windows\smashbox.conf') @SmashArgs
    if ($LASTEXITCODE -ne 0) { $rc = $LASTEXITCODE }
    $label = @{ 'cernbox-sync' = 'CS'; 'nextcloud' = 'NC' }[$client]
    $columns += '--column', "$label=$(Join-Path $SmashDir $client)"
}

if (-not $Output) { $Output = Join-Path $SmashDir "results-windows-$runid.md" }
& $Python (Join-Path $Root 'bin\smash-report') @columns --output $Output
if ($LASTEXITCODE -ne 0) { $rc = $LASTEXITCODE }
Write-Output "results: $Output"
exit $rc
