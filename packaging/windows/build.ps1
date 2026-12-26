# Assemble packaging\windows\build\ for repotopo.iss: embeddable Python,
# MinGit and the repotopo package, each download checked against its pinned
# SHA-256. Run from the repository root on Windows (CI does it).
$ErrorActionPreference = 'Stop'

$PythonVersion = '3.13.17'
$PythonSha256 = '9e35319bffedab8b36ad44d8f377cb4f1733bcec257a0b6d04d94f01486ddb38'
$MinGitTag = 'v2.56.1.windows.2'
$MinGitFile = 'MinGit-2.56.1.2-64-bit.zip'
$MinGitSha256 = 'e9a9cad9be796c049d2bf709aadb728d85615011675b8e0c67548bda66f30d28'  # official release asset, first CI download

$root = Split-Path -Parent $MyInvocation.MyCommand.Path
$build = Join-Path $root 'build'
$dl = Join-Path $root 'downloads'
if (Test-Path $build) { Remove-Item -Recurse -Force $build }
New-Item -ItemType Directory -Force $build, $dl | Out-Null

function Get-Checked($url, $file, $sha) {
    $path = Join-Path $dl $file
    if (-not (Test-Path $path)) { Invoke-WebRequest -Uri $url -OutFile $path -UseBasicParsing }
    $got = (Get-FileHash -Algorithm SHA256 $path).Hash.ToLower()
    if (-not $sha) { throw "no pinned SHA-256 for $file (downloaded file: $got)" }
    if ($got -ne $sha.ToLower()) { throw "SHA-256 mismatch for $file`: $got, expected $sha" }
    return $path
}

# Python (embeddable): repotopo is put next to python.exe, which is on sys.path.
$py = Get-Checked "https://www.python.org/ftp/python/$PythonVersion/python-$PythonVersion-embed-amd64.zip" `
    "python-$PythonVersion-embed-amd64.zip" $PythonSha256
Expand-Archive $py (Join-Path $build 'python')
$pkg = Join-Path $build 'python\repotopo'
Copy-Item -Recurse (Join-Path $root '..\..\repotopo') $pkg
Get-ChildItem -Recurse -Directory -Filter '__pycache__' $pkg | Remove-Item -Recurse -Force

# MinGit: the git that repotopo uses to fetch repositories (no system install).
$git = Get-Checked "https://github.com/git-for-windows/git/releases/download/$MinGitTag/$MinGitFile" $MinGitFile $MinGitSha256
Expand-Archive $git (Join-Path $build 'git')

# Command and launcher (distinct names: Windows file names ignore case).
Set-Content -Encoding ascii (Join-Path $build 'repotopo.cmd') @'
@echo off
setlocal
set "RT=%~dp0"
set "PATH=%RT%git\cmd;%PATH%"
"%RT%python\python.exe" -m repotopo %*
'@
Set-Content -Encoding ascii (Join-Path $build 'RepoTopo-window.cmd') @'
@echo off
title RepoTopo (close this window to stop)
call "%~dp0repotopo.cmd" serve --open
'@
Copy-Item (Join-Path $root '..\..\README.md') (Join-Path $build 'README.md')
# Preserve the README's relative illustration after installation.
$readmeArt = Join-Path $build 'repotopo\site'
New-Item -ItemType Directory -Force $readmeArt | Out-Null
Copy-Item (Join-Path $root '..\..\repotopo\site\hero.svg') (Join-Path $readmeArt 'hero.svg')
Write-Host "build ready: $build"
