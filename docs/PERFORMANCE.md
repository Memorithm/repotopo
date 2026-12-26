# Rust extraction latency qualification (v0.2.9)

## What was measured

Baseline: RepoTopo v0.2.8, commit `8c4175ffdee8d5f97201977ee703f1df0aa212eb`.
Candidate: same renderer and analysis contract, optimized Rust reference scanning.
Source: public Memorithm/SML-GENIUS, exact commit
`18bc69b820120788c1ec54d8b0fcaae5622e553c`, existing shallow Git checkout.
No analyzed-repository code, build, network fetch, or external service ran.
Tested the actual `repotopo local` entry point, with `--offline --weeks 0`.

The initial cProfile run took 13.13 s wall, including 10.49 s extraction,
9.33 s Rust extraction, 4.07 s name-resolution scans, 1.39 s archive checkout and
approximately 0.45 s report writing. These profiled timings are diagnostic,
not the unprofiled benchmark below.

Three paired fresh-process repetitions (AB/BA/AB, fixed Python hash seed)
used the same Linux machine and source, with warmed filesystem cache. Disk-cold,
remote Git fetching, longer histories and WebGL FPS were not measured.

| Stage | v0.2.8 median | candidate median | Change |
| --- | ---: | ---: | ---: |
| Full local analysis wall time | 11.29 s | 7.84 s | -30.6% |
| CPU (process + children) | 11.65 s | 8.36 s | -28.2% |
| Repository checkout | 0.94 s | 1.10 s | unchanged code, timing noise |
| Aggregate source extraction | 9.23 s | 6.00 s | -35.0% |
| Rust extraction | 8.44 s | 5.18 s | -38.6% |
| Graph construction | 0.22 s | 0.16 s | unchanged code |
| Report writing, inclusive | 0.54 s | 0.35 s | unchanged code, timing noise |
| Saved JSON load | 39.47 ms | 39.78 ms | no demonstrated gain |
| Loopback HTTP HTML GET | 7.95 ms | 7.26 ms | no demonstrated gain |
| Peak process RSS | 191,476 KiB | 201,624 KiB | +5.3% |

Wall repetitions (s): A 9.82, 11.29, 11.29; B 7.49, 7.84, 7.98.
The report contained 326 modules, 608 targets and 732 module-import edges.
All six canonical JSON digests matched
`a067b24a889afe24cfc3e9d32ef8fd2c9709a9ebb5be31d062f7ec41e91cd216`;
the normalized HTML digest was likewise identical
(`dc5b8f8679306896c8dd3c45f08c90e5f562025417823d57806bbeb56e5eb856`).
Only generation timestamp, tool identity and its cache key were excluded from
the canonical comparison. No graph, anomaly, proof, status, evidence,
suggestion, count, ordering, or output UI was omitted. The version/identity
will legitimately change on release.

The gain comes from indexing existing Rust prefix occurrences once per text,
then applying the original reference regexes at those offsets in their
original match order. Other changes preserve lines while avoiding one-regex
replacement per character, and skip irrelevant use trees and regex scans.
No files, tests, imports or symbols are sampled or removed from the analysis.

The report view already initializes individual tabs on demand. The current
saved-report endpoint simply reads the HTML; the timings above do not measure
browser parsing, GPU draws, animation FPS, or force-layout completion. No
browser behavior or visualization was changed for this optimization.

## Reproduce

Use two local RepoTopo checkouts, an existing local Git checkout of the exact
source revision, and separate empty scratch directories for reports. The
included optional POSIX harness instruments stage boundaries and runs the
application CLI, then loads the saved JSON and serves its HTML through the
application's loopback handler. It never uploads the report.

```sh
export PYTHONHASHSEED=0
export PYTHONDONTWRITEBYTECODE=1
# Replace these paths with the actual local checkouts and dedicated scratch directories.
PYTHONPATH="$OLD_REPOTOPO" python3 "$NEW_REPOTOPO/tests/benchmark_latency.py" \
  "$SML_CHECKOUT" "$OLD_SCRATCH" --repo Memorithm/SML-GENIUS \
  --rev 18bc69b820120788c1ec54d8b0fcaae5622e553c
PYTHONPATH="$NEW_REPOTOPO" python3 "$NEW_REPOTOPO/tests/benchmark_latency.py" \
  "$SML_CHECKOUT" "$NEW_SCRATCH" --repo Memorithm/SML-GENIUS \
  --rev 18bc69b820120788c1ec54d8b0fcaae5622e553c
```

Alternate order, repeat three times, compare median timings and both digests.
Set TMPDIR to a dedicated scratch directory if the default temporary filesystem
is constrained. For report JSON and HTTP GET, each process records seven
observations; compare their medians. Wall time includes source archive checkout,
analysis and output installation, but excludes post-analysis digest checking and
report-load probes. The primary benchmark uses fresh processes, not the
application's existing-report cache. 
