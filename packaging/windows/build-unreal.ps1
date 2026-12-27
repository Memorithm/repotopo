# Owner-run Windows packaging only. Engine installation is deliberately out of scope.
[CmdletBinding()]
param(
    [Parameter(Mandatory=$true)][string]$EngineRoot,
    [Parameter(Mandatory=$true)][ValidatePattern('^[0-9a-f]{40}$')][string]$ExpectedSourceSha,
    [string]$InnoSetupCompiler = '',
    [string]$WorkRoot = '',
    [string]$OutputDirectory = '',
    [ValidateRange(10,1024)][int]$MinFreeGiB = 30,
    [switch]$PreflightOnly
)
$ErrorActionPreference = 'Stop'
Set-StrictMode -Version Latest

function Local-Path([string]$Path) {
    if ($Path -notmatch '^[A-Za-z]:[\\/]' -or -not [IO.Path]::IsPathRooted($Path) -or $Path.StartsWith('\\') -or $Path.StartsWith('//') -or $Path -match '["\r\n]') {
        throw 'Use an absolute local path, not a network share or command.'
    }
    $full = [IO.Path]::GetFullPath($Path)
    $drive = [IO.DriveInfo]::new([IO.Path]::GetPathRoot($full))
    if ($drive.DriveType -eq [IO.DriveType]::Network) { throw 'Network drives are not supported for the packaged build.' }
    return $full
}
function Require-File([string]$Path) {
    if (-not (Test-Path -LiteralPath $Path -PathType Leaf)) { throw "Required installed file missing: $Path" }
}
function Require-Exit([string]$Stage) {
    if ($LASTEXITCODE -ne 0) { throw "$Stage exited with $LASTEXITCODE" }
}
function Q([string]$Value) {
    if ($Value -match '["\r\n]') { throw 'Invalid process argument.' }
    return '"' + $Value + '"'
}
function Write-Utf8([string]$Path, [string]$Text) {
    [IO.File]::WriteAllText($Path, $Text, [Text.UTF8Encoding]::new($false))
}
function Start-Checked([string]$Exe, [string[]]$Arguments, [int]$Seconds, [string]$Stage) {
    $proc = Start-Process -FilePath $Exe -ArgumentList $Arguments -PassThru
    try {
        if (-not $proc.WaitForExit($Seconds * 1000)) {
            # Kill only the process this script started. Never stop other UE sessions.
            $proc.Kill()
            $proc.WaitForExit()
            throw "$Stage timed out; inspect the retained build directory."
        }
        if ($proc.ExitCode -ne 0) { throw "$Stage exited with $($proc.ExitCode)" }
    } finally { $proc.Dispose() }
}
function Test-Amd64PE([string]$Path) {
    Require-File $Path
    $stream = [IO.File]::OpenRead($Path)
    try {
        $reader = [IO.BinaryReader]::new($stream)
        if ($stream.Length -lt 70 -or $reader.ReadUInt16() -ne 0x5A4D) { throw 'Cooked Studio does not have a PE header.' }
        $stream.Position = 0x3c
        $offset = $reader.ReadUInt32()
        if ($offset -lt 64 -or [int64]$offset + 6 -gt $stream.Length) { throw 'Invalid Studio PE offset.' }
        $stream.Position = $offset
        if ($reader.ReadUInt32() -ne 0x00004550 -or $reader.ReadUInt16() -ne 0x8664) {
            throw 'Cooked Studio executable is not AMD64 Windows PE.'
        }
    } finally { $stream.Dispose() }
}
function Runtime-Manifest([string]$Directory, [string]$ManifestPath) {
    $root = (Get-Item -LiteralPath $Directory).FullName.TrimEnd('\')
    $items = @(Get-ChildItem -LiteralPath $root -Recurse -Force)
    if (@($items | Where-Object { $_.Attributes -band [IO.FileAttributes]::ReparsePoint }).Count) {
        throw 'Unexpected reparse point in cooked runtime.'
    }
    $files = @($items | Where-Object { -not $_.PSIsContainer } | Sort-Object FullName)
    if ($files.Count -eq 0) { throw 'Cooked runtime has no files.' }
    [int64]$total = 0
    $entries = foreach ($file in $files) {
        if ($file.Name -match '^UnrealEditor.*\.exe$' -or $file.Extension -in @('.cpp','.h','.cs','.pdb')) {
            throw 'Non-runtime source, editor or debug payload in cooked archive.'
        }
        $relative = $file.FullName.Substring($root.Length + 1).Replace('\','/')
        $total += $file.Length
        [ordered]@{ path=$relative; bytes=[int64]$file.Length; sha256=(Get-FileHash -LiteralPath $file.FullName -Algorithm SHA256).Hash.ToLowerInvariant() }
    }
    Write-Utf8 $ManifestPath (ConvertTo-Json -InputObject @($entries) -Depth 4 -Compress)
    return [ordered]@{ files=$files.Count; bytes=$total; manifest_sha256=(Get-FileHash -LiteralPath $ManifestPath -Algorithm SHA256).Hash.ToLowerInvariant() }
}
function Read-SmokeManifest([string]$Manifest, [string]$Revision) {
    $m = Get-Content -LiteralPath $Manifest -Raw -Encoding UTF8 | ConvertFrom-Json
    if ($m.schema -ne 'repotopo.studio/v1' -or $m.revision -ne $Revision) { throw 'Smoke manifest revision/schema mismatch.' }
    $nodes = [int]$m.counts.modules + [int]$m.counts.targets
    $edges = [int]$m.counts.static_edges + [int]$m.counts.proposals
    $issues = [int]$m.counts.issues
    if ($nodes -le 0 -or $edges -le 0 -or $issues -lt 0 -or $m.nodes.Count -ne $nodes -or
        $m.edges.Count -ne $edges -or $m.issues.Count -ne $issues) {
        throw 'Smoke requires the actual nonempty, consistent repository graph.'
    }
    return [ordered]@{ revision=$Revision; nodes=$nodes; edges=$edges; issues=$issues }
}
function Invoke-StudioSmoke([string]$Exe, [string]$Manifest, [string]$Log, [string]$Revision) {
    Test-Amd64PE $Exe
    $counts = Read-SmokeManifest $Manifest $Revision
    if (Test-Path -LiteralPath $Log) { throw 'Refusing to reuse a smoke log.' }
    $b64 = [Convert]::ToBase64String([Text.Encoding]::UTF8.GetBytes((Get-Item -LiteralPath $Manifest).FullName))
    Start-Checked $Exe @("-RepoTopoManifestB64=$b64", "-RepoTopoRevision=$Revision",
        '-RepoTopoSmokeTest','-unattended','-nosound','-NullRHI','-log',('-abslog=' + (Q $Log))) 180 'Cooked Studio smoke'
    Require-File $Log
    $marker = "REPOTOPO_STUDIO_SMOKE_OK revision=$Revision nodes=$($counts.nodes) edges=$($counts.edges) issues=$($counts.issues)"
    $lines = @(Select-String -LiteralPath $Log -SimpleMatch $marker)
    if ($lines.Count -ne 1 -or (Select-String -LiteralPath $Log -SimpleMatch 'REPOTOPO_STUDIO_SMOKE_FAILED')) {
        throw 'Cooked Studio did not produce the exact generated-palette smoke marker.'
    }
    $counts['log_sha256'] = (Get-FileHash -LiteralPath $Log -Algorithm SHA256).Hash.ToLowerInvariant()
    $counts['marker'] = 'REPOTOPO_STUDIO_SMOKE_OK'
    Write-Host $marker
    return $counts
}

# Preflight is read-only. No updater, Epic downloader or hardware runner invoked.
if ([Environment]::OSVersion.Platform -ne [PlatformID]::Win32NT -or $env:PROCESSOR_ARCHITECTURE -ne 'AMD64') {
    throw 'Build requires an approved Windows x64 personal/build computer, not a production runner.'
}
$repo = (Resolve-Path -LiteralPath (Join-Path $PSScriptRoot '..\..')).Path
$git = (Get-Command git.exe -ErrorAction Stop).Source
$actual = (& $git -C $repo rev-parse HEAD).Trim()
Require-Exit 'Resolve source'
if ($actual -cne $ExpectedSourceSha) { throw 'Source commit differs from ExpectedSourceSha.' }
$dirty = @(& $git -C $repo status --porcelain --untracked-files=no)
Require-Exit 'Source status'
if ($dirty.Count) { throw 'Tracked checkout is dirty; use the exact accepted source.' }
$versionText = Get-Content -LiteralPath (Join-Path $repo 'repotopo\__init__.py') -Raw
if ($versionText -notmatch '__version__\s*=\s*"((?:0|[1-9][0-9]*)\.(?:0|[1-9][0-9]*)\.(?:0|[1-9][0-9]*))"') { throw 'Invalid source version.' }
$version = $Matches[1]
$engine = Local-Path $EngineRoot
$buildVersion = Join-Path $engine 'Engine\Build\Build.version'
Require-File $buildVersion
Require-File (Join-Path $engine 'Engine\Build\InstalledBuild.txt')
$ev = Get-Content -LiteralPath $buildVersion -Raw | ConvertFrom-Json
if ($ev.MajorVersion -ne 5 -or $ev.MinorVersion -ne 9 -or $ev.PatchVersion -lt 0 -or $ev.Changelist -lt 0) {
    throw 'An installed Unreal Engine 5.9 is required; no engine will be downloaded.'
}
$buildBat = Join-Path $engine 'Engine\Build\BatchFiles\Build.bat'
$uat = Join-Path $engine 'Engine\Build\BatchFiles\RunUAT.bat'
$editor = Join-Path $engine 'Engine\Binaries\Win64\UnrealEditor-Cmd.exe'
foreach ($file in @($buildBat,$uat,$editor)) { Require-File $file }
$pf86 = ${env:ProgramFiles(x86)}
$vswhere = Join-Path $pf86 'Microsoft Visual Studio\Installer\vswhere.exe'
Require-File $vswhere
$vs = (& $vswhere -latest -products '*' -requires Microsoft.VisualStudio.Component.VC.Tools.x86.x64 -property installationPath)
Require-Exit 'Visual Studio preflight'
if (-not $vs) { throw 'Visual Studio C++ x64 toolchain is missing.' }
$sdkRoot = Join-Path $pf86 'Windows Kits\10\Include'
$sdk = @(Get-ChildItem -LiteralPath $sdkRoot -Directory -ErrorAction SilentlyContinue | Where-Object {
    (Test-Path -LiteralPath (Join-Path $_.FullName 'um')) -and (Test-Path -LiteralPath (Join-Path $_.FullName 'ucrt'))
})
if (-not $sdk.Count) { throw 'Windows SDK headers are missing.' }
if (-not $InnoSetupCompiler) { $InnoSetupCompiler = Join-Path $pf86 'Inno Setup 6\ISCC.exe' }
$inno = Local-Path $InnoSetupCompiler
Require-File $inno
if ((Get-Item -LiteralPath $inno).VersionInfo.ProductVersion -notmatch '^6\.') { throw 'Inno Setup 6 compiler required.' }
if (-not $WorkRoot) { $WorkRoot = Join-Path $env:LOCALAPPDATA 'RepoTopo-UnrealBuild' }
$work = Local-Path $WorkRoot
if ($work.TrimEnd('\\') -ieq $repo.TrimEnd('\\') -or $work.StartsWith($repo.TrimEnd('\\') + '\\', [StringComparison]::OrdinalIgnoreCase)) {
    throw 'Choose a build workspace outside the source checkout.'
}
if (-not $OutputDirectory) { $OutputDirectory = Join-Path $repo "dist\unreal\$version" }
$output = Local-Path $OutputDirectory
if (Test-Path -LiteralPath $output) { throw 'Output directory already exists; choose a fresh directory, never overwrite a release.' }
$free = [IO.DriveInfo]::new([IO.Path]::GetPathRoot($work)).AvailableFreeSpace
if ($free -lt [int64]$MinFreeGiB * 1GB) { throw "Build workspace needs at least $MinFreeGiB GiB free." }
$uninstallKey = 'HKCU:\Software\Microsoft\Windows\CurrentVersion\Uninstall\{8E490DF0-BB50-4AA2-8FF9-83C564C54637}_is1'
if (Test-Path -LiteralPath $uninstallKey) {
    throw 'RepoTopo Unreal is already installed in this user profile. Qualify in a clean Windows profile/VM; classic RepoTopo is unaffected.'
}
[ordered]@{ source_sha=$actual; version=$version; engine="$($ev.MajorVersion).$($ev.MinorVersion).$($ev.PatchVersion)";
    engine_root=$engine; visual_studio=$vs; sdk=@($sdk.Name); inno=$inno; work_root=$work; output=$output; free_gib=[math]::Round($free/1GB,1) } |
    ConvertTo-Json -Depth 4
Write-Host 'REPOTOPO_UNREAL_PREFLIGHT_OK (read-only prerequisites, not a build)'
if ($PreflightOnly) { return }

# Isolated source archived from the exact clean commit; no existing classic build overwritten.
New-Item -ItemType Directory -Force -Path $work | Out-Null
$stage = Join-Path $work ("build-" + $actual.Substring(0,12) + "-" + [guid]::NewGuid().ToString('N'))
New-Item -ItemType Directory -Path $stage | Out-Null
Write-Host "Private build workspace retained: $stage"
$zip = Join-Path $stage 'source.zip'
& $git -C $repo archive --format=zip "--output=$zip" $actual
Require-Exit 'Archive exact source'
$source = Join-Path $stage 'source'
Expand-Archive -LiteralPath $zip -DestinationPath $source
$project = Join-Path $source 'studio\RepoTopoStudio\RepoTopoStudio.uproject'
$assetScript = Join-Path $source 'studio\RepoTopoStudio\Scripts\generate_studio_assets.py'
Require-File $project
Require-File $assetScript

& $buildBat RepoTopoStudioEditor Win64 Development "-Project=$project" -WaitMutex -NoHotReloadFromIDE
Require-Exit 'UE Studio editor module build'
$assetLog = Join-Path $stage 'editor-assets.log'
Start-Checked $editor @((Q $project),('-ExecutePythonScript=' + (Q $assetScript)),
    '-unattended','-nop4','-nosplash','-nosound','-log',('-abslog=' + (Q $assetLog))) 1800 'UE editor asset generation'
Require-File $assetLog
if (-not (Select-String -LiteralPath $assetLog -SimpleMatch 'REPOTOPO_STUDIO_EDITOR_ASSETS_READY')) {
    throw 'Unreal editor did not report generated assets.'
}
$assetDir = Join-Path (Split-Path -Parent $project) 'Content\Studio'
foreach ($asset in @('M_Static.uasset','M_Verified.uasset','M_Proposal.uasset','M_Issue.uasset','M_Pulse.uasset','StudioMap.umap')) {
    $assetPath = Join-Path $assetDir $asset
    Require-File $assetPath
    if ((Get-Item -LiteralPath $assetPath).Length -le 0) { throw 'Generated Studio asset is empty.' }
}
$archive = Join-Path $stage 'cooked'
& $uat BuildCookRun "-project=$project" -noP4 -platform=Win64 -clientconfig=Development -build -cook -stage -pak -package -archive "-archivedirectory=$archive" -prereqs -nodebuginfo -unattended -utf8output
Require-Exit 'UE BuildCookRun'
$executables = @(Get-ChildItem -LiteralPath $archive -Recurse -File -Filter '*.exe' | Where-Object {
    $_.Directory.Name -eq 'Win64' -and $_.Directory.Parent.Name -eq 'Binaries' -and
    $_.Name -match '^RepoTopoStudio(?:-Win64-(?:Development|Shipping))?\.exe$'
})
if ($executables.Count -ne 1) { throw 'Expected exactly one direct cooked Studio game executable (no bootstrap or editor).' }
$exe = $executables[0]
$cookedRoot = $exe.Directory.Parent.Parent.Parent.FullName
Test-Amd64PE $exe.FullName
$runtimeRelativeExe = $exe.FullName.Substring($cookedRoot.Length + 1)
if ($runtimeRelativeExe -notmatch '^[A-Za-z0-9_.\\-]+$') { throw 'Unexpected cooked executable path.' }
$paks = @(Get-ChildItem -LiteralPath $cookedRoot -Recurse -File -Filter '*.pak' | Where-Object Length -gt 0)
if ($paks.Count -eq 0) {
    throw 'Cooked archive has no nonempty pak.'
}
$runtimeManifest = Join-Path $stage 'runtime-manifest.json'
$runtime = Runtime-Manifest $cookedRoot $runtimeManifest
Write-Host "Cooked runtime: $($runtime.files) files, $($runtime.bytes) bytes"

# Reuse the pinned existing classic component assembler, inside this archive only.
& (Join-Path $source 'packaging\windows\build.ps1')
$build = Join-Path $source 'packaging\windows\build'
$studioDir = Join-Path $build 'Studio'
New-Item -ItemType Directory -Path $studioDir | Out-Null
Get-ChildItem -LiteralPath $cookedRoot -Force | Copy-Item -Destination $studioDir -Recurse -Force
$bundledExe = Join-Path $studioDir $runtimeRelativeExe
Test-Amd64PE $bundledExe
$copyRuntime = Runtime-Manifest $studioDir (Join-Path $stage 'bundled-runtime-manifest.json')
if ($copyRuntime.manifest_sha256 -cne $runtime.manifest_sha256) { throw 'Bundled runtime differs from cooked archive.' }
$launcher = @'
@echo off
setlocal
set "RT=%~dp0"
set "PATH=%RT%git\cmd;%PATH%"
set "REPOTOPO_STUDIO_BINARY=%RT%Studio\__STUDIO_RELATIVE__"
"%RT%python\python.exe" -m repotopo %*
'@
Set-Content -Encoding ascii -LiteralPath (Join-Path $build 'repotopo-unreal.cmd') ($launcher.Replace('__STUDIO_RELATIVE__', $runtimeRelativeExe))
Set-Content -Encoding ascii -LiteralPath (Join-Path $build 'RepoTopo-Unreal-window.cmd') @'
@echo off
title RepoTopo Unreal (close this window to stop)
call "%~dp0repotopo-unreal.cmd" serve --port 8766 --open
'@

$previousHome = $env:REPOTOPO_HOME
$previousProfiles = $env:REPOTOPO_PROFILES
$env:REPOTOPO_HOME = Join-Path $stage 'report-cache'
$env:REPOTOPO_PROFILES = Join-Path $stage 'no-profiles'
try {
    # Exercise the actual CLI on the real exact RepoTopo checkout, not a fabricated graph.
    $cmd = Join-Path $build 'repotopo-unreal.cmd'
    $status = (& $cmd studio-status)
    Require-Exit 'Bundled Studio status'
    if (-not ($status | ConvertFrom-Json).available) { throw 'Bundled Studio launcher is not configured.' }
    $report = Join-Path $stage 'smoke-report'
    & $cmd local $repo --repo Memorithm/repotopo --rev $actual --weeks 0 --offline --out $report
    Require-Exit 'Bundled actual report'
    $manifest = Join-Path $stage 'smoke-manifest.json'
    & $cmd studio-export (Join-Path $report 'report.json') --out $manifest
    Require-Exit 'Bundled Studio manifest'
    $packagedSmoke = Invoke-StudioSmoke $bundledExe $manifest (Join-Path $stage 'packaged-smoke.log') $actual

    $iss = Join-Path $source 'packaging\windows\repotopo-unreal.iss'
    & $inno "/DAppVersion=$version" $iss
    Require-Exit 'Inno Setup RepoTopo Unreal'
    $installer = Join-Path $source 'dist-unreal\RepoTopo-Unreal.exe'
    Require-File $installer

    # Unique app ID, no desktop icons/ PATH modification, no auto prerequisite install.
    if (Test-Path -LiteralPath $uninstallKey) { throw 'An existing Unreal edition appeared; refuse installed smoke.' }
    $installDir = Join-Path $stage 'installed-smoke'
    $installedSmoke = $null
    $bridgeOk = $false
    try {
        Start-Checked $installer @('/VERYSILENT','/SUPPRESSMSGBOXES','/NORESTART','/NOICONS',('/DIR=' + (Q $installDir))) 1800 'Silent test installation'
        $installedCmd = Join-Path $installDir 'repotopo-unreal.cmd'
        $installedVersion = (& $installedCmd --version)
        Require-Exit 'Installed version'
        if ($installedVersion -cne "repotopo $version") { throw 'Installed version differs from source.' }
        $installedStatus = (& $installedCmd studio-status)
        Require-Exit 'Installed Studio status'
        if (-not ($installedStatus | ConvertFrom-Json).available) { throw 'Installed launcher cannot resolve bundled Studio.' }
        $installedRuntime = Runtime-Manifest (Join-Path $installDir 'Studio') (Join-Path $stage 'installed-runtime-manifest.json')
        if ($installedRuntime.manifest_sha256 -cne $runtime.manifest_sha256) { throw 'Installed runtime differs from cooked archive.' }
        $installedReport = Join-Path $stage 'installed-report'
        & $installedCmd local $repo --repo Memorithm/repotopo --rev $actual --weeks 0 --offline --out $installedReport
        Require-Exit 'Installed actual report'
        $installedManifest = Join-Path $stage 'installed-manifest.json'
        & $installedCmd studio-export (Join-Path $installedReport 'report.json') --out $installedManifest
        Require-Exit 'Installed Studio manifest'
        $installedExe = Join-Path (Join-Path $installDir 'Studio') $runtimeRelativeExe
        $installedSmoke = Invoke-StudioSmoke $installedExe $installedManifest (Join-Path $stage 'installed-smoke.log') $actual
        foreach ($k in @('revision','nodes','edges','issues')) {
            if ($installedSmoke[$k] -cne $packagedSmoke[$k]) { throw 'Installed and packaged actual graph smoke mismatch.' }
        }
        $bridgeOk = $true
    } finally {
        if (Test-Path -LiteralPath $installDir) {
            $uninstallers = @(Get-ChildItem -LiteralPath $installDir -File -Filter 'unins*.exe')
            if ($uninstallers.Count -eq 1) {
                Start-Checked $uninstallers[0].FullName @('/VERYSILENT','/SUPPRESSMSGBOXES','/NORESTART') 600 'Uninstall isolated test copy'
            } elseif (Test-Path -LiteralPath $uninstallKey) {
                throw 'Unable to identify isolated test uninstaller; inspect private build directory.'
            }
        }
        if (Test-Path -LiteralPath $uninstallKey) { throw 'Isolated uninstall registration remains; do not release.' }
    }
    if (-not $bridgeOk -or -not $installedSmoke) { throw 'Installed Studio smoke has not succeeded.' }

    # Publishable output is created only after both actual runtime smokes.
    $digest = (Get-FileHash -LiteralPath $installer -Algorithm SHA256).Hash.ToLowerInvariant()
    $verified = Join-Path $stage 'verified'
    New-Item -ItemType Directory -Path $verified | Out-Null
    Copy-Item -LiteralPath $installer -Destination (Join-Path $verified 'RepoTopo-Unreal.exe')
    Write-Utf8 (Join-Path $verified 'RepoTopo-Unreal.exe.sha256') "$digest  RepoTopo-Unreal.exe`n"
    $provenance = [ordered]@{ schema='repotopo.unreal-windows-package/v1'; source_sha=$actual; version=$version;
        engine=[ordered]@{ major=[int]$ev.MajorVersion; minor=[int]$ev.MinorVersion; patch=[int]$ev.PatchVersion; changelist=[int64]$ev.Changelist };
        runtime=$runtime; smoke=[ordered]@{ packaged=$packagedSmoke; installed=$installedSmoke }; installed_bridge=$true;
        installer=[ordered]@{ name='RepoTopo-Unreal.exe'; sha256=$digest; bytes=[int64](Get-Item -LiteralPath $installer).Length } }
    $provenancePath = Join-Path $verified 'RepoTopo-Unreal.provenance.json'
    Write-Utf8 $provenancePath ($provenance | ConvertTo-Json -Depth 8)
    # The independent artifact verifier is shared with the guarded manual release procedure.
    $python = Join-Path $build 'python\python.exe'
    & $python (Join-Path $source 'packaging\windows\verify-unreal-package.py') --dist $verified --source-sha $actual --version $version
    Require-Exit 'Independent package verification'
    if (Test-Path -LiteralPath $output) { throw 'Output appeared during build; refuse overwrite.' }
    $parent = Split-Path -Parent $output
    New-Item -ItemType Directory -Force -Path $parent | Out-Null
    $tempOutput = "$output.tmp-" + [guid]::NewGuid().ToString('N')
    New-Item -ItemType Directory -Path $tempOutput | Out-Null
    try {
        Get-ChildItem -LiteralPath $verified -File | Copy-Item -Destination $tempOutput
        & $python (Join-Path $source 'packaging\windows\verify-unreal-package.py') --dist $tempOutput --source-sha $actual --version $version
        Require-Exit 'Final output verification'
        [IO.Directory]::Move($tempOutput, $output)
    } finally {
        if (Test-Path -LiteralPath $tempOutput) { Remove-Item -LiteralPath $tempOutput -Recurse -Force }
    }
    Write-Host "REPOTOPO_UNREAL_INSTALLER_READY $actual $version $digest"
    Write-Host "Verified installer: $(Join-Path $output 'RepoTopo-Unreal.exe')"
    Write-Host 'No automatic upload or release; private logs/runtime manifest remain in the build workspace.'
} finally {
    $env:REPOTOPO_HOME = $previousHome
    $env:REPOTOPO_PROFILES = $previousProfiles
}
