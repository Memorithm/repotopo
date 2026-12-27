# RepoTopo Studio: native UE 5.9 viewer

Standalone C++ viewer for a local RepoTopo Studio manifest. This is
engine project **source**, not an Unreal executable or a live profiler.

## Build and launch

Requires a separately installed Unreal Engine 5.9 and supported platform C++
toolchain. Open `RepoTopoStudio.uproject` in the Editor, compile the
project module, then run `Scripts/generate_studio_assets.py` from the
Editor Python console (or via `-ExecutePythonScript=<absolute path>`).
The script creates five original flat-color unlit materials with instanced static mesh usage and a
`/Game/Studio/StudioMap` with a PlayerStart; it does not overwrite existing assets. No external
assets, Niagara setup, network service or repository credentials are needed.
The game mode spawns the viewer at runtime using engine BasicShapes. If a level is present but its palette is absent, the viewport explicitly reports a fallback to default materials and disables pulses; rely on the evidence text in that mode.

For example, after generating the materials and map, package from an installed
engine with:

```text
RunUAT BuildCookRun -project=<absolute project path> -noP4 -platform=Win64 -clientconfig=Development -build -cook -stage -pak -package -archive -archivedirectory=<output>
```

Select Mac/Linux platform instead for the corresponding installed engine and
toolchain. The source can also be run through the editor game executable.

Pass the absolute local UTF-8 manifest path as standard Base64 and the exact
40-character lowercase revision separately. The desktop bridge supplies these
without shell interpolation:

```text
RepoTopoStudio.exe -RepoTopoManifestB64=<standard base64 path> -RepoTopoRevision=<revision>
```

The same arguments apply when running via UnrealEditor in game mode. This
viewer reads the selected manifest only, validates schema and revision, checks
declared totals, duplicate nodes/edges, graph endpoint integrity and current evidence references, and bounds
(32 MiB, 10,000 nodes, 100,000 edges, 50,000 issues), and refuses malformed data.
Observed proof counts above the exact JSON-double integer range (2^53−1) are refused rather than rounded. The bridge validates the full saved receipt roster; the viewer checks the reference carried in the manifest and does not independently replay it. No repository source or command is evaluated. Manifest strings remain display
data; paths and evidence references are not opened or executed. Local path
arguments are intended to be supplied by the already-authorized RepoTopo
bridge, not accepted from remote clients.

## Interaction

- Right mouse drag: orbit.
- Middle mouse drag: pan.
- Scroll or +/-: zoom.
- Left click: select nearest projected node, otherwise edge, and inspect
  recorded evidence axes in the HUD (Page Up / Page Down to scroll).
- Home: reset view.
- Space: toggle simulated moving pulses.

The deterministic crate-grouped 3D layout uses instanced engine spheres and
cylinders. Gray edges are static/unverified, green edges are labeled
runtime-verified by the provided evidence, amber edges are proposals, and red
nodes have reported issues (including accepted issues, labeled in details).
A green node is an endpoint of a runtime-verified edge, not itself proof of
efficacy. Blue pulses visualize bounded (at most 180) simulated path movement,
never real-time execution. Proposed links are never animated; they remain amber static hypotheses. Self-loops are counted and retained in manifest
evidence but are not rendered as zero-length cylinders. Labels and issue details
in this native viewport are capped for readability; the full manifest remains
the source for complete records.

## Verification status

This source-only project has not been compiled or run with UE 5.9 in the
development environment. An actual engine build, generated asset check,
standalone launch, camera/pick interaction test and packaged runtime smoke
on the target platform are still required before shipping.
