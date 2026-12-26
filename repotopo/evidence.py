"""Independent evidence axes for every module (organ) and every link, and
the import of execution receipts.

Six axes, never merged into one colour:

- declared: the code declares it (module declaration, `use`, call path);
- compiled: a workflow builds it (with the features that enable it);
- tested: tests reach it, and a workflow runs those tests;
- observed: a receipt shows it actually ran (counters at this exact SHA);
- decision: a receipt shows it contributed to a decision or an answer;
- efficacy: a receipt shows a measured effect (ablation with and without).

A green CI only feeds `compiled` and `tested`; `observed`, `decision` and
`efficacy` come from receipts tied to the analysed SHA, its entry point and
its source. A receipt for another SHA is shown as stale, never as proof.

Receipt format (`repotopo.receipt/v1`, JSON, written by a CI job or a trace
exporter; see `receipt_from_cargo_log` for `cargo test` output):

    {"schema": "repotopo.receipt/v1", "repo": "owner/name", "repo_id": 123,
     "sha": "<40 hex>", "kind": "ci" | "trace" | "ablation",
     "entry": "bin:crate:name", "source": {"url": "...", "run_id": 1, "job": "..."},
     "generated_at": "2026-12-26T10:00:00Z",
     "tests": [{"name": "module::tests::case", "crate": "crate", "status": "passed"}],
     "counters": {"crate::module": 120, "crate::a>crate::b": 45},
     "outputs": [{"name": "build.zip", "sha256": "<64 hex>", "bytes": 123,
                  "kind": "github-actions-artifact-archive", "summary": "Build artifact metadata"}],
     "decision": {"crate::module": {"share": 0.31, "metric": "answers"}},
     "ablation": [{"target": "crate::module", "metric": "dev_bpb", "with": 3.50,
                   "without": 3.62, "better": "lower", "n": 3, "significant": true}]}
"""

import hashlib
import json
import os
import re

AXES = ("declared", "compiled", "tested", "observed", "decision", "efficacy")
STATES = ("proven", "partial", "failed", "absent", "stale", "unknown")
BREAK = ("failed", "absent", "stale", "unknown")  # a hop in one of these states breaks the path
SCHEMA = "repotopo.receipt/v1"
SHA_RE = re.compile(r"^[0-9a-f]{40}$")
BUILD_VERBS = ("build", "check", "clippy", "test", "run", "bench")


def _ax(state, why, ref=None):
    out = {"s": state, "why": why}
    if ref:
        out["ref"] = ref
    return out


def _ci(wf):
    return bool(wf.get("pr") or wf.get("push") or wf.get("schedule"))


# ---------------------------------------------------------------- receipts

def _validate(rec, repo, repo_id):
    if not isinstance(rec, dict) or rec.get("schema") != SCHEMA:
        return "schema"
    sha = str(rec.get("sha", ""))
    if not SHA_RE.match(sha):
        return "sha"
    if rec.get("repo") is not None and (not isinstance(rec["repo"], str) or
                                         (repo and rec["repo"].lower() != repo.lower())):
        return "repo"
    if repo_id is not None and rec.get("repo_id") is not None:
        try:
            if int(rec["repo_id"]) != int(repo_id):
                return "repo_id"
        except (ValueError, TypeError):
            return "repo_id"
    if rec.get("kind") not in ("ci", "trace", "ablation"):
        return "kind"
    return None


def load_receipts(dirs, repo, repo_id, sha, limit_bytes=20_000_000, capture=None):
    """Load bounded receipts; optionally capture exact accepted raw bytes by SHA.

    Capture is for a private report-local bundle, never for JSON exports. Raw
    malformed/foreign files are not retained, and duplicate content is counted once.
    """
    accepted, rejected, seen = [], [], set()
    captured_bytes = sum(len(b) for b in capture.values()) if capture is not None else 0
    for d in [x for x in dirs if x and os.path.isdir(x)]:
        for fname in sorted(os.listdir(d)):
            if not fname.endswith(".json"):
                continue
            path = os.path.join(d, fname)
            try:
                if os.path.islink(path) or not os.path.isfile(path) or os.path.getsize(path) > limit_bytes:
                    rejected.append({"file": fname, "why": "size"})
                    continue
                with open(path, "rb") as handle:
                    blob = handle.read(limit_bytes + 1)
            except OSError:
                rejected.append({"file": fname, "why": "unreadable"})
                continue
            if len(blob) > limit_bytes:
                rejected.append({"file": fname, "why": "size"})
                continue
            try:
                rec = json.loads(blob)
            except (ValueError, UnicodeDecodeError):
                rejected.append({"file": fname, "why": "json"})
                continue
            why = _validate(rec, repo, repo_id)
            if why:
                rejected.append({"file": fname, "why": why})
                continue
            digest = hashlib.sha256(blob).hexdigest()
            if digest in seen:
                continue
            seen.add(digest)
            if capture is not None and digest not in capture:
                captured_bytes += len(blob)
                if captured_bytes > 128 * 1024 * 1024 or len(capture) >= 1000:
                    raise ValueError("external receipt bundle exceeds local size/count limit")
                capture[digest] = blob
            rec["sha256"] = digest
            rec["id"] = digest[:12]
            rec["file"] = fname
            rec["current"] = rec["sha"] == sha
            accepted.append(rec)
    return accepted, rejected


CARGO_RUNNING = re.compile(r"^\s*Running (?:unittests )?(\S+) \(([^)]+)\)")
ANSI = re.compile(r"\x1b\[[0-9;]*[A-Za-z]")
TIMESTAMP = re.compile(r"^\d{4}-\d\d-\d\dT\d\d:\d\d:\d\d(?:\.\d+)?Z ")
CARGO_TEST = re.compile(r"^test (\S+) \.\.\. (ok|FAILED|ignored)\b")


def receipt_from_cargo_log(text, repo, sha, source=None, entry=None, repo_id=None, idents=None):
    """Turn `cargo test` output into a receipt: which tests ran and passed,
    per crate (from the `Running … (target/…/deps/crate-hash)` lines)."""
    if not SHA_RE.match(sha or ""):
        raise ValueError("a full 40-hex SHA is required")
    idents = idents or {}
    tests, crate, target = [], None, None
    for line in text.splitlines():
        # GitHub Actions logs: timestamp prefix and ANSI colours.
        line = ANSI.sub("", TIMESTAMP.sub("", line, count=1))
        m = CARGO_RUNNING.match(line)
        if m:
            src, binpath = m.group(1), m.group(2)
            ident = re.sub(r"-[0-9a-f]{6,}$", "", os.path.basename(binpath))
            crate = idents.get(ident, ident)
            target = "lib" if src.endswith(("lib.rs",)) else src
            continue
        m = CARGO_TEST.match(line)
        if m and crate:
            status = {"ok": "passed", "FAILED": "failed", "ignored": "ignored"}[m.group(2)]
            tests.append({"name": m.group(1), "crate": crate, "target": target, "status": status})
    return {"schema": SCHEMA, "repo": repo, "repo_id": repo_id, "sha": sha, "kind": "ci", "entry": entry,
            "source": source or {}, "tests": tests}


# ---------------------------------------------------------------- axes

def _crate_builds(data):
    """crate -> [(workflow, line, ci, features, all_features)]."""
    crates = {c["id"] for c in data["crates"]}
    out = {}
    for wf in data["workflows"]:
        for b in wf.get("builds", []):
            if b["verb"] not in BUILD_VERBS:
                continue
            pkgs = b["packages"] or (sorted(crates - set(b.get("exclude", []))) if b["workspace"] else [])
            for p in pkgs:
                out.setdefault(p, []).append((wf["id"], b["line"], _ci(wf), b.get("features", []), b.get("all_features")))
    return out


def _edge_tested(ta, tb):
    if ta == "proven" and tb == "proven":
        return _ax("partial", {"k": "ev.tested.edge_ends"})
    if "absent" in (ta, tb):
        return _ax("absent", {"k": "ev.tested.edge_end_untested"})
    return _ax("unknown", {"k": "ev.tested.edge_static"})


def _cfg_features(cfgs):
    return sorted({f for c in cfgs for f in re.findall(r"feature\s*=\s*\"?(\w[\w-]*)?", c) if f})


def receipt_outputs(receipt):
    """Bounded, *receipt-reported* output metadata; no artifact is fetched.
    An exact-SHA output receipt does not prove normal runtime behavior.
    """
    raw = receipt.get("outputs")
    if not isinstance(raw, list):
        return []
    out = []
    for item in raw[:32]:
        if not isinstance(item, dict):
            continue
        name, digest, size = item.get("name"), item.get("sha256"), item.get("bytes")
        if (not isinstance(name, str) or not 1 <= len(name) <= 256
                or not isinstance(digest, str) or not re.fullmatch(r"[0-9a-f]{64}", digest)
                or type(size) is not int or not 0 <= size <= 1 << 50):
            continue
        kind = item.get("kind")
        summary = item.get("summary")
        out.append({"name": name, "sha256": digest, "bytes": size,
                    "kind": kind[:120] if isinstance(kind, str) else "",
                    "summary": summary[:800] if isinstance(summary, str) else ""})
    return out


def compute(data, receipts, sha):
    """{"nodes": {id: {axis: {...}}}, "edges": {"a>b": {...}}, "receipts": [...]}."""
    wf_by = {w["id"]: w for w in data["workflows"]}
    builds = _crate_builds(data)
    nodes = {n["id"]: n for n in data["nodes"]}
    # Freshness is judged against the revision being computed, not the flag set when
    # the receipts were loaded (the same list serves the head and the base).
    def fresh(r):
        return r.get("sha") == sha if sha else bool(r.get("current"))
    current = [r for r in receipts if fresh(r)]
    stale = [r for r in receipts if not fresh(r)]

    def rec_ref(r):
        return {"receipt": r["id"], "kind": r["kind"], "entry": r.get("entry"), "source": r.get("source", {}),
                "sha": r["sha"]}

    # Tests from receipts, per module: crate + first path segment.
    # A log names the crate by its Rust ident (`my_core`): map it back to the package.
    by_ident = {c["id"].replace("-", "_"): c["id"] for c in data["crates"]}
    test_runs = {}
    for r in current:
        for t in r.get("tests", []):
            if t.get("target") not in (None, "lib"):
                continue
            crate = t.get("crate") or ""
            crate = crate if crate in by_ident.values() else by_ident.get(crate.replace("-", "_"), crate)
            segs = t["name"].split("::")[:-1]
            for k in range(len(segs), 0, -1):  # deepest declared module that owns the test
                key = f"{crate}::{'::'.join(segs[:k])}"
                if key in nodes:
                    test_runs.setdefault(key, []).append((t["status"], r, t["name"]))
                    break

    def counters(key, pool):
        return [(r["counters"][key], r) for r in pool if key in r.get("counters", {})]

    def decision(key, pool):
        return [(r["decision"][key], r) for r in pool if key in r.get("decision", {})]

    def ablation(key, pool):
        return [(a, r) for r in pool for a in r.get("ablation", []) if a.get("target") == key]

    def observed_axis(key):
        cur = counters(key, current)
        if cur:
            total = sum(int(c) for c, _ in cur)
            r = cur[0][1]
            if total > 0:
                return _ax("proven", {"k": "ev.observed.yes", "p": {"n": total, "entry": r.get("entry") or "?"}}, rec_ref(r))
            return _ax("absent", {"k": "ev.observed.zero", "p": {"entry": r.get("entry") or "?"}}, rec_ref(r))
        old = counters(key, stale)
        if old:
            return _ax("stale", {"k": "ev.stale", "p": {"sha": old[0][1]["sha"][:12]}}, rec_ref(old[0][1]))
        return _ax("unknown", {"k": "ev.observed.none"})

    def decision_axis(key):
        cur = decision(key, current)
        if cur:
            val, r = cur[0]
            share = val.get("share", 0) if isinstance(val, dict) else val
            metric = val.get("metric", "") if isinstance(val, dict) else ""
            st = "proven" if share and float(share) > 0 else "absent"
            return _ax(st, {"k": "ev.decision.share", "p": {"share": round(float(share or 0), 4), "metric": metric}}, rec_ref(r))
        old = decision(key, stale)
        if old:
            return _ax("stale", {"k": "ev.stale", "p": {"sha": old[0][1]["sha"][:12]}}, rec_ref(old[0][1]))
        return _ax("unknown", {"k": "ev.decision.none"})

    def efficacy_axis(key):
        cur = ablation(key, current)
        if cur:
            a, r = cur[0]
            w, wo = a.get("with"), a.get("without")
            better = a.get("better", "higher")
            if w is None or wo is None:
                return _ax("unknown", {"k": "ev.efficacy.none"})
            delta = (wo - w) if better == "lower" else (w - wo)
            p = {"metric": a.get("metric", "?"), "with": w, "without": wo, "delta": round(delta, 6), "n": a.get("n", 1)}
            if delta > 0 and a.get("significant"):
                return _ax("proven", {"k": "ev.efficacy.gain", "p": p}, rec_ref(r))
            if delta > 0:
                return _ax("partial", {"k": "ev.efficacy.weak", "p": p}, rec_ref(r))
            return _ax("failed", {"k": "ev.efficacy.loss", "p": p}, rec_ref(r))
        old = ablation(key, stale)
        if old:
            return _ax("stale", {"k": "ev.stale", "p": {"sha": old[0][1]["sha"][:12]}}, rec_ref(old[0][1]))
        return _ax("unknown", {"k": "ev.efficacy.none"})

    out_nodes = {}
    for nid, n in nodes.items():
        ax = {"declared": _ax("proven", {"k": "ev.declared.mod"}, {"path": n["path"], "line": n.get("decl_line")})}
        bl = builds.get(n["crate"], [])
        feats = _cfg_features(n.get("cfg", []))
        ci_b = [b for b in bl if b[2]]
        if ci_b:
            enabling = [b for b in ci_b if not feats or b[4] or set(feats) <= set(b[3])]
            b = (enabling or ci_b)[0]
            ref = {"path": f".github/workflows/{b[0]}", "line": b[1]}
            if enabling:
                ax["compiled"] = _ax("proven", {"k": "ev.compiled.ci", "p": {"wf": f"{b[0]}:{b[1]}"}}, ref)
            else:
                ax["compiled"] = _ax("partial", {"k": "ev.compiled.cfg", "p": {"cfg": ", ".join(feats)}}, ref)
        elif bl:
            b = bl[0]
            ax["compiled"] = _ax("partial", {"k": "ev.compiled.manual", "p": {"wf": f"{b[0]}:{b[1]}"}},
                                 {"path": f".github/workflows/{b[0]}", "line": b[1]})
        else:
            ax["compiled"] = _ax("absent", {"k": "ev.compiled.none"})
        runs = test_runs.get(nid, [])
        # Distinct tests: CI may run the same test in several jobs or feature sets.
        failed = {name: r for st, r, name in runs if st == "failed"}
        passed = {name: r for st, r, name in runs if st == "passed"}
        if failed:
            ax["tested"] = _ax("failed", {"k": "ev.tested.receipt_failed", "p": {"n": len(failed)}},
                               rec_ref(next(iter(failed.values()))))
        elif passed:
            ax["tested"] = _ax("proven", {"k": "ev.tested.receipt", "p": {"n": len(passed)}},
                               rec_ref(next(iter(passed.values()))))
        elif n.get("unit_tests") and n.get("unit_wf"):
            at = (n.get("unit_wf_at") or [[n["unit_wf"][0], 0]])[0]
            ax["tested"] = _ax("proven" if _ci(wf_by.get(at[0], {})) else "partial",
                               {"k": "ev.tested.unit", "p": {"n": n["unit_tests"], "wf": f"{at[0]}:{at[1]}"}},
                               {"path": f".github/workflows/{at[0]}", "line": at[1]})
        elif n.get("tested") == "ci":
            ax["tested"] = _ax("partial", {"k": "ev.tested.reached"})
        elif n.get("tested") == "local" or n.get("unit_tests"):
            ax["tested"] = _ax("partial", {"k": "ev.tested.local"})
        else:
            ax["tested"] = _ax("absent", {"k": "ev.tested.none"})
        ax["observed"] = observed_axis(nid)
        ax["decision"] = decision_axis(nid)
        ax["efficacy"] = efficacy_axis(nid)
        out_nodes[nid] = ax

    out_edges = {}
    info = data.get("edge_info", {})
    for a, b, _n in data["edges"]:
        key = f"{a}>{b}"
        at = info.get(key)
        ax = {"declared": _ax("proven", {"k": "ev.declared." + (at[2] if at else "path")},
                              {"path": at[0], "line": at[1]} if at else None)}
        ca, cb = out_nodes[a]["compiled"]["s"], out_nodes[b]["compiled"]["s"]
        order = {s: i for i, s in enumerate(STATES)}
        ax["compiled"] = out_nodes[a]["compiled"] if order[ca] >= order[cb] else out_nodes[b]["compiled"]
        ax["tested"] = _edge_tested(out_nodes[a]["tested"]["s"], out_nodes[b]["tested"]["s"])
        ax["observed"] = observed_axis(key)
        ax["decision"] = decision_axis(key)
        ax["efficacy"] = efficacy_axis(key)
        out_edges[key] = ax

    tgt_ax = {}
    for t in data["targets"]:
        tid = t["id"]
        ax = {"declared": _ax("proven", {"k": "ev.declared.target"}, {"path": t["path"], "line": 1})}
        ci_runs = [w for w in t.get("wf", []) if _ci(wf_by.get(w, {}))]
        bl = [b for b in builds.get(t["crate"], []) if b[2]]
        if ci_runs:
            ax["compiled"] = _ax("proven", {"k": "ev.compiled.launched", "p": {"wf": ci_runs[0]}},
                                 {"path": f".github/workflows/{ci_runs[0]}"})
        elif bl:
            ax["compiled"] = _ax("proven", {"k": "ev.compiled.ci", "p": {"wf": f"{bl[0][0]}:{bl[0][1]}"}},
                                 {"path": f".github/workflows/{bl[0][0]}", "line": bl[0][1]})
        else:
            ax["compiled"] = _ax("absent", {"k": "ev.compiled.none"})
        if t.get("unit_tests") and t.get("unit_wf"):
            ax["tested"] = _ax("proven", {"k": "ev.tested.unit", "p": {"n": t["unit_tests"], "wf": t["unit_wf"][0]}},
                               {"path": f".github/workflows/{t['unit_wf'][0]}"})
        elif t["kind"] in ("test", "bench"):
            ax["tested"] = _ax("proven" if t.get("wf") else "partial", {"k": "ev.tested.is_test"})
        else:
            ax["tested"] = _ax("absent", {"k": "ev.tested.none"})
        ax["observed"] = observed_axis(tid)
        ax["decision"] = decision_axis(tid)
        ax["efficacy"] = efficacy_axis(tid)
        tgt_ax[tid] = ax
        for m in t["uses"]:
            key = f"{tid}>{m}"
            at = info.get(key)
            e = {"declared": _ax("proven", {"k": "ev.declared." + (at[2] if at else "path")},
                                 {"path": at[0], "line": at[1]} if at else None),
                 "compiled": ax["compiled"], "tested": _edge_tested(ax["tested"]["s"], out_nodes.get(m, {}).get("tested", {}).get("s")),
                 "observed": observed_axis(key), "decision": decision_axis(key), "efficacy": efficacy_axis(key)}
            out_edges[key] = e
    out_nodes.update(tgt_ax)
    for table in (out_nodes, out_edges):
        for ax in table.values():
            for k in [k for k, v in ax.items() if v["s"] == "unknown" and "ref" not in v]:
                del ax[k]  # unknown is the default: the reader fills it in

    summary = [{"id": r["id"], "sha256": r.get("sha256"), "file": r["file"], "kind": r["kind"], "sha": r["sha"], "current": fresh(r),
                "entry": r.get("entry"), "source": r.get("source", {}), "generated_at": r.get("generated_at"),
                "tests": len(r.get("tests", [])), "counters": len(r.get("counters", {})),
                "decision": len(r.get("decision", {})), "ablation": len(r.get("ablation", [])),
                "outputs": receipt_outputs(r)} for r in receipts]
    return {"nodes": out_nodes, "edges": out_edges, "receipts": summary}


def changes(base, head):
    """Axis changes between two revisions: [{id, axis, from, to}]."""
    out = []
    for kind in ("nodes", "edges"):
        for k in sorted(set(base.get(kind, {})) & set(head.get(kind, {}))):
            for axis in AXES:
                # Unknown axes are omitted from the JSON: a missing axis is `unknown`.
                a = base[kind][k].get(axis, {}).get("s") or "unknown"
                b = head[kind][k].get(axis, {}).get("s") or "unknown"
                if a != b:
                    out.append({"id": k, "kind": kind[:-1], "axis": axis, "from": a, "to": b})
    return out
