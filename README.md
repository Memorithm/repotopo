<p align="center">
  <img src="repotopo/site/hero.svg" width="100%" alt="Illustration of repository modules, connections and a missing link">
</p>

<h1 align="center">RepoTopo</h1>
<p align="center"><strong>See how your code connects. Find what is missing.</strong></p>
<p align="center">Graph analysis · Evidence-aware diagnostics · Interactive 3D · MCP</p>

**English** · [Français](README.fr.md)

**Interface languages:** English (default) · Français · 日本語 (Japanese, Japan) · 한국어 (Korean, South Korea).

Topology analyzer for GitHub repositories: it rebuilds the real graph of a
repository's modules, finds what is connected to nothing, proposes links to
make and writes a global fix prompt. Local web window with an animated 3D
structure, MCP server, command line. The interface is multilingual; English is the default across the application, reports and documentation.

Python 3.11+, standard library only. Nothing from the analyzed repository is
executed (static reading, bare clone without hooks or submodules).

## Install

**Windows 10/11 — [Download the latest installer from Releases](https://github.com/Memorithm/repotopo/releases/latest/download/RepoTopo-Setup.exe).**
This is the single permanent installer link. Each new version merged to main
is published to Releases only after the test suite and Windows installation
check pass. Previous versions and their checksums remain immutable. Run the downloaded installer. It brings its own Python and Git, needs no administrator rights,
and adds a *RepoTopo* shortcut (Start menu, optionally desktop) that opens the
window in your browser. The installer is not code-signed yet: if SmartScreen
warns, choose *More info* then *Run anyway*; its SHA-256 is published next to
it.

For Linux and macOS, one terminal command (Python 3.11+ and git are needed):

```bash
# Linux, macOS
curl -fsSL https://raw.githubusercontent.com/Memorithm/repotopo/main/install.sh | sh
```

The installer uses `uv` or `pipx` when present, otherwise a private virtual
environment (`~/.local/share/repotopo`, `%LOCALAPPDATA%\repotopo`), and puts
the `repotopo` command on your PATH. `REPOTOPO_REF` pins a tag or a full
commit. Read the script first if you prefer: it is short. Equivalent by hand:
`pipx install https://github.com/Memorithm/repotopo/archive/main.zip`.
Without installing: `python3 -m repotopo …` from a clone.

## Getting started

```bash
repotopo serve --open                # http://127.0.0.1:8765/
```

Enter `owner/repo`, `owner/repo@branch`, `owner/repo@pull/123/head` or a
`https://github.com/owner/repo` URL. Analyses are kept in `~/.cache/repotopo`
(change it with `REPOTOPO_HOME`) and can be reopened from the window. A
revision that was already analyzed is not recomputed (“recompute” box).

Private repositories: export `GITHUB_TOKEN` (or `REPOTOPO_GITHUB_TOKEN`) before
starting. The token goes through git's environment, never in the URL, the
command line or on disk.

## Command line

```bash
repotopo analyze owner/repo [--weeks 8] [--base REV] [--force]
repotopo compare owner/repo@main owner/repo@my-branch
repotopo local PATH --repo owner/repo [--rev SHA] [--out DIR] \
    [--receipts DIR] [--repo-id ID | --offline]
repotopo receipt cargo-log LOG --repo owner/repo --sha FULL_SHA \
    [--repo-id ID] [--source URL] [--entry ID] [--out FILE]
repotopo mcp
```

Each analysis produces `index.html` (standalone page, works offline),
`report.json`, `report.md` (summary of the latest merge) and `prompt.md`.

In the Issues view, **Export all — HTML** downloads a standalone, printable
issue catalogue and **Export all — JSON** downloads the full report. Both
include every detected issue, including accepted issues, regardless of search,
severity, category, or pagination. Downloads are generated locally in the
browser; keep private-repository reports private.

### Refresh, remove, and inspect expected operation

In the local report gallery, **↻** runs a fresh analysis of the same repository
and original reference/history settings (a moving branch updates; a pinned
commit stays pinned). A changed GitHub repository ID is refused. **×** removes
only the selected local analysis and its reusable report, after confirmation:
the GitHub repository, cached Git objects, private profiles and other revisions
are untouched. External `--receipts` accepted for an analysis are stored
privately inside that report, pinned by full content hashes (not caller paths),
and automatically reused when refreshing. The original report is not
overwritten by a different evidence selection; unbundled legacy evidence must
be re-imported if it is no longer available from the profile.

**Operation** shows declared executable entry points, their static module and
workflow dependencies, README excerpts, documented commands / output examples,
locally referenced raster screenshots and declared upload-artifact paths.
Imported exact-revision execution receipts are shown separately. Imported receipts can carry bounded `outputs` metadata (name, SHA-256, byte count and optional kind/summary); it is labelled as receipt-reported, not independently downloaded or executed by RepoTopo. No repository
code is executed and no preview image is fetched remotely. Refresh a legacy
report to collect the new documentation preview.

## MCP server

`.mcp.json` at the root declares the server for Claude Code. Elsewhere:

```json
{"mcpServers": {"repotopo": {"command": "repotopo", "args": ["mcp"]}}}
```

Tools: `analyze_repo`, `list_issues`, `suggest_links`, `get_prompt`,
`get_layers`, `get_module`, `compare_revisions`, `list_reports`, and the typed
tools (with an `outputSchema`) meant for agents:

- `get_paths`: shortest paths from entries to an answer, every hop with its
  code line and its six evidence axes, the first break marked;
- `list_anomalies`: issues ranked by impact, each with its justification
  (`impact_why`), code location and evidence axes;
- `diff_revisions`: links added and removed, evidence that changed;
- `get_subsystem_prompt`: a fix prompt limited to one package, path prefix or
  layer;
- `get_evidence`: the six axes of a module or link, with the receipts behind
  them.

Read tools take an optional `lang` (`en`, `fr`, `ja`, `ko`) and an optional
`report` id. Without `report`, the latest report is looked up by the
repository's **immutable GitHub id** (read from the API), never by its name
alone; offline, `report` is required. The server only reads reports already
on this machine and the repositories the caller's own token can reach; it
stores no token.

## What the analysis reads

| Language | Package | Module | Executables and tests |
|---|---|---|---|
| Rust | crate (Cargo.toml read as TOML, without cargo) | `mod` of lib.rs | bins, examples, tests, benches |
| Python | root folder with `__init__.py` | first-level sub-module | `if __name__ == "__main__"`, `__main__.py`, `[project.scripts]`, `test_*.py` |
| JS / TS | `package.json` | first element under `src/` | package `bin`, `*.test.*`, `*.spec.*` |
| Go | `go.mod` | package folder | `package main`, `*_test.go` |

Also: GitHub workflows (executables launched, empty test filters, missing
scripts), git history (activity, co-changes, weekly samples), documents citing
files that are gone, named layers (prefix + number) detected automatically.

### Rust resolution

Names are resolved statically, without cargo: `use` trees, `pub use`
re-exports (including globs and modules re-exported from another crate),
`use x as y` and `extern crate` aliases, Cargo `package =` renames and
`[lib] name`, `macro_rules!` definitions and calls, `impl Trait for` items.
Code under `#[cfg(test)]` (or `cfg(all(test, …))`), at any place in a file,
never produces a product link; its unit tests (`#[test]`, `tokio::test`,
`rstest`, `test_case`, `proptest!`…) are counted per module, with `#[ignore]`
apart. Workflow `cargo` commands are parsed (`-p`, `--workspace`,
`--exclude`, `--lib`, `--bin`, `--no-run`, `-- --ignored`, features): a
`cargo test --bin x` run does not run the library tests. A path that cannot
be resolved is reported as **unresolved** on its module, never turned into a
link. Every link keeps the file and line that created it and how it was
resolved (`path`, `reexport`, `macro`, `glob`, `impl`).

### Module statuses

product · launched in CI or by a launcher · executable with no detected launch · public
API (library) · tests in CI · tests only · dead chain · orphan. A re-export
facade is never treated as dead code. *Consumer* (product, workflow, API…)
and *tested* (CI, local, none) are two separate fields: a module with no
consumer but with unit tests run in CI is an *unwired island*, not an orphan.
In `report.json`, statuses and
severities keep stable identifiers (`produit`, `orphelin`, `critique`,
`élevé`…); their labels are translated.

### Evidence axes

Each module and each link carries six independent axes: **declared**,
**compiled** (a CI build covers it, features included), **tested**,
**observed** (an invocation seen at run time), **decision** (contribution to
an answer) and **efficacy** (measured gain, by ablation). Each is `proven`,
`partial`, `failed`, `absent`, `stale` or `unknown`. Static reading alone can
prove the first three at most: a green CI never makes a link *effective*.
The last three come only from receipts.

A receipt is a JSON file (`"schema": "repotopo.receipt/v1"`) tied to the
repository (`repo`, optional `repo_id`) and to a full `sha`, with an `entry`,
a `source` (run URL…), and any of: `tests` (`[{crate, name, status,
target}]`), `counters` (`{module or "a>b": count}`), `decision`
(`{id: {share, metric}}`), `ablation` (`[{target, metric, with, without,
better, n, significant}]`). A receipt for another SHA makes its axes
`stale`; one for another repository id is rejected. `receipt cargo-log`
converts a `cargo test` log (GitHub Actions logs included) into a receipt.

### Complete Layers and Paths & Evidence exports

- In **Layers**, export the full inventory as JSON or Markdown: every family,
  layer, file and name source, exact CLI flag target, associated anomaly
  (including accepted ones), static member classification and available
  execution evidence. A public API is distinct from an executable with no
  detected launch. A flag declared by a launched executable does **not** prove
  that the flag or layer has been exercised. The state labels are static
  reachability judgments; only exact-revision receipts establish observation.
  Refresh older reports to apply this corrected classification.
- In **Paths & Evidence**, export JSON or Markdown containing every stored
  directed connection, including executable-to-module edges, all six axes
  (missing evidence explicitly unknown), source lines, receipts,
  revision differences and the selected bounded view separately. The complete
  graph permits further path searches; it is not an enumeration of every
  possible walk or a runtime trace. Nothing is sent outside the browser.

Proposed links are hypotheses (shared dependencies, co-changes, similar names)
to check.

### Paths, impact and revisions

The **Paths** view draws the shortest paths from the entries (product
executables first) to an answer (`responses` in the profile, or any module),
filtered by layer and by evidence level, breaks dashed. Clicking a link shows
its exact code line and the receipts behind each axis. With two revisions it
shows links added (green) and removed (red) and the evidence that changed.
Issues are ranked by **impact**: severity first, then product path, transitive
dependents, entries reaching the module, tests, receipts and recent work;
size only weighs lightly.

## Profiles

An optional profile refines the analysis of a repository. Profiles are not in
this repository: `REPOTOPO_PROFILES` points to their root folder, organized as
`<owner>/<repo>/` (lowercase):

- `config.json`: `product_entries` (product targets), `responses` (modules
  that produce the answers, ends of the paths), `application` (`true`: a
  public module without internal use is an orphan instead of public API),
  `accepted` (issue key → reason), `prompt_rules`, `activity_days`,
  `giant_module_loc`;
- `external_launchers.json`: launches found in other repositories;
- `overlays/*.json`: architecture maps where each item carries evidence checked
  in the code;
- `snapshots/*.json.gz`: measurements with digests of their sources (stale when
  the code changes).

```bash
REPOTOPO_PROFILES=~/my-profiles repotopo analyze owner/repo
```

A profile may contain private material: keep it in a private repository.

## Languages

English is the primary language and the default for a fresh installation. The
web window, report interface, generated issue text and MCP `lang` option support:

| Available language | Locale |
| --- | --- |
| **English** | `en` (default) |
| French / Français | `fr` |
| Japanese / 日本語 | `ja` (Japan) |
| Korean / 한국어 | `ko` (South Korea) |

The Windows setup wizard offers English first and French as an alternative.
A user's explicit language choice is preserved. `prompt.md` and `report.md`
remain in English; the web report embeds the global prompt in all four languages.
Machine-readable status and severity identifiers stay stable for existing clients.

**Planned languages (not released):** Arabic / العربية (`ar`), Urdu / اردو
(`ur`), Hindi / हिन्दी (`hi`). Arabic and Urdu will require right-to-left
layout and bidirectional text testing; all three require complete reviewed
catalogs, matching placeholders, correct script rendering, and report/MCP and
desktop qualification before they become selectable. See [language roadmap](docs/LANGUAGES.md).


## Security

- Web server on `127.0.0.1` only; POST requests need the `X-Repotopo` header
  and a local origin; the host is checked (DNS rebinding protection).
- Revisions are extracted with `git archive` as a stream: links and special
  files skipped, unsafe and duplicate paths refused, and the complete tar
  stream checked. Large revisions have no fixed file/entry-count ceiling:
  the path inventory is indexed on disk, extraction checks available disk space
  and inodes, and a stalled archive producer is stopped. Explicit caller
  budgets remain available. Failed snapshots are discarded. Cross-process
  lifetime leases protect active snapshots from age-based cleanup; an
  abandoned leased snapshot can be reclaimed after its process exits. Legacy
  unleased directories are left alone because their ownership is uncertain.
  Graph construction
  and language parsers still depend on available memory; Studio report import
  has separate UI safety limits.
- Repository names and references are validated (no option disguised as a
  revision).

## Provenance and cache

Every report records the repository's immutable GitHub id, the full SHA of the
code, repotopo's version, package digest and own commit, the profile digest
and the graph version. The cache key covers all of them: a new repotopo, a
changed profile or other parameters recompute even at the same repository
SHA. Reports are stored under the repository id (`reports/gh<id>/…`); a
repository renamed then recreated under the same name never gets its
predecessor's reports, and without a known id nothing is reused. Writes are
atomic (temporary folder then swap), locked, with private permissions
(`0600` files, `0700` folders). The web server keeps a bounded queue (HTTP
429 beyond), merges identical requests and can cancel a running analysis.

## Release maintenance

Increment `repotopo.__version__` for every installer-changing main revision. A
published version is never overwritten. Installer-changing pull requests check
that the proposed version exceeds published stable tags and the current main
version before building. Publication still rechecks the exact main commit and
immutable tag; concurrent candidates do not reserve tags. The Windows workflow publishes only on
main after qualification; a manual main run with `release: true` can recover a
missed publication. PR artifacts are for CI testing only, not distribution.

## Tests

```bash
python3 -m unittest discover -s tests -v
```

Licenses of the bundled libraries: `repotopo/vendor/LICENSES.txt`
(Cytoscape.js, fCoSE, 3d-force-graph with three.js, MIT).

## Optional RepoTopo Studio 3D (Unreal Engine 5.9)

RepoTopo's existing browser and CLI remain the default and require no Unreal installation. An optional standalone native viewer project is provided as [source](studio/RepoTopoStudio/README.md). Build it separately with your own installed UE 5.9 and configure the exact packaged executable to enable the local Studio button. See [the bridge and build instructions](docs/STUDIO.md). The native prototype is not a live profiler; simulated pulses are distinct from saved runtime-receipt evidence.

For a self-contained optional Windows edition (including actual cooked Studio), see [RepoTopo-Unreal.exe build and qualification](docs/UNREAL-WINDOWS.md). The classic Latest download remains unchanged; the optional edition is published only after a real packaged and installed runtime smoke.
