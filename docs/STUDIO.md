# Optional RepoTopo Studio 3D

The current browser/CLI is the default. There is no new runtime dependency,
automatic download, engine redistribution, hosted service, or change to the
existing browser renderer. The native UE 5.9 prototype is source-only:
[project and controls](../studio/RepoTopoStudio/README.md).

## Local bridge

Use a normal saved `report.json`, including reports from the browser and
`repotopo local --out`. No project checkout, GitHub token, receipt attachment,
raw source contents or command execution is needed.

```sh
repotopo studio-export /absolute/local/report.json --out /absolute/local/studio-manifest.json
```

The new file must not already exist. The command prints its SHA-256. The
canonical `repotopo.studio/v1` projection contains the full module/target graph,
static import and entry edges, bound proposed edges (separately marked), all
issue summaries, six evidence axes, source-relative path/line references, and
the exact report identity and revision. Unknown states are explicit. Receipt
references carry only the local receipt id, kind and exact SHA: their source
URLs, raw contents, commands and output attachments are never exported.
An observed-proof claim must refer to a matching current receipt and carry a
positive integer counter in the exact JSON-double range (up to 2^53−1).
Runtime-verified edges are derived from that evidence, never from CI success,
node proximity or the pulse animation. The projection preserves issue titles
and accepted status; the original report remains the full-fidelity record.

The bridge refuses invalid identity, duplicate nodes/static edges, missing
endpoints, unsupported evidence, non-local paths and over-budget inputs. The
report input is capped at 64 MiB; the manifest is capped at 32 MiB,
10,000 nodes, 100,000 edges and 50,000 issues. No silent sampling of the graph
takes place. The graphics prototype bounds moving pulses to 180 and does not
animate proposals. Runtime evidence is displayed, not replayed.

## Build with your installed UE 5.9 (source-only)

1. Install Unreal Engine 5.9 and the appropriate platform development toolchain
   separately from RepoTopo, under your own engine license. This repository
   does not distribute engine code, assets or binaries.
2. Open `studio/RepoTopoStudio/RepoTopoStudio.uproject` in your installed Editor,
   build the C++ module and execute `Scripts/generate_studio_assets.py` from the
   Editor Python console. It generates a map with a PlayerStart and five locally-created
   materials used by instanced engine BasicShapes; it does not overwrite existing
   assets. No downloaded material, plugin, marketplace or Niagara asset is required.
3. Save the generated assets and package the standalone project. Example
   PowerShell commands, assuming a separately installed engine and C++ toolchain:

```powershell
$UE = 'C:\Program Files\Epic Games\UE_5.9'
$Project = (Resolve-Path 'studio\RepoTopoStudio\RepoTopoStudio.uproject').Path
& "$UE\Engine\Build\BatchFiles\Build.bat" RepoTopoStudioEditor Win64 Development "-Project=$Project" -WaitMutex
# Open the project in Unreal Editor and run its local Scripts/generate_studio_assets.py before cooking.
& "$UE\Engine\Build\BatchFiles\RunUAT.bat" BuildCookRun "-project=$Project" -noP4 -platform=Win64 -clientconfig=Development -build -cook -stage -pak -package -archive "-archivedirectory=$PWD\studio-package"
```

Use the equivalent installed toolchain and platform argument for Mac or Linux.
The map/material generator and engine compilation must be verified in the
actual UE 5.9 installation before distributing the resulting package.
Generated assets and build outputs are ignored by Git.

## Enable the viewer

Set the full path of the actual packaged standalone game executable, not
UnrealEditor, a shell command, a network share or wrapper script. For example
in the Windows PowerShell session that starts RepoTopo:

```powershell
$env:REPOTOPO_STUDIO_BINARY = 'C:\Studio\RepoTopoStudio\Binaries\Win64\RepoTopoStudio-Win64-Development.exe'
repotopo serve --open
```

On Linux/macOS, set the same environment variable to the actual executable
(for macOS, the binary inside the packaged application). The optional Studio
button appears only on loopback-served reports when that executable is
configured and available. Clicking it sends the full current report revision
and key in a same-origin local request. Offline HTML reports and an
unconfigured installation retain their original browser view.

You can also launch directly from the CLI:

```sh
repotopo studio /absolute/local/report.json
```

This command waits for the standalone process to exit. The bridge validates
the report, writes a private session manifest locally, passes only the
base64-encoded absolute manifest path and exact revision as process arguments,
and removes that session directory after the game exits. It never uses a shell
or forwards GitHub credentials. A running Studio blocks another launch from
the same browser server. If the parent server is forcibly terminated while
the viewer is open, its private session directory may remain; close Studio
and delete only that session directory from the local RepoTopo cache.

To inspect the native renderer manually using the exported manifest, its
arguments are `-RepoTopoManifestB64=<standard base64 of UTF-8 absolute path>`
and `-RepoTopoRevision=<40-character revision>`. Controls and legends are
described in the [native project README](../studio/RepoTopoStudio/README.md).

## Verified scope of this prototype

- Python bridge and CLI, local HTTP route, default/optional JavaScript launch
  behavior, strict rejection and receipt-reference tests: covered by RepoTopo CI.
- Existing actual public SML-GENIUS report at
  `18bc69b820120788c1ec54d8b0fcaae5622e553c`: 326 modules, 608 targets, 2,462
  static edges, 207 issues, no runtime-verified edges. Three identical local
  projections of 2,107,835 bytes; parse and projection median about 0.27 s.
  This measures the local handoff only, not the native rendering frame rate.
- Native C++ project and editor asset generator are supplied as source; Unreal
  Engine 5.9 was unavailable in the isolated development environment.
  Compilation/cooking, real camera/selection behavior, GPU data transfer,
  palette appearance and FPS have **not** been physically verified. No engine
  binaries or proprietary assets are included in the RepoTopo installer.
- The actual local CLI launched a purpose-built test double (not Unreal), which checked the complete real manifest, exact revision and filtered credential environment. Its temporary manifest was removed after exit.

## Optional self-contained Windows edition

See [RepoTopo-Unreal.exe owner-machine packaging and qualification](UNREAL-WINDOWS.md) for a separate, fully cooked-runtime installer. The standard installer remains classic-only; Windows packaging requires an installed Unreal 5.9 engine and actual smoke verification.
