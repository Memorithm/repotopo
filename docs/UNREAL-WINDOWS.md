# Optional Windows edition: RepoTopo-Unreal.exe

The normal [Releases download](https://github.com/Memorithm/repotopo/releases/latest/download/RepoTopo-Setup.exe) remains independent. This optional edition builds and bundles the real cooked Unreal Studio runtime, not the editor or engine source. It installs per-user to a different directory and uses port 8766. The Studio button is configured by its own launcher. No upload or publication occurs during the build.

## Owner machine prerequisites

On a dedicated Windows x64 personal build PC, install:

- The licensed **Unreal Engine 5.9** installed build (Epic Games Launcher), not an arbitrary engine revision.
- Visual Studio 2022 with Game Development with C++, MSVC x64 compiler and Windows SDK.
- Inno Setup 6 and Git.
- At least 30 GiB free on the local build volume, in addition to the installed engine. Leave more space for generated data.

The script never downloads or installs Unreal. For a read-only check, locate the installed engine:

```powershell
Get-ChildItem -LiteralPath 'C:\Program Files\Epic Games' -Directory -Filter 'UE_5.9*'
$ue = 'C:\Program Files\Epic Games\UE_5.9'
Get-Content -LiteralPath "$ue\Engine\Build\Build.version" | ConvertFrom-Json
Test-Path -LiteralPath "$ue\Engine\Binaries\Win64\UnrealEditor-Cmd.exe"
```

See Epic's [editor Python documentation](https://dev.epicgames.com/documentation/en-us/unreal-engine/scripting-the-unreal-editor-using-python). The packaging build uses an editor-only asset generator and AutomationTool BuildCookRun; no paid assets are fetched.

## Build and qualify

From a clean local clone of the accepted release source, with no existing **Unreal edition** installation in this Windows user account (the classic edition can coexist):

```powershell
git switch main
git pull --ff-only
$sha = (git rev-parse HEAD).Trim()
$ue = 'C:\Program Files\Epic Games\UE_5.9'
.\packaging\windows\build-unreal.ps1 -EngineRoot $ue -ExpectedSourceSha $sha -PreflightOnly
.\packaging\windows\build-unreal.ps1 -EngineRoot $ue -ExpectedSourceSha $sha
```

Adjust the engine path to the exact installation if necessary; optionally choose a roomy local SSD with `-WorkRoot 'D:\RepoTopo-UnrealBuild'`, and supply `-InnoSetupCompiler` if installed in a nondefault location. Use `-OutputDirectory` for a new local destination. The read-only preflight must print `REPOTOPO_UNREAL_PREFLIGHT_OK` before building. It refuses missing or incompatible tools; it does not write or install them.

The script builds from an exact tracked Git archive in an isolated work directory, generates local palette assets and map, cooks a Windows x64 runtime, then verifies a real report from the same RepoTopo source. The actual packaged game must load the complete manifest and initialized meshes and palette in a headless NullRHI smoke. The installer is then built, installed to an isolated local test directory, and the same report is made through the installed CLI and loaded by its actual game binary. It compares revision and counts, checks installed runtime hashes, and uninstalls the isolated test copy. Original classic installation and user reports are untouched.

Only after both physical smokes and independent package verification succeed, look for `REPOTOPO_UNREAL_INSTALLER_READY` and the three files under `dist/unreal/0.3.1/`:

- `RepoTopo-Unreal.exe`
- `RepoTopo-Unreal.exe.sha256`
- `RepoTopo-Unreal.provenance.json`

Logs and the full runtime file inventory stay in the local build work directory. A missing engine, cook failure, failed smoke or oversized release asset produces no publishable output. Headless loading is not a GPU rendering/interaction or FPS qualification; inspect the installed visual Studio separately on a supported Windows GPU.

## Optional release (separate approval)

Distribute only a physically qualified artifact set and only when permitted by the Unreal Engine license. The separate `unreal-v<version>` prerelease on [the same Releases page](https://github.com/Memorithm/repotopo/releases) never becomes Latest or replaces the classic installer. An authorized publisher can run the exact-source verifier and, *after the normal classic release is complete*, the guarded Bash script below. Do not run it concurrently with a classic release.

```bash
python3 packaging/windows/verify-unreal-package.py --dist /path/to/qualified-artifacts --source-sha "$SHA" --version "$VERSION"
REPO=Memorithm/repotopo SHA="$SHA" VERSION="$VERSION" DIST=/path/to/qualified-artifacts APPROVAL=approve-one-repotopo-unreal-release bash packaging/windows/publish-unreal-release.sh
```

No Unreal compiler or engine is available in RepoTopo's standard CI. CI validates this build script's PowerShell syntax, safe refusal of unavailable tools, packaging source contracts and artifact verifier; it cannot substitute for the actual owner-machine build.
