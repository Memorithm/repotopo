"""Full pipeline: fetch, analysis of an exact revision, diff
against a base, history samples, HTML/JSON/Markdown report, and a
global prompt. Used by the command line, the web window and the MCP server."""

import datetime
import json
import os
import re
import threading

from . import analyze, extract, fetch, history, render, i18n
from . import issues as issues_mod
from . import layers as layers_mod
from . import overlays as overlays_mod

PKG = os.path.dirname(os.path.abspath(__file__))
PROFILES = os.path.join(os.path.dirname(PKG), "profiles")
DEFAULT_CONFIG = {"product_entries": [], "activity_days": 30, "giant_module_loc": 8000, "accepted": {}}
_index_lock = threading.Lock()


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


def pipeline(root, external, config, commits, pdir=None, full=True):
    raw = extract.extract(root)
    data = analyze.analyze(raw, external, config)
    idx = analyze.file_to_node(data)
    act = history.activity(commits, idx, analyze.node_of, days=config.get("activity_days", 30))
    lay = layers_mod.discover(raw, data, act)
    if full and pdir:
        ov = overlays_mod.load(root, pdir, data)
    else:
        ov = {"maps": [], "snapshots": [], "issues": []}
    found = issues_mod.build(data, act, lay, config, ov, root)
    return {"raw": raw, "data": data, "act": act, "layers": lay, "overlays": ov, "issues": found,
            "metrics": analyze.metrics(data, found)}


def at_revision(gitdir, rev, external, config, commits, pdir=None, full=True):
    tmp = history.checkout(gitdir, rev)
    try:
        return pipeline(tmp, external, config, commits, pdir=pdir, full=full)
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


def analyze_gitdir(gitdir, repo, sha, base=None, weeks=8, progress=None, ref=None):
    """Analyze the exact revision `sha` of a git repository (bare or not)."""
    say = progress or (lambda *_: None)
    history.sweep()
    sha = history.resolve(gitdir, sha)
    pdir, config, external = load_profile(repo)
    head = history.commit_info(gitdir, sha)
    head["pr"] = pr_number(head["subject"])
    head["ref"] = ref
    commits = history.log_files(gitdir, sha)
    say(f"analyzing {head['short']}")
    cur = at_revision(gitdir, sha, external, config, commits, pdir=pdir)

    base_rev = base or (commits[1]["sha"] if len(commits) > 1 else None)
    diff = None
    if base_rev:
        try:
            say(f"comparing with {base_rev[:12]}")
            b = at_revision(gitdir, base_rev, external, config, commits, pdir=pdir)
            info = history.commit_info(gitdir, base_rev)
            diff = {"base": info, **history.issue_diff(b["issues"], cur["issues"]),
                    **history.structure_diff(b["data"], cur["data"]), "base_metrics": b["metrics"]}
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
    return {
        "generated_at": datetime.datetime.now(datetime.timezone.utc).strftime("%Y-%m-%dT%H:%MZ"),
        "repo": repo, "head": head, "metrics": cur["metrics"], "score": health_score(cur["metrics"]),
        "issues": cur["issues"], "diff": diff, "history": series, "layers": cur["layers"],
        "maps": cur["overlays"]["maps"], "snapshots": cur["overlays"]["snapshots"],
        "profile": bool(pdir), "languages": cur["raw"].get("languages", {}), "files": cur["raw"].get("file_count", 0),
        "external": {"repos": external.get("repos", {}), "generated_at": external.get("generated_at")},
        "activity": {"since": cur["act"]["since"], "days": cur["act"]["days"], "recent": cur["act"]["recent"]},
        "graph": {k: cur["data"][k] for k in ("nodes", "edges", "targets", "crates", "sccs", "workflows", "research")},
        "statuses": analyze.STATUS_LABEL, "evidence": issues_mod.EVIDENCE, "prompt": prompt, "prompts": prompts,
    }


def report_dir(repo, sha):
    owner, name = repo.lower().split("/", 1)
    return os.path.join(fetch.home(), "reports", f"{owner}__{name}", sha[:12])


def write_outputs(report, out):
    os.makedirs(out, exist_ok=True)
    with open(os.path.join(out, "report.json"), "w", encoding="utf-8") as handle:
        json.dump(report, handle, ensure_ascii=False)
    with open(os.path.join(out, "report.md"), "w", encoding="utf-8") as handle:
        handle.write(render.markdown(report))
    with open(os.path.join(out, "prompt.md"), "w", encoding="utf-8") as handle:
        handle.write(report["prompt"] + "\n")
    with open(os.path.join(out, "index.html"), "w", encoding="utf-8") as handle:
        handle.write(render.html(report, PKG))
    return out


def record(report, out):
    """Add the analysis to the index of past analyses."""
    path = os.path.join(fetch.home(), "reports", "index.json")
    entry = {"id": f"{report['repo'].lower().replace('/', '__')}/{report['head']['sha'][:12]}", "repo": report["repo"],
             "sha": report["head"]["sha"], "short": report["head"]["short"], "date": report["head"]["date"],
             "subject": report["head"]["subject"], "ref": report["head"].get("ref"), "generated_at": report["generated_at"],
             "score": report["score"], "metrics": {k: report["metrics"][k] for k in ("modules", "critique", "eleve", "moyen", "orphelins", "cycles")},
             "languages": report["languages"], "dir": out}
    with _index_lock:
        items = list_reports()
        items = [i for i in items if i["id"] != entry["id"]]
        items.insert(0, entry)
        os.makedirs(os.path.dirname(path), exist_ok=True)
        tmp = path + ".tmp"
        with open(tmp, "w", encoding="utf-8") as handle:
            json.dump(items[:500], handle, ensure_ascii=False, indent=1)
        os.replace(tmp, path)
    return entry


def list_reports():
    path = os.path.join(fetch.home(), "reports", "index.json")
    if not os.path.exists(path):
        return []
    with open(path, encoding="utf-8") as handle:
        return json.load(handle)


def load_report(report_id):
    if not re.fullmatch(r"[a-z0-9._-]+__[a-z0-9._-]+/[0-9a-f]{7,40}", report_id or ""):
        raise KeyError(report_id)
    path = os.path.join(fetch.home(), "reports", report_id, "report.json")
    if not os.path.exists(path):
        raise KeyError(report_id)
    with open(path, encoding="utf-8") as handle:
        return json.load(handle)


def analyze_repo(spec, base=None, weeks=8, progress=None, token=None, reuse=True):
    """Fetch `spec` (owner/repo[@ref] or URL) and analyze it. Reuses an
    existing report for the same revision if `reuse`."""
    say = progress or (lambda *_: None)
    gitdir, owner, name, sha, ref = fetch.fetch(spec, history_days=max(60, weeks * 7 + 30), token=token, progress=say)
    repo = f"{owner}/{name}"
    out = report_dir(repo, sha)
    if reuse and not base and os.path.exists(os.path.join(out, "report.json")):
        say("report already computed for this revision")
        report = load_report(f"{owner.lower()}__{name.lower()}/{sha[:12]}")
        return report, record(report, out)
    report = analyze_gitdir(gitdir, repo, sha, base=base, weeks=weeks, progress=say, ref=ref)
    write_outputs(report, out)
    say("done")
    return report, record(report, out)


def compare(spec_a, spec_b, token=None, progress=None):
    """Compare two revisions of the same repository (branch or PR against main)."""
    oa, na, _ = fetch.parse_spec(spec_a)
    ob, nb, _ = fetch.parse_spec(spec_b)
    if (oa.lower(), na.lower()) != (ob.lower(), nb.lower()):
        raise ValueError("both revisions must belong to the same repository")
    gitdir, owner, name, sha_a, _ = fetch.fetch(spec_a, token=token, progress=progress)
    _, _, _, sha_b, ref_b = fetch.fetch(spec_b, token=token, progress=progress)
    report = analyze_gitdir(gitdir, f"{owner}/{name}", sha_b, base=sha_a, weeks=0, progress=progress, ref=ref_b)
    out = report_dir(report["repo"], sha_b) + f"-vs-{sha_a[:7]}"
    write_outputs(report, out)
    return report, out
