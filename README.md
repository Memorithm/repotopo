# repotopo

**English** · [Français](README.fr.md)

Topology analyzer for GitHub repositories: it rebuilds the real graph of a
repository's modules, finds what is connected to nothing, proposes links to
make and writes a global fix prompt. Local web window with an animated 3D
structure, MCP server, command line. Interface in English, French, Japanese
and Korean.

Python 3.11+, standard library only. Nothing from the analyzed repository is
executed (static reading, bare clone without hooks or submodules).

## Getting started

```bash
python3 -m repotopo serve            # http://127.0.0.1:8765/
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
python3 -m repotopo analyze owner/repo [--weeks 8] [--base REV] [--force]
python3 -m repotopo compare owner/repo@main owner/repo@my-branch
python3 -m repotopo local PATH --repo owner/repo [--rev SHA] [--out DIR]
python3 -m repotopo mcp
```

Each analysis produces `index.html` (standalone page, works offline),
`report.json`, `report.md` (summary of the latest merge) and `prompt.md`.

## MCP server

`.mcp.json` at the root declares the server for Claude Code. Elsewhere:

```json
{"mcpServers": {"repotopo": {"command": "python3", "args": ["-m", "repotopo", "mcp"], "cwd": "/path/to/repotopo"}}}
```

Tools: `analyze_repo`, `list_issues`, `suggest_links`, `get_prompt`,
`get_layers`, `get_module`, `compare_revisions`, `list_reports`. The
`list_issues`, `suggest_links`, `get_module` and `get_prompt` tools take an
optional `lang` (`en`, `fr`, `ja`, `ko`).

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

### Module statuses

product · launched in CI or by a launcher · executable never launched · public
API (library) · tests in CI · tests only · dead chain · orphan. A re-export
facade is never treated as dead code. In `report.json`, statuses and
severities keep stable identifiers (`produit`, `orphelin`, `critique`,
`élevé`…); their labels are translated.

### Evidence classes

The tool establishes **static reachability** and **declared invocation**. It
measures neither contribution to a decision (except through a profile map or
snapshot) nor effectiveness. Proposed links are hypotheses (shared
dependencies, co-changes, similar names) to check.

## Profiles

An optional profile refines the analysis of a repository. Profiles are not in
this repository: `REPOTOPO_PROFILES` points to their root folder, organized as
`<owner>/<repo>/` (lowercase):

- `config.json`: `product_entries` (product targets), `application` (`true`: a
  public module without internal use is an orphan instead of public API),
  `accepted` (issue key → reason), `prompt_rules`, `activity_days`,
  `giant_module_loc`;
- `external_launchers.json`: launches found in other repositories;
- `overlays/*.json`: architecture maps where each item carries evidence checked
  in the code;
- `snapshots/*.json.gz`: measurements with digests of their sources (stale when
  the code changes).

```bash
REPOTOPO_PROFILES=~/my-profiles python3 -m repotopo analyze owner/repo
```

A profile may contain private material: keep it in a private repository.

## Languages

The interface and the generated texts exist in English (default), French,
Japanese and Korean: selector at the top of the report and of the web window,
`lang` option of the MCP tools. `prompt.md` and `report.md` are in English; the
report embeds the global prompt in all four languages. Catalogs:
`repotopo/locales/*.json` (same keys in every language; `{name}` placeholders
and `{n|one|other}` plurals, see `repotopo/i18n.py`).

## Security

- Web server on `127.0.0.1` only; POST requests need the `X-Repotopo` header
  and a local origin; the host is checked (DNS rebinding protection).
- Revisions are extracted with `git archive` as a stream: links and special
  files skipped, climbing paths refused, entries, bytes and duration bounded,
  temporary folder removed on failure.
- Repository names and references are validated (no option disguised as a
  revision).

## Tests

```bash
python3 -m unittest discover -s tests -v
```

Licenses of the bundled libraries: `repotopo/vendor/LICENSES.txt`
(Cytoscape.js, fCoSE, 3d-force-graph with three.js, MIT).
