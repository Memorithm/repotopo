"""MCP server (JSON-RPC 2.0 over stdio, standard library only).

Typed tools: every read tool declares an `outputSchema` and returns
`structuredContent`, so an agent (Claude, GPT…) gets fields,
not prose to parse. Access rules: a private repository is fetched only with
the `GITHUB_TOKEN`/`REPOTOPO_GITHUB_TOKEN` of the server's own environment,
which is never stored, logged or returned; no tool takes a token argument.
Reports are found by the repository's immutable GitHub id, never by its
name alone; pass `report` (an id from `list_reports`) when offline.

Client declaration (Claude Code, `.mcp.json`):

    {"mcpServers": {"repotopo": {"command": "python3", "args": ["-m", "repotopo", "mcp"],
                                 "cwd": "/path/to/repotopo"}}}
"""

import json
import os
import sys
import traceback

from . import __version__, engine, evidence, fetch, i18n, paths, subsystem

PROTOCOL = "2025-06-18"

REPO = {"type": "string", "description": "GitHub repository: owner/repo, owner/repo@ref or a github.com URL"}
REPORT = {"type": "string", "description": "Report id from list_reports (exact report; needed when the GitHub API is unreachable)"}
AXIS = {"type": "string", "enum": list(evidence.AXES), "default": "observed",
        "description": "Evidence axis used to find the break of each path"}
STATE = {"type": "string", "enum": list(evidence.STATES)}
AXES_OBJ = {"type": "object", "properties": {a: {"type": "object", "properties": {"s": STATE, "why": {}, "ref": {"type": "object"}}}
                                             for a in evidence.AXES}}
HOP = {"type": "object", "properties": {"from": {"type": "string"}, "to": {"type": "string"},
                                         "path": {"type": ["string", "null"]}, "line": {"type": ["integer", "null"]},
                                         "how": {"type": ["string", "null"]}, "state": STATE, "axes": AXES_OBJ},
       "required": ["from", "to", "state"]}
ISSUE = {"type": "object", "properties": {
    "key": {"type": "string"}, "severity": {"type": "string"}, "category": {"type": "string"}, "cat": {"type": "string"},
    "title": {"type": "string"}, "detail": {"type": "string"}, "fix": {"type": "string"},
    "path": {"type": ["string", "null"]}, "line": {"type": ["integer", "null"]}, "node": {"type": ["string", "null"]},
    "impact": {"type": "number"}, "impact_why": {"type": "array"}, "axes": AXES_OBJ,
    "links": {"type": "array", "description": "wiring hypotheses, never proof"}},
    "required": ["key", "severity", "title", "impact"]}
LANG = {"type": "string", "enum": list(i18n.LANGS), "default": "en", "description": "Language of the texts (en, fr, ja, ko)"}
TOOLS = [
    {"name": "analyze_repo", "description": "Fetches a GitHub repository and computes its topology analysis (modules, statuses, issues, proposed links, layers, health score). Returns a summary and the location of the HTML report.",
     "inputSchema": {"type": "object", "properties": {"repo": REPO, "weeks": {"type": "integer", "minimum": 0, "maximum": 26, "default": 4, "description": "Weeks of history sampled"},
                                                      "force": {"type": "boolean", "default": False, "description": "Recompute even if the revision was already analyzed"}}, "required": ["repo"]}},
    {"name": "list_issues", "description": "Lists the issues of the latest analysis of a repository, filterable by severity (critique = critical, élevé = high, moyen = medium, faible = low, info) and category.",
     "inputSchema": {"type": "object", "properties": {"repo": REPO, "severity": {"type": "string", "enum": ["critique", "élevé", "moyen", "faible", "info"]},
                                                      "category": {"type": "string"}, "limit": {"type": "integer", "default": 30, "maximum": 200}, "lang": LANG}, "required": ["repo"]}},
    {"name": "suggest_links", "description": "Proposed links (hypotheses to check) to wire isolated modules to launched entry points. Option: one module.",
     "inputSchema": {"type": "object", "properties": {"repo": REPO, "module": {"type": "string", "description": "Module id or name fragment"},
                                                      "limit": {"type": "integer", "default": 20}, "lang": LANG}, "required": ["repo"]}},
    {"name": "get_prompt", "description": "Global fix prompt (in batches, by severity) ready to give to a coding agent.",
     "inputSchema": {"type": "object", "properties": {"repo": REPO, "lang": LANG}, "required": ["repo"]}},
    {"name": "get_layers", "description": "Layer families detected automatically in repository names and their static reachability state (not proof of execution).",
     "inputSchema": {"type": "object", "properties": {"repo": REPO}, "required": ["repo"]}},
    {"name": "get_module", "description": "Module sheet: status, consumers, dependencies, issues.",
     "inputSchema": {"type": "object", "properties": {"repo": REPO, "module": {"type": "string"}, "lang": LANG}, "required": ["repo", "module"]}},
    {"name": "compare_revisions", "description": "Compares two revisions of the same repository (for example main and a branch or pull/N/head): issues introduced and resolved, structure changes.",
     "inputSchema": {"type": "object", "properties": {"base": REPO, "head": REPO}, "required": ["base", "head"]}},
    {"name": "list_reports", "description": "Analyses already computed on this machine.", "inputSchema": {"type": "object", "properties": {}}},
    {"name": "get_paths", "description": "Paths from an entry point (executable or module) to an answer module, with every hop's code location and six evidence axes (declared, compiled, tested, observed, decision, efficacy), and the first hop not proven on the chosen axis (the break).",
     "inputSchema": {"type": "object", "properties": {"repo": REPO, "report": REPORT,
                                                      "from": {"type": "string", "description": "Entry id or name (e.g. bin:crate:name); default: best entry reaching `to`"},
                                                      "to": {"type": "string", "description": "Target module id or name; default: profile responses"},
                                                      "axis": AXIS, "max_paths": {"type": "integer", "minimum": 1, "maximum": 20, "default": 5}},
                     "required": []},
     "outputSchema": {"type": "object", "properties": {
         "from": {"type": "string"}, "to": {"type": "string"}, "axis": {"type": "string"},
         "paths": {"type": "array", "items": {"type": "object", "properties": {
             "nodes": {"type": "array", "items": {"type": "string"}}, "hops": {"type": "array", "items": HOP},
             "break": {"type": ["integer", "null"]}, "length": {"type": "integer"}}, "required": ["nodes", "hops", "break"]}}},
         "required": ["from", "to", "axis", "paths"]}},
    {"name": "list_anomalies", "description": "Anomalies ranked by real impact (severity, product path, dependents, entry points, recent work, tests, receipts), each with its justification: code location, detail, impact breakdown and the evidence axes of its module. Filter by severity, category or subsystem.",
     "inputSchema": {"type": "object", "properties": {"repo": REPO, "report": REPORT,
                                                      "severity": {"type": "string", "enum": ["critique", "élevé", "moyen", "faible", "info"]},
                                                      "category": {"type": "string", "description": "category id (cat), e.g. orphan_module"},
                                                      "subsystem": {"type": "string", "description": "package, module prefix or layer id"},
                                                      "limit": {"type": "integer", "default": 30, "maximum": 200}, "lang": LANG}},
     "outputSchema": {"type": "object", "properties": {"repo": {"type": "string"}, "sha": {"type": "string"},
                                                       "anomalies": {"type": "array", "items": ISSUE}},
                      "required": ["repo", "sha", "anomalies"]}},
    {"name": "diff_revisions", "description": "Differences between the analysed revision and its base (or two given revisions): links added and removed, evidence axis changes, issues introduced and resolved, module status changes.",
     "inputSchema": {"type": "object", "properties": {"repo": REPO, "report": REPORT,
                                                      "base": {"type": "string", "description": "owner/repo@ref to compare against (computes a new comparison)"},
                                                      "head": {"type": "string", "description": "owner/repo@ref (with base)"}, "lang": LANG}},
     "outputSchema": {"type": "object", "properties": {
         "base": {"type": ["string", "null"]}, "head": {"type": "string"},
         "edges_added": {"type": "array", "items": {"type": "array", "items": {"type": "string"}}},
         "edges_removed": {"type": "array", "items": {"type": "array", "items": {"type": "string"}}},
         "evidence_changes": {"type": "array", "items": {"type": "object", "properties": {
             "id": {"type": "string"}, "kind": {"type": "string"}, "axis": {"type": "string"}, "from": STATE, "to": STATE}}},
         "status_changes": {"type": "array"}, "introduced": {"type": "array", "items": ISSUE},
         "resolved": {"type": "array", "items": ISSUE}},
         "required": ["head", "edges_added", "edges_removed", "evidence_changes"]}},
    {"name": "get_subsystem_prompt", "description": "Prompt targeted at one subsystem (package, module prefix or layer id) for a coding agent: its justified anomalies ranked by impact, its evidence gaps and the entry paths that reach it.",
     "inputSchema": {"type": "object", "properties": {"repo": REPO, "report": REPORT, "subsystem": {"type": "string"}, "lang": LANG},
                     "required": ["subsystem"]},
     "outputSchema": {"type": "object", "properties": {"subsystem": {"type": "string"}, "members": {"type": "integer"},
                                                       "prompt": {"type": "string"}}, "required": ["subsystem", "prompt"]}},
    {"name": "get_evidence", "description": "The six evidence axes of a module, executable or link (`a>b`), with their sources (code line, workflow line, receipt with SHA, entry point and run).",
     "inputSchema": {"type": "object", "properties": {"repo": REPO, "report": REPORT, "id": {"type": "string"}}, "required": ["id"]},
     "outputSchema": {"type": "object", "properties": {"id": {"type": "string"}, "kind": {"type": "string"}, "axes": AXES_OBJ,
                                                       "receipts": {"type": "array"}}, "required": ["id", "axes"]}},
]
for _tool in TOOLS:
    if _tool["name"] in ("list_issues", "suggest_links", "get_prompt", "get_layers", "get_module"):
        _tool["inputSchema"]["properties"]["report"] = REPORT
        _tool["inputSchema"]["required"] = [r for r in _tool["inputSchema"].get("required", []) if r != "repo"]


def _latest(repo=None, report=None):
    """The latest report of a repository, found by its immutable GitHub id
    (a repository renamed then recreated under the same name has another
    id). Offline, pass an explicit `report` id instead."""
    if report:
        return engine.load_report(report)
    if not repo:
        raise LookupError("give repo or report")
    owner, name, ref = fetch.parse_spec(repo)
    identity = fetch.repo_identity(owner, name)
    if identity is None:
        raise LookupError(f"cannot confirm the GitHub id of {owner}/{name}; pass report (see list_reports)")
    for entry in engine.list_reports():
        if entry.get("repo_id") == identity["id"] and (ref is None or entry.get("ref") == ref):
            return engine.load_report(entry["id"])
    raise LookupError(f"no analysis of {owner}/{name} (id {identity['id']}): call analyze_repo first")


def _summary(report, entry=None):
    m = report["metrics"]
    lines = [f"{report['repo']} @ {report['head']['short']} ({report['head']['date']}) — health score {report['score']}/100",
             f"{m['modules']} modules, {m['bins']} executables, {m['workflows']} workflows; languages: "
             + ", ".join(f"{k} ({v})" for k, v in report.get("languages", {}).items()),
             f"Issues: {m['critique']} critical, {m['eleve']} high, {m['moyen']} medium, {m['faible']} low; "
             f"{m['orphelins']} orphans, {m['tests_seuls']} modules reached only by tests, {m['cycles']} cycles."]
    d = report.get("diff")
    if d:
        lines.append(f"Since {d['base']['short']}: {len(d['new'])} introduced, {len(d['resolved'])} resolved.")
    top = [i for i in report["issues"] if not i.get("accepted") and i["severity"] in ("critique", "élevé")][:8]
    if top:
        lines.append("Priority:")
        lines += [f"- [{i['severity']}] {i['title']}" for i in top]
    if entry:
        lines.append("Report: " + os.path.join(entry["dir"], "index.html"))
    return "\n".join(lines)


def full_axes(ax):
    return {a: ax.get(a, {"s": "unknown", "why": {"k": f"ev.{a}.none"}}) for a in evidence.AXES}


def call(name, args):
    if name == "analyze_repo":
        report, entry = engine.analyze_repo(args["repo"], weeks=int(args.get("weeks", 4)), reuse=not args.get("force"),
                                            progress=lambda m: print(m, file=sys.stderr, flush=True))
        return _summary(report, entry), {"score": report["score"], "metrics": report["metrics"], "report": entry["id"]}
    if name == "list_reports":
        items = engine.list_reports()
        return "\n".join(f"{i['id']}  {i['repo']} {i['short']} {i['date']} score {i['score']}" for i in items) or "no analysis", {"reports": items}
    if name == "compare_revisions":
        report, out = engine.compare(args["base"], args["head"], progress=lambda m: print(m, file=sys.stderr, flush=True))
        d = report.get("diff") or {"new": [], "resolved": []}
        text = [_summary(report), f"Report: {os.path.join(out, 'index.html')}", "Introduced:"]
        text += [f"- [{i['severity']}] {i['title']} — {i['fix']}" for i in d["new"]] or ["- none"]
        text += ["Resolved:"] + ([f"- {i['title']}" for i in d["resolved"]] or ["- none"])
        return "\n".join(text), {"new": d["new"], "resolved": d["resolved"]}
    if name == "diff_revisions" and args.get("base") and args.get("head"):
        report, _out = engine.compare(args["base"], args["head"], progress=lambda m: print(m, file=sys.stderr, flush=True))
    else:
        report = _latest(args.get("repo"), args.get("report"))
    lang = args.get("lang") if args.get("lang") in i18n.LANGS else i18n.DEFAULT
    axes = report.get("axes") or {}

    def with_axes(i):
        out = i18n.localize_issue(i, lang)
        if i.get("node"):
            out["axes"] = full_axes(axes.get("nodes", {}).get(i["node"], {}))
        return out

    if name == "get_paths":
        dst = args.get("to") or (report.get("responses") or [None])[0]
        if not dst:
            raise LookupError("give `to` (no responses declared in the profile)")
        axis = args.get("axis") if args.get("axis") in evidence.AXES else "observed"
        k = max(1, min(20, int(args.get("max_paths", 5))))
        if args.get("from"):
            res = paths.find(report, args["from"], dst, axis=axis, k=k)
        else:
            res = None
            for entry in paths.entries(report):
                res = paths.find(report, entry, dst, axis=axis, k=k)
                if res["paths"]:
                    break
            if res is None:
                raise LookupError("no entry point in this report")
        lines = [f"{res['from']} → {res['to']} ({axis}): {len(res['paths'])} path(s)"]
        for p in res["paths"]:
            lines.append(" → ".join(p["nodes"]))
            if p["break"] is not None:
                h = p["hops"][p["break"]]
                lines.append(f"  break: {h['from']} → {h['to']} ({h['state']}) at {h['path']}:{h['line']}")
        return "\n".join(lines), res
    if name == "list_anomalies":
        items = [i for i in report["issues"] if not i.get("accepted")]
        if args.get("severity"):
            items = [i for i in items if i["severity"] == args["severity"]]
        if args.get("category"):
            items = [i for i in items if i.get("cat") == args["category"]]
        if args.get("subsystem"):
            mem = subsystem.members(report, args["subsystem"])
            items = [i for i in items if i.get("node") in mem]
        items = sorted(items, key=lambda i: -i.get("impact", 0))[: int(args.get("limit", 30))]
        out = [with_axes(i) for i in items]
        text = "\n".join(f"[{i['impact']}] {i['title']}\n  {i['detail']}\n  Fix: {i['fix']}"
                         + (f"\n  File: {i['path']}" + (f":{i['line']}" if i.get("line") else "") if i.get("path") else "")
                         for i in out)
        return text or "no anomaly", {"repo": report["repo"], "sha": report["head"]["sha"], "anomalies": out}
    if name == "diff_revisions":
        d = report.get("diff") or {}
        res = {"base": (d.get("base") or {}).get("sha"), "head": report["head"]["sha"],
               "edges_added": d.get("edges_added", []), "edges_removed": d.get("edges_removed", []),
               "evidence_changes": d.get("evidence_changes", []), "status_changes": d.get("status_changes", []),
               "introduced": [with_axes(i) for i in d.get("new", [])], "resolved": [with_axes(i) for i in d.get("resolved", [])]}
        text = (f"{report['repo']} {(res['base'] or '?')[:12]} → {res['head'][:12]}: +{len(res['edges_added'])} / "
                f"-{len(res['edges_removed'])} links, {len(res['evidence_changes'])} evidence changes, "
                f"{len(res['introduced'])} introduced, {len(res['resolved'])} resolved")
        return text, res
    if name == "get_subsystem_prompt":
        text = subsystem.prompt(report, args["subsystem"], lang)
        return text, {"subsystem": args["subsystem"], "members": len(subsystem.members(report, args["subsystem"])), "prompt": text}
    if name == "get_evidence":
        q = args["id"]
        if ">" in q:
            kind, ax = "edge", axes.get("edges", {}).get(q)
        else:
            q = paths.resolve_id(report, q) or q
            kind, ax = "node", axes.get("nodes", {}).get(q)
        if ax is None:
            raise LookupError(f"unknown id: {args['id']}")
        full = full_axes(ax)
        ids = {v.get("ref", {}).get("receipt") for v in full.values() if isinstance(v.get("ref"), dict)}
        recs = [r for r in axes.get("receipts", []) if r["id"] in ids]
        text = "\n".join(f"{a}: {v['s']}" + (f" ({i18n.render(v['why'], lang)})" if v.get("why") else "") for a, v in full.items())
        return f"{q}\n{text}", {"id": q, "kind": kind, "axes": full, "receipts": recs}
    if name == "list_issues":
        items = [i18n.localize_issue(i, lang) for i in report["issues"] if not i.get("accepted")]
        if args.get("severity"):
            items = [i for i in items if i["severity"] == args["severity"]]
        if args.get("category"):
            items = [i for i in items if args["category"].lower() in i["category"].lower()]
        items = items[: int(args.get("limit", 30))]
        text = "\n".join(f"[{i['severity']}] {i['category']} — {i['title']}\n  {i['detail']}\n  Fix: {i['fix']}"
                         + (f"\n  File: {i['path']}" + (f":{i['line']}" if i.get("line") else "") if i.get("path") else "") for i in items)
        return text or "no issue", {"issues": items}
    if name == "suggest_links":
        q = (args.get("module") or "").lower()
        rows = [(i, link) for i in map(lambda x: i18n.localize_issue(x, lang), report["issues"]) if not i.get("accepted") and i.get("node") and (not q or q in i["node"].lower()) for link in i["links"]]
        rows = rows[: int(args.get("limit", 20))]
        text = "\n".join(f"{i['node']} → {link['label']} (score {link['score']}, hypothesis) : {'; '.join(link['reasons'])}\n  {link['code']}" for i, link in rows)
        return text or "no proposed link", {"links": [dict(link, module=i["node"]) for i, link in rows]}
    if name == "get_prompt":
        return (report.get("prompts") or {}).get(lang) or report["prompt"], None
    if name == "get_layers":
        state = {l["id"]: l["state"] for l in report["layers"].get("layers", [])}
        fams = report["layers"].get("families", [])
        text = "\n".join(f"{f['family']}: " + ", ".join(f"{m} ({state.get(m, '?')})" for m in f["members"]) for f in fams)
        return text or "no layer detected", {"layers": report["layers"]}
    if name == "get_module":
        q = args["module"].lower()
        nodes = [n for n in report["graph"]["nodes"] + report["graph"]["targets"] if q == n["id"].lower()] or \
                [n for n in report["graph"]["nodes"] + report["graph"]["targets"] if q in n["id"].lower()]
        if not nodes:
            return f"module not found: {args['module']}", None
        n = nodes[0]
        iss = [i18n.localize_issue(i, lang) for i in report["issues"] if i.get("node") == n["id"]]
        uses = [b for a, b, _ in report["graph"]["edges"] if a == n["id"]] if "in_lib" in n else n.get("uses", [])
        users = sorted(set(n.get("in_lib", []) + n.get("in_x", []) + n.get("in_bin", []) + n.get("in_ex", []) + n.get("in_test", [])))
        text = (f"{n['id']} — {report['statuses'].get(n['status'], n['status'])}\nFile: {n['path']} ({n['loc']} lines)\n"
                f"Used by ({len(users)}): {', '.join(users[:20]) or 'nobody'}\nUses ({len(uses)}): {', '.join(uses[:20]) or 'nothing'}\n"
                + ("Issues:\n" + "\n".join(f"- [{i['severity']}] {i['title']} — {i['fix']}" for i in iss) if iss else "No issue."))
        return text, {"module": n, "issues": iss}
    raise LookupError(f"unknown tool: {name}")


def handle(msg):
    method, mid = msg.get("method"), msg.get("id")
    if method == "initialize":
        return {"jsonrpc": "2.0", "id": mid, "result": {
            "protocolVersion": msg.get("params", {}).get("protocolVersion", PROTOCOL),
            "capabilities": {"tools": {"listChanged": False}},
            "serverInfo": {"name": "repotopo", "version": __version__},
            "instructions": "Topology analysis of GitHub repositories. Start with analyze_repo, then list_issues, suggest_links or get_prompt. Proposed links are hypotheses to check in the code."}}
    if method == "ping":
        return {"jsonrpc": "2.0", "id": mid, "result": {}}
    if method == "tools/list":
        return {"jsonrpc": "2.0", "id": mid, "result": {"tools": TOOLS}}
    if method == "tools/call":
        params = msg.get("params") or {}
        try:
            text, structured = call(params.get("name"), params.get("arguments") or {})
            result = {"content": [{"type": "text", "text": text}], "isError": False}
            if structured is not None:
                result["structuredContent"] = structured
        except (LookupError, ValueError, fetch.FetchError) as err:
            result = {"content": [{"type": "text", "text": str(err)}], "isError": True}
        except Exception as err:  # noqa: BLE001 - the error is returned to the client
            traceback.print_exc(file=sys.stderr)
            result = {"content": [{"type": "text", "text": f"{type(err).__name__}: {err}"}], "isError": True}
        return {"jsonrpc": "2.0", "id": mid, "result": result}
    if mid is None:
        return None  # notification
    return {"jsonrpc": "2.0", "id": mid, "error": {"code": -32601, "message": f"unknown method: {method}"}}


def main():
    for line in sys.stdin:
        line = line.strip()
        if not line:
            continue
        try:
            msg = json.loads(line)
        except json.JSONDecodeError:
            out = {"jsonrpc": "2.0", "id": None, "error": {"code": -32700, "message": "invalid JSON"}}
        else:
            out = handle(msg)
        if out is not None:
            sys.stdout.write(json.dumps(out, ensure_ascii=False) + "\n")
            sys.stdout.flush()
