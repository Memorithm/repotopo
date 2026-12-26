"""Full pipeline: fetch, analysis of an exact revision, diff
against a base, history samples, HTML/JSON/Markdown report, and a
global prompt. Used by the command line, the web window and the MCP server."""

import datetime
import hashlib
import json
import os
import re
import shutil
import tempfile
import threading

from . import analyze, evidence, extract, fetch, history, render, i18n, store, preview
from . import issues as issues_mod
from . import layers as layers_mod
from . import overlays as overlays_mod

PKG = os.path.dirname(os.path.abspath(__file__))
PROFILES = os.path.join(os.path.dirname(PKG), "profiles")
DEFAULT_CONFIG = {"product_entries": [], "activity_days": 30, "giant_module_loc": 8000, "accepted": {}}
_index_lock = threading.Lock()


class Cancelled(Exception):
    """The analysis was cancelled by its requester."""


def profile_dir(repo):
    owner, name = repo.lower().split("/", 1)
    base = os.environ.get("REPOTOPO_PROFILES", PROFILES)
    path = os.path.join(base, owner, name)
    return path if os.path.isdir(path) else None


def load_profile(repo):
    pdir = profile_dir(repo)
    config = dict(DEFAULT_CONFIG)
    external = {"hits": {}, "repos": {}}
    if pdir:
        cfg = os.path.join(pdir, "config.json")
        if os.path.exists(cfg):
            with open(cfg, encoding="utf-8") as handle:
                config.update(json.load(handle))
        ext = os.path.join(pdir, "external_launchers.json")
        if os.path.exists(ext):
            with open(ext, encoding="utf-8") as handle:
                external = json.load(handle)
    config["repo"] = repo
    return pdir, config, external


def pipeline(root, external, config, commits, pdir=None, full=True, receipts=(), sha=None):
    raw = extract.extract(root)
    data = analyze.analyze(raw, external, config)
    axes = evidence.compute(data, list(receipts), sha) if full else None
    idx = analyze.file_to_node(data)
    act = history.activity(commits, idx, analyze.node_of, days=config.get("activity_days", 30))
    lay = layers_mod.discover(raw, data, act)
    if full and pdir:
        ov = overlays_mod.load(root, pdir, data)
    else:
        ov = {"maps": [], "snapshots": [], "issues": []}
    found = issues_mod.build(data, act, lay, config, ov, root, axes=axes)
    return {"raw": raw, "data": data, "act": act, "layers": lay, "overlays": ov, "issues": found,
            "metrics": analyze.metrics(data, found), "axes": axes,
            "preview": preview.collect(root) if full else None}


def at_revision(gitdir, rev, external, config, commits, pdir=None, full=True, receipts=()):
    tmp = history.checkout(gitdir, rev)
    try:
        return pipeline(tmp, external, config, commits, pdir=pdir, full=full, receipts=receipts,
                        sha=history.resolve(gitdir, rev))
    finally:
        history.cleanup(tmp)


def pr_number(subject):
    m = re.search(r"\(#(\d+)\)\s*$", subject or "")
    return int(m.group(1)) if m else None


def health_score(m):
    """Score 0–100: share of modules reached from a real entry point (or
    from the public API), minus bounded penalties relative to repository size."""
    st = m["statuts"]
    total = max(1, m["modules"])
    reached = sum(st.get(s, 0) for s in ("produit", "workflow", "bin_hors_ci", "api"))
    reached += 0.5 * (st.get("test_ci", 0) + st.get("test_seul", 0))
    base = 100 * reached / total
    penalty = (min(25, 6 * m["critique"]) + min(15, 100 * m["eleve"] / total) + min(10, 50 * m["moyen"] / total)
               + min(5, m["cycles"]))
    return max(0, min(100, round(base - penalty)))


def analyze_gitdir(gitdir, repo, sha, base=None, weeks=8, progress=None, ref=None, identity=None, receipts_dirs=(), receipt_bundle=None):
    """Analyze the exact revision `sha` of a git repository (bare or not)."""
    say = progress or (lambda *_: None)
    history.sweep()
    sha = history.resolve(gitdir, sha)
    pdir, config, external = load_profile(repo)
    repo_id = (identity or {}).get("id")
    external_receipts, external_rejected = evidence.load_receipts(receipts_dirs, repo, repo_id, sha, capture=receipt_bundle)
    profile_receipts, profile_rejected = evidence.load_receipts([os.path.join(pdir, "receipts")] if pdir else [], repo, repo_id, sha)
    receipts = list({r["sha256"]: r for r in profile_receipts + external_receipts}.values())
    rejected = external_rejected + profile_rejected
    external_digests = sorted(r["sha256"] for r in external_receipts)
    head = history.commit_info(gitdir, sha)
    head["pr"] = pr_number(head["subject"])
    head["ref"] = ref
    commits = history.log_files(gitdir, sha)
    say(f"analyzing {head['short']}")
    cur = at_revision(gitdir, sha, external, config, commits, pdir=pdir, receipts=receipts)

    base_rev = base or (commits[1]["sha"] if len(commits) > 1 else None)
    diff = None
    if base_rev:
        try:
            say(f"comparing with {base_rev[:12]}")
            b = at_revision(gitdir, base_rev, external, config, commits, pdir=pdir, receipts=receipts)
            info = history.commit_info(gitdir, base_rev)
            diff = {"base": info, **history.issue_diff(b["issues"], cur["issues"]),
                    **history.structure_diff(b["data"], cur["data"]), "base_metrics": b["metrics"],
                    "evidence_changes": evidence.changes(b["axes"] or {}, cur["axes"] or {})}
        except Exception as err:  # noqa: BLE001 - an unreadable database does not block the report
            say(f"base unreadable: {err}")

    series = []
    for i, c in enumerate(history.sample_revisions(commits, weeks) if weeks else []):
        say(f"history {c['date']} ({i + 1}/{weeks})")
        try:
            snap = at_revision(gitdir, c["sha"], external, config, commits, full=False)
        except Exception:  # noqa: BLE001
            continue
        series.append({"sha": c["sha"][:7], "date": c["date"], "subject": c["subject"], "metrics": snap["metrics"],
                       "score": health_score(snap["metrics"]),
                       "keys": sorted(x["key"] for x in snap["issues"] if not x.get("accepted"))})
    series.append({"sha": head["short"], "date": head["date"], "subject": head["subject"], "metrics": cur["metrics"],
                   "score": health_score(cur["metrics"]),
                   "keys": sorted(x["key"] for x in cur["issues"] if not x.get("accepted"))})
    for issue in cur["issues"]:
        since = head["date"]
        for point in reversed(series):
            if issue["key"] in point["keys"]:
                since = point["date"]
            else:
                break
        issue["since"] = since
        issue["new"] = bool(diff and any(n["key"] == issue["key"] for n in diff["new"]))
    for point in series:
        point["issues"] = len(point.pop("keys"))

    prompts = {lang: issues_mod.global_prompt(head, cur["issues"], diff, cur["layers"], repo, config.get("prompt_rules"), lang)
               for lang in i18n.LANGS}
    prompt = prompts[i18n.DEFAULT]
    tool = store.tool_identity()
    # The key holds the *requested* base: the automatic one (the parent commit) follows
    # from the SHA, so a lookup made before the analysis computes the same key.
    params = {"weeks": weeks, "base": base}
    if receipts_dirs:
        # Distinguish an explicit evidence selection from a plain analysis even
        # at the same commit, tool and profile. Never hash caller paths.
        params["external_receipts_sha256"] = external_digests
        params["external_receipts_rejected"] = sorted(external_rejected, key=lambda x: (x["file"], x["why"]))
    provenance = {"base_sha": diff["base"]["sha"] if diff else None, "repo": repo, "repo_id": repo_id, "repo_node_id": (identity or {}).get("node_id"),
                  "private": (identity or {}).get("private"), "sha": sha, "ref": ref, "tool": tool,
                  "profile": store.profile_digest(pdir), "graph_version": store.GRAPH_VERSION, "params": params,
                  "receipts": [r["id"] for r in receipts], "receipts_rejected": rejected,
                  "external_receipts_sha256": external_digests, "external_receipts_rejected": external_rejected}
    provenance["key"] = store.cache_key(repo_id, sha, tool, provenance["profile"], params)
    return {"provenance": provenance, "responses": [r for r in config.get("responses", []) if isinstance(r, str)],
            "axes": cur["axes"],
        "generated_at": datetime.datetime.now(datetime.timezone.utc).strftime("%Y-%m-%dT%H:%MZ"),
        "repo": repo, "head": head, "metrics": cur["metrics"], "score": health_score(cur["metrics"]),
        "issues": cur["issues"], "diff": diff, "history": series, "layers": cur["layers"],
        "preview": cur["preview"],
        "maps": cur["overlays"]["maps"], "snapshots": cur["overlays"]["snapshots"],
        "profile": bool(pdir), "languages": cur["raw"].get("languages", {}), "files": cur["raw"].get("file_count", 0),
        "external": {"repos": external.get("repos", {}), "generated_at": external.get("generated_at")},
        "activity": {"since": cur["act"]["since"], "days": cur["act"]["days"], "recent": cur["act"]["recent"]},
        "graph": {k: cur["data"][k] for k in ("nodes", "edges", "edge_info", "targets", "crates", "sccs", "workflows", "research")},
        "statuses": analyze.STATUS_LABEL, "evidence": issues_mod.EVIDENCE, "prompt": prompt, "prompts": prompts,
    }


REPORT_ID = re.compile(r"[a-z0-9._-]+/[0-9a-f]{12}-[0-9a-f]{12}(?:-vs-[0-9a-f]{7})?")


def _slug(repo, repo_id):
    owner, name = repo.lower().split("/", 1)
    return f"gh{repo_id}" if repo_id is not None else f"nm-{owner}__{name}"


def report_dir(repo, sha, key="0" * 12, repo_id=None):
    return os.path.join(fetch.home(), "reports", _slug(repo, repo_id), f"{sha[:12]}-{key[:12]}")


def report_id_of(out):
    return os.path.relpath(out, os.path.join(fetch.home(), "reports")).replace(os.sep, "/")


def write_outputs(report, out, receipt_bundle=None):
    """Write the four outputs into a private temporary folder, then swap it
    in: a reader never sees a half-written report."""
    parent = store.private_dir(os.path.dirname(os.path.abspath(out)))
    tmp = tempfile.mkdtemp(prefix=".tmp-", dir=parent)
    try:
        os.chmod(tmp, 0o700)
        files = {"report.json": json.dumps(report, ensure_ascii=False), "report.md": render.markdown(report),
                 "prompt.md": report["prompt"] + "\n", "index.html": render.html(report, PKG)}
        for fname, text in files.items():
            store.write_atomic(os.path.join(tmp, fname), text)
        expected = report.get("provenance", {}).get("external_receipts_sha256", [])
        bundle = receipt_bundle or {}
        if sorted(bundle) != expected:
            raise ValueError("external receipt bundle missing or mismatched")
        if expected:
            directory = store.private_dir(os.path.join(tmp, ".receipts"))
            for digest, blob in bundle.items():
                if not re.fullmatch(r"[0-9a-f]{64}", digest) or hashlib.sha256(blob).hexdigest() != digest:
                    raise ValueError("external receipt content digest mismatch")
                store.write_atomic(os.path.join(directory, digest + ".json"), blob)
        old = None
        if os.path.exists(out):
            old = out + f".old-{os.getpid()}-{threading.get_ident()}"
            os.replace(out, old)
        os.replace(tmp, out)
        if old:
            shutil.rmtree(old, ignore_errors=True)
    except BaseException:
        shutil.rmtree(tmp, ignore_errors=True)
        raise
    return out


def record(report, out):
    """Add the analysis to the index of past analyses (locked, atomic)."""
    reports = os.path.join(fetch.home(), "reports")
    path = os.path.join(reports, "index.json")
    prov = report.get("provenance", {})
    entry = {"id": report_id_of(out), "repo": report["repo"], "repo_id": prov.get("repo_id"),
             "sha": report["head"]["sha"], "short": report["head"]["short"], "date": report["head"]["date"],
             "subject": report["head"]["subject"], "ref": report["head"].get("ref"), "generated_at": report["generated_at"],
             "score": report["score"], "key": prov.get("key"), "tool": (prov.get("tool") or {}).get("digest"),
             "metrics": {k: report["metrics"][k] for k in ("modules", "critique", "eleve", "moyen", "orphelins", "cycles")},
             "languages": report["languages"], "dir": out}
    with _index_lock, store.file_lock(os.path.join(reports, ".index.lock")):
        items = [i for i in list_reports() if i["id"] != entry["id"]]
        items.insert(0, entry)
        store.write_atomic(path, json.dumps(items[:500], ensure_ascii=False, indent=1))
    return entry


def list_reports():
    path = os.path.join(fetch.home(), "reports", "index.json")
    if not os.path.exists(path):
        return []
    with open(path, encoding="utf-8") as handle:
        return json.load(handle)


def safe_report_dir(report_id):
    if not isinstance(report_id, str) or not REPORT_ID.fullmatch(report_id):
        raise KeyError(report_id)
    slug, leaf = report_id.split("/")
    if slug in (".", ".."):
        raise KeyError(report_id)
    root = os.path.realpath(os.path.join(fetch.home(), "reports"))
    parent = os.path.join(root, slug)
    path = os.path.join(parent, leaf)
    if os.path.islink(parent) or os.path.islink(path):
        raise KeyError(report_id)
    if os.path.commonpath((root, os.path.realpath(path))) != root:
        raise KeyError(report_id)
    return path


def load_report(report_id):
    path = os.path.join(safe_report_dir(report_id), "report.json")
    if os.path.islink(path) or not os.path.isfile(path):
        raise KeyError(report_id)
    with open(path, encoding="utf-8") as handle:
        return json.load(handle)


def _entry(report_id):
    safe_report_dir(report_id)
    entry = next((i for i in list_reports() if i.get("id") == report_id), None)
    if entry is None:
        raise KeyError(report_id)
    return entry


def _receipt_bundle_dir(report_id, report):
    expected = report.get("provenance", {}).get("external_receipts_sha256")
    if (not isinstance(expected, list) or not expected or len(expected) > 1000
            or not all(isinstance(d, str) and re.fullmatch(r"[0-9a-f]{64}", d) for d in expected)
            or expected != sorted(set(expected))):
        raise ValueError("missing or invalid external receipt identity")
    directory = os.path.join(safe_report_dir(report_id), ".receipts")
    if os.path.islink(directory) or not os.path.isdir(directory):
        raise ValueError("stored external receipt bundle missing; import the original receipts again")
    if sorted(os.listdir(directory)) != [d + ".json" for d in expected]:
        raise ValueError("stored external receipt roster mismatch")
    total = 0
    for digest in expected:
        p = os.path.join(directory, digest + ".json")
        if os.path.islink(p) or not os.path.isfile(p) or os.path.getsize(p) > 20_000_000:
            raise ValueError("unsafe stored external receipt")
        with open(p, "rb") as handle:
            blob = handle.read(20_000_001)
        total += len(blob)
        if total > 128 * 1024 * 1024 or hashlib.sha256(blob).hexdigest() != digest:
            raise ValueError("stored external receipt digest or budget mismatch")
    return directory, expected


def refresh_args(report_id):
    """Refresh the same repository/ref with the original history parameters."""
    entry = _entry(report_id)
    report = load_report(report_id)
    if (not isinstance(report, dict) or not isinstance(report.get("head"), dict)
            or report.get("repo") != entry["repo"] or report["head"].get("sha") != entry["sha"]):
        raise ValueError("stored report identity does not match the index")
    prov = report.get("provenance") or {}
    if not isinstance(prov, dict) or prov.get("repo_id") != entry.get("repo_id"):
        raise ValueError("stored GitHub identity does not match the index")
    repo = entry["repo"] + ("@" + entry["ref"] if entry.get("ref") else "")
    fetch.parse_spec(repo)
    params = prov.get("params") or {}
    if not isinstance(params, dict):
        raise ValueError("invalid stored report parameters")
    args = {"repo": repo, "weeks": max(0, min(26, int(params.get("weeks", 8)))), "force": True,
            "expected_repo_id": entry.get("repo_id"), "base": params.get("base")}
    external = prov.get("external_receipts_sha256")
    if external:
        _receipt_bundle_dir(report_id, report)
        args["receipt_report_id"] = report_id
    elif external is None and prov.get("receipts"):
        # Pre-bundle reports did not record external source selection. A
        # refresh is safe only when the former evidence is still in the profile.
        pdir = profile_dir(entry["repo"])
        managed, _ = evidence.load_receipts([os.path.join(pdir, "receipts")] if pdir else [],
                                             entry["repo"], entry.get("repo_id"), entry["sha"])
        if not set(prov["receipts"]) <= {r["id"] for r in managed}:
            raise ValueError("legacy report has external receipts; re-import them using --receipts before refresh")
    return args


def _revision_lock(repo, repo_id, sha):
    reports = store.private_dir(os.path.join(fetch.home(), "reports"))
    name = hashlib.sha256(f"{repo_id}:{repo.lower()}:{sha}".encode()).hexdigest()[:16]
    return store.file_lock(os.path.join(reports, ".locks", name + ".lock"))


def delete_report(report_id):
    """Delete one indexed analysis, never its repository cache or profile.
    Rename before committing the index; restore the report if that write fails.
    """
    first = _entry(report_id)
    reports = os.path.realpath(os.path.join(fetch.home(), "reports"))
    index = os.path.join(reports, "index.json")
    with _revision_lock(first["repo"], first.get("repo_id"), first["sha"]):
        with _index_lock, store.file_lock(os.path.join(reports, ".index.lock")):
            items = list_reports()
            entry = next((i for i in items if i.get("id") == report_id), None)
            if entry is None:
                raise KeyError(report_id)
            if (entry["repo"], entry.get("repo_id"), entry["sha"]) != (
                    first["repo"], first.get("repo_id"), first["sha"]):
                raise ValueError("report identity changed")
            path = safe_report_dir(report_id)
            tomb = None
            try:
                if os.path.lexists(path):
                    if not os.path.isdir(path):
                        raise ValueError("report path is not a directory")
                    saved = load_report(report_id)
                    if (not isinstance(saved, dict) or not isinstance(saved.get("head"), dict)
                            or saved.get("repo") != entry["repo"] or saved["head"].get("sha") != entry["sha"]):
                        raise ValueError("stored report identity does not match the index")
                    # Move only this exact report directory. Temporary sibling
                    # remains private and on the same filesystem for rollback.
                    tomb = tempfile.mkdtemp(prefix=".deleted-", dir=reports)
                    os.replace(path, os.path.join(tomb, "report"))
                store.write_atomic(index, json.dumps([i for i in items if i.get("id") != report_id],
                                                    ensure_ascii=False, indent=1))
            except BaseException:
                if tomb and os.path.isdir(os.path.join(tomb, "report")):
                    os.replace(os.path.join(tomb, "report"), path)
                if tomb:
                    shutil.rmtree(tomb, ignore_errors=True)
                raise
            if tomb:
                shutil.rmtree(tomb, ignore_errors=True)
    return True


def cached(repo, identity, sha, pdir, params):
    """Directory of a reusable report, or None. Reuse needs a known repository
    id: a repository renamed then recreated has another id, so it never gets
    its predecessor's reports from the name alone."""
    if not identity or identity.get("id") is None:
        return None, None
    key = store.cache_key(identity["id"], sha, store.tool_identity(), store.profile_digest(pdir), params)
    out = report_dir(repo, sha, key, identity["id"])
    path = os.path.join(out, "report.json")
    if os.path.exists(path):
        with open(path, encoding="utf-8") as handle:
            prov = json.load(handle).get("provenance", {})
        if prov.get("key") == key and prov.get("repo_id") == identity["id"] and prov.get("sha") == sha:
            return out, key
    return None, key


def analyze_repo(spec, base=None, weeks=8, progress=None, token=None, reuse=True, receipts_dirs=(), expected_repo_id=None, receipt_report_id=None):
    """Fetch `spec` (owner/repo[@ref] or URL) and analyze it. Reuses an
    existing report only when its provenance matches exactly."""
    say = progress or (lambda *_: None)
    owner, name, _ref = fetch.parse_spec(spec)
    identity = fetch.repo_identity(owner, name, token=token)
    if expected_repo_id is not None and (identity or {}).get("id") != expected_repo_id:
        raise ValueError("repository identity changed or could not be verified")
    gitdir, owner, name, sha, ref = fetch.fetch(spec, history_days=max(60, weeks * 7 + 30), token=token, progress=say,
                                                repo_id=(identity or {}).get("id"))
    repo = f"{owner}/{name}"
    pdir = profile_dir(repo)
    expected_receipts = None
    if receipt_report_id:
        if receipts_dirs:
            raise ValueError("cannot combine stored and new receipt selection")
        prior = load_report(receipt_report_id)
        if (prior.get("repo", "").lower() != repo.lower() or
                prior.get("provenance", {}).get("repo_id") != (identity or {}).get("id")):
            raise ValueError("stored receipt repository identity does not match")
        directory, expected_receipts = _receipt_bundle_dir(receipt_report_id, prior)
        receipts_dirs = (directory,)
    with _revision_lock(repo, (identity or {}).get("id"), sha):
        if reuse and not base and not receipts_dirs:
            out, _key = cached(repo, identity, sha, pdir, {"weeks": weeks, "base": None})
            if out:
                say("report already computed for this revision")
                report = load_report(report_id_of(out))
                return report, record(report, out)
        bundle = {}
        report = analyze_gitdir(gitdir, repo, sha, base=base, weeks=weeks, progress=say, ref=ref, identity=identity,
                                receipts_dirs=receipts_dirs, receipt_bundle=bundle)
        prov = report["provenance"]
        if expected_receipts is not None and sorted(bundle) != expected_receipts:
            raise ValueError("stored receipt selection changed during refresh")
        out = report_dir(repo, sha, prov["key"], prov["repo_id"])
        write_outputs(report, out, receipt_bundle=bundle)
        entry = record(report, out)
    say("done")
    return report, entry


def compare(spec_a, spec_b, token=None, progress=None):
    """Compare two revisions of the same repository (branch or PR against main)."""
    oa, na, _ = fetch.parse_spec(spec_a)
    ob, nb, _ = fetch.parse_spec(spec_b)
    if (oa.lower(), na.lower()) != (ob.lower(), nb.lower()):
        raise ValueError("both revisions must belong to the same repository")
    identity = fetch.repo_identity(oa, na, token=token)
    rid = (identity or {}).get("id")
    gitdir, owner, name, sha_a, _ = fetch.fetch(spec_a, token=token, progress=progress, repo_id=rid)
    _, _, _, sha_b, ref_b = fetch.fetch(spec_b, token=token, progress=progress, repo_id=rid)
    report = analyze_gitdir(gitdir, f"{owner}/{name}", sha_b, base=sha_a, weeks=0, progress=progress, ref=ref_b,
                            identity=identity)
    prov = report["provenance"]
    out = report_dir(report["repo"], sha_b, prov["key"], rid) + f"-vs-{sha_a[:7]}"
    write_outputs(report, out)
    return report, out
