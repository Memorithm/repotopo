# repotopo installer for Windows (PowerShell 5.1 or 7).
#
#   irm https://raw.githubusercontent.com/Memorithm/repotopo/main/install.ps1 | iex
#
# Installs the `repotopo` command for the current user (no administrator
# rights): with uv or pipx when present, otherwise in a private virtual
# environment under %LOCALAPPDATA%\repotopo, whose Scripts folder is added to
# the user PATH. Nothing else is downloaded: repotopo has no dependency.
#
# $env:REPOTOPO_REF     branch, tag or full commit to install (default: main)
# $env:REPOTOPO_SOURCE  local folder or archive URL to install from instead
$ErrorActionPreference = 'Stop'

$ref = if ($env:REPOTOPO_REF) { $env:REPOTOPO_REF } else { 'main' }
$src = if ($env:REPOTOPO_SOURCE) { $env:REPOTOPO_SOURCE } else { "https://github.com/Memorithm/repotopo/archive/$ref.zip" }
$data = Join-Path $env:LOCALAPPDATA 'repotopo'
# A local folder becomes a file:// URL for the "name @ url" form used by uv.
$req = if (Test-Path $src) { "repotopo @ $(([Uri](Resolve-Path $src).Path).AbsoluteUri)" } else { "repotopo @ $src" }

function Say($msg) { Write-Host "repotopo: $msg" }

# Put a folder on the PATH of this session and, persistently, of the user.
function Add-UserPath($dir) {
    if (-not $dir) { return }
    $userPath = [Environment]::GetEnvironmentVariable('Path', 'User')
    if (-not (($userPath -split ';') -contains $dir)) {
        [Environment]::SetEnvironmentVariable('Path', (@($userPath, $dir) | Where-Object { $_ }) -join ';', 'User')
        Say "added $dir to your user PATH (open a new terminal to use it everywhere)"
    }
    if (-not (($env:Path -split ';') -contains $dir)) { $env:Path = "$dir;$env:Path" }
}

# Find Python 3.11+ (the py launcher first; the Microsoft Store alias is skipped).
# A launcher without any Python prints an error: that only means "try the next one".
function Find-Python {
    $ErrorActionPreference = 'Continue'
    foreach ($c in @('py -3.13', 'py -3.12', 'py -3.11', 'py -3', 'python', 'python3')) {
        $parts = @($c -split ' ')
        $cmd = Get-Command $parts[0] -ErrorAction SilentlyContinue
        if (-not $cmd -or $cmd.Source -like '*WindowsApps*') { continue }
        $rest = @($parts | Select-Object -Skip 1)
        try {
            $exe = & $parts[0] @rest -c 'import sys; print(sys.executable) if sys.version_info >= (3, 11) else sys.exit(1)' 2>$null
            if ($LASTEXITCODE -eq 0 -and $exe) { return "$exe".Trim() }
        } catch { }
    }
    return $null
}

# Reload the PATH after an installation made by winget.
function Update-SessionPath {
    $env:Path = @([Environment]::GetEnvironmentVariable('Path', 'User'),
                  [Environment]::GetEnvironmentVariable('Path', 'Machine'), $env:Path) -join ';'
}

$py = Find-Python
if (-not $py -and (Get-Command winget -ErrorAction SilentlyContinue)) {
    Say 'Python 3.11+ not found: installing Python 3.12 for this user with winget...'
    winget install --exact --id Python.Python.3.12 --scope user --silent --accept-package-agreements --accept-source-agreements
    Update-SessionPath
    $py = Find-Python
    if (-not $py) {
        $guess = Join-Path $env:LOCALAPPDATA 'Programs\Python\Python312\python.exe'
        if (Test-Path $guess) { $py = $guess }
    }
}
if (-not $py) {
    throw 'Python 3.11 or newer is required: winget install Python.Python.3.12 (or https://www.python.org/downloads/), then run this installer again in a new terminal.'
}
Say "using $py"

if (Get-Command uv -ErrorAction SilentlyContinue) {
    Say 'installing with uv'
    uv tool install --force --python $py $req
    if ($LASTEXITCODE -ne 0) { throw 'uv tool install failed' }
    Add-UserPath ("$(uv tool dir --bin)".Trim())
} elseif (Get-Command pipx -ErrorAction SilentlyContinue) {
    Say 'installing with pipx'
    pipx install --force --python $py $src
    if ($LASTEXITCODE -ne 0) { throw 'pipx install failed' }
    Add-UserPath ("$(pipx environment --value PIPX_BIN_DIR)".Trim())
} else {
    $venv = Join-Path $data 'venv'
    Say "installing in $venv"
    & $py -m venv $venv
    if ($LASTEXITCODE -ne 0) { throw 'could not create a virtual environment' }
    & (Join-Path $venv 'Scripts\python.exe') -m pip install --quiet --disable-pip-version-check --upgrade $src
    if ($LASTEXITCODE -ne 0) { throw 'pip install failed' }
    Add-UserPath (Join-Path $venv 'Scripts')
}

if (-not (Get-Command git -ErrorAction SilentlyContinue)) {
    if (Get-Command winget -ErrorAction SilentlyContinue) {
        Say 'git not found: installing Git with winget (repotopo needs it to fetch repositories)...'
        winget install --exact --id Git.Git --silent --accept-package-agreements --accept-source-agreements
        Update-SessionPath
    }
    if (-not (Get-Command git -ErrorAction SilentlyContinue)) {
        Say 'warning: git is not installed; repotopo needs it to fetch repositories (winget install Git.Git).'
    }
}
Say "installed: $(repotopo --version)"
Say 'start the window with:  repotopo serve --open'
