"""MCP server (JSON-RPC 2.0 over stdio, standard library only).

Client declaration (Claude Code, `.mcp.json`):

    {"mcpServers": {"repotopo": {"command": "python3", "args": ["-m", "repotopo", "mcp"],
                                 "cwd": "/path/to/repotopo"}}}
"""

import json
import os
import sys
import traceback

from . import __version__, engine, fetch, i18n

PROTOCOL = "2025-06-18"

REPO = {"type": "string", "description": "GitHub repository: owner/repo, owner/repo@ref or a github.com URL"}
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
    {"name": "get_layers", "description": "Layer families detected automatically in the repository names, and their state.",
     "inputSchema": {"type": "object", "properties": {"repo": REPO}, "required": ["repo"]}},
    {"name": "get_module", "description": "Module sheet: status, consumers, dependencies, issues.",
     "inputSchema": {"type": "object", "properties": {"repo": REPO, "module": {"type": "string"}, "lang": LANG}, "required": ["repo", "module"]}},
    {"name": "compare_revisions", "description": "Compares two revisions of the same repository (for example main and a branch or pull/N/head): issues introduced and resolved, structure changes.",
     "inputSchema": {"type": "object", "properties": {"base": REPO, "head": REPO}, "required": ["base", "head"]}},
    {"name": "list_reports", "description": "Analyses already computed on this machine.", "inputSchema": {"type": "object", "properties": {}}},
]


def _latest(repo):
    owner, name, ref = fetch.parse_spec(repo)
    key = f"{owner}/{name}".lower()
    for entry in engine.list_reports():
        if entry["repo"].lower() == key and (ref is None or entry.get("ref") == ref):
            return engine.load_report(entry["id"])
    raise LookupError(f"no analysis of {owner}/{name}: call analyze_repo first")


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


def call(name, args):
    if name == "analyze_repo":
        report, entry = engine.analyze_repo(args["repo"], weeks=int(args.get("weeks", 4)), reuse=not args.get("force"),
                                            progress=lambda m: print(m, file=sys.stderr, flush=True))
        return _summary(report, entry), {"score": report["score"], "metrics": report["metrics"], "report": entry["id"]}
    if name == "list_reports":
        items = engine.list_reports()
        return "\n".join(f"{i['repo']} {i['short']} {i['date']} score {i['score']}" for i in items) or "no analysis", {"reports": items}
    if name == "compare_revisions":
        report, out = engine.compare(args["base"], args["head"], progress=lambda m: print(m, file=sys.stderr, flush=True))
        d = report.get("diff") or {"new": [], "resolved": []}
        text = [_summary(report), f"Report: {os.path.join(out, 'index.html')}", "Introduced:"]
        text += [f"- [{i['severity']}] {i['title']} — {i['fix']}" for i in d["new"]] or ["- none"]
        text += ["Resolved:"] + ([f"- {i['title']}" for i in d["resolved"]] or ["- none"])
        return "\n".join(text), {"new": d["new"], "resolved": d["resolved"]}
    report = _latest(args["repo"])
    lang = args.get("lang") if args.get("lang") in i18n.LANGS else i18n.DEFAULT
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
