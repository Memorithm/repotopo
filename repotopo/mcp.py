"""Serveur MCP (JSON-RPC 2.0 sur stdio, bibliothèque standard seulement).

Déclaration côté client (Claude Code, `.mcp.json`) :

    {"mcpServers": {"repotopo": {"command": "python3", "args": ["-m", "repotopo", "mcp"],
                                 "cwd": "/chemin/vers/repotopo"}}}
"""

import json
import os
import sys
import traceback

from . import __version__, engine, fetch

PROTOCOL = "2025-06-18"

REPO = {"type": "string", "description": "Dépôt GitHub : owner/repo, owner/repo@ref ou URL github.com"}
TOOLS = [
    {"name": "analyze_repo", "description": "Récupère un dépôt GitHub et calcule son analyse topologique (modules, statuts, problèmes, liaisons proposées, couches, note de santé). Renvoie un résumé et l'emplacement du rapport HTML.",
     "inputSchema": {"type": "object", "properties": {"repo": REPO, "weeks": {"type": "integer", "minimum": 0, "maximum": 26, "default": 4, "description": "Semaines d'historique échantillonnées"},
                                                      "force": {"type": "boolean", "default": False, "description": "Recalculer même si la révision a déjà été analysée"}}, "required": ["repo"]}},
    {"name": "list_issues", "description": "Liste les problèmes de la dernière analyse d'un dépôt, filtrables par gravité et catégorie.",
     "inputSchema": {"type": "object", "properties": {"repo": REPO, "severity": {"type": "string", "enum": ["critique", "élevé", "moyen", "faible", "info"]},
                                                      "category": {"type": "string"}, "limit": {"type": "integer", "default": 30, "maximum": 200}}, "required": ["repo"]}},
    {"name": "suggest_links", "description": "Liaisons proposées (hypothèses à vérifier) pour raccorder les modules isolés à des points d'entrée lancés. Option : un module précis.",
     "inputSchema": {"type": "object", "properties": {"repo": REPO, "module": {"type": "string", "description": "Identifiant ou fragment de nom de module"},
                                                      "limit": {"type": "integer", "default": 20}}, "required": ["repo"]}},
    {"name": "get_prompt", "description": "Prompt global de correction (par lots, par gravité) prêt à donner à un agent de code.",
     "inputSchema": {"type": "object", "properties": {"repo": REPO}, "required": ["repo"]}},
    {"name": "get_layers", "description": "Familles de couches repérées automatiquement dans les noms du dépôt et leur état.",
     "inputSchema": {"type": "object", "properties": {"repo": REPO}, "required": ["repo"]}},
    {"name": "get_module", "description": "Fiche d'un module : statut, consommateurs, dépendances, problèmes.",
     "inputSchema": {"type": "object", "properties": {"repo": REPO, "module": {"type": "string"}}, "required": ["repo", "module"]}},
    {"name": "compare_revisions", "description": "Compare deux révisions d'un même dépôt (par exemple main et une branche ou pull/N/head) : problèmes introduits et résolus, changements de structure.",
     "inputSchema": {"type": "object", "properties": {"base": REPO, "head": REPO}, "required": ["base", "head"]}},
    {"name": "list_reports", "description": "Analyses déjà calculées sur cette machine.", "inputSchema": {"type": "object", "properties": {}}},
]


def _latest(repo):
    owner, name, ref = fetch.parse_spec(repo)
    key = f"{owner}/{name}".lower()
    for entry in engine.list_reports():
        if entry["repo"].lower() == key and (ref is None or entry.get("ref") == ref):
            return engine.load_report(entry["id"])
    raise LookupError(f"aucune analyse de {owner}/{name} : appeler d'abord analyze_repo")


def _summary(report, entry=None):
    m = report["metrics"]
    lines = [f"{report['repo']} @ {report['head']['short']} ({report['head']['date']}) — note de santé {report['score']}/100",
             f"{m['modules']} modules, {m['bins']} exécutables, {m['workflows']} workflows ; langages : "
             + ", ".join(f"{k} ({v})" for k, v in report.get("languages", {}).items()),
             f"Problèmes : {m['critique']} critiques, {m['eleve']} élevés, {m['moyen']} moyens, {m['faible']} faibles ; "
             f"{m['orphelins']} orphelins, {m['tests_seuls']} modules atteints seulement par des tests, {m['cycles']} cycles."]
    d = report.get("diff")
    if d:
        lines.append(f"Depuis {d['base']['short']} : {len(d['new'])} introduits, {len(d['resolved'])} résolus.")
    top = [i for i in report["issues"] if not i.get("accepted") and i["severity"] in ("critique", "élevé")][:8]
    if top:
        lines.append("Prioritaires :")
        lines += [f"- [{i['severity']}] {i['title']}" for i in top]
    if entry:
        lines.append("Rapport : " + os.path.join(entry["dir"], "index.html"))
    return "\n".join(lines)


def call(name, args):
    if name == "analyze_repo":
        report, entry = engine.analyze_repo(args["repo"], weeks=int(args.get("weeks", 4)), reuse=not args.get("force"),
                                            progress=lambda m: print(m, file=sys.stderr, flush=True))
        return _summary(report, entry), {"score": report["score"], "metrics": report["metrics"], "report": entry["id"]}
    if name == "list_reports":
        items = engine.list_reports()
        return "\n".join(f"{i['repo']} {i['short']} {i['date']} note {i['score']}" for i in items) or "aucune analyse", {"reports": items}
    if name == "compare_revisions":
        report, out = engine.compare(args["base"], args["head"], progress=lambda m: print(m, file=sys.stderr, flush=True))
        d = report.get("diff") or {"new": [], "resolved": []}
        text = [_summary(report), f"Rapport : {os.path.join(out, 'index.html')}", "Introduits :"]
        text += [f"- [{i['severity']}] {i['title']} — {i['fix']}" for i in d["new"]] or ["- aucun"]
        text += ["Résolus :"] + ([f"- {i['title']}" for i in d["resolved"]] or ["- aucun"])
        return "\n".join(text), {"new": d["new"], "resolved": d["resolved"]}
    report = _latest(args["repo"])
    if name == "list_issues":
        items = [i for i in report["issues"] if not i.get("accepted")]
        if args.get("severity"):
            items = [i for i in items if i["severity"] == args["severity"]]
        if args.get("category"):
            items = [i for i in items if args["category"].lower() in i["category"].lower()]
        items = items[: int(args.get("limit", 30))]
        text = "\n".join(f"[{i['severity']}] {i['category']} — {i['title']}\n  {i['detail']}\n  Correction : {i['fix']}"
                         + (f"\n  Fichier : {i['path']}" + (f":{i['line']}" if i.get("line") else "") if i.get("path") else "") for i in items)
        return text or "aucun problème", {"issues": items}
    if name == "suggest_links":
        q = (args.get("module") or "").lower()
        rows = [(i, link) for i in report["issues"] if not i.get("accepted") and i.get("node") and (not q or q in i["node"].lower()) for link in i["links"]]
        rows = rows[: int(args.get("limit", 20))]
        text = "\n".join(f"{i['node']} → {link['label']} (score {link['score']}, hypothèse) : {'; '.join(link['reasons'])}\n  {link['code']}" for i, link in rows)
        return text or "aucune liaison proposée", {"links": [dict(link, module=i["node"]) for i, link in rows]}
    if name == "get_prompt":
        return report["prompt"], None
    if name == "get_layers":
        state = {l["id"]: l["state"] for l in report["layers"].get("layers", [])}
        fams = report["layers"].get("families", [])
        text = "\n".join(f"{f['family']} : " + ", ".join(f"{m} ({state.get(m, '?')})" for m in f["members"]) for f in fams)
        return text or "aucune couche repérée", {"layers": report["layers"]}
    if name == "get_module":
        q = args["module"].lower()
        nodes = [n for n in report["graph"]["nodes"] + report["graph"]["targets"] if q == n["id"].lower()] or \
                [n for n in report["graph"]["nodes"] + report["graph"]["targets"] if q in n["id"].lower()]
        if not nodes:
            return f"module introuvable : {args['module']}", None
        n = nodes[0]
        iss = [i for i in report["issues"] if i.get("node") == n["id"]]
        uses = [b for a, b, _ in report["graph"]["edges"] if a == n["id"]] if "in_lib" in n else n.get("uses", [])
        users = sorted(set(n.get("in_lib", []) + n.get("in_x", []) + n.get("in_bin", []) + n.get("in_ex", []) + n.get("in_test", [])))
        text = (f"{n['id']} — {report['statuses'].get(n['status'], n['status'])}\nFichier : {n['path']} ({n['loc']} lignes)\n"
                f"Utilisé par ({len(users)}) : {', '.join(users[:20]) or 'personne'}\nUtilise ({len(uses)}) : {', '.join(uses[:20]) or 'rien'}\n"
                + ("Problèmes :\n" + "\n".join(f"- [{i['severity']}] {i['title']} — {i['fix']}" for i in iss) if iss else "Aucun problème."))
        return text, {"module": n, "issues": iss}
    raise LookupError(f"outil inconnu : {name}")


def handle(msg):
    method, mid = msg.get("method"), msg.get("id")
    if method == "initialize":
        return {"jsonrpc": "2.0", "id": mid, "result": {
            "protocolVersion": msg.get("params", {}).get("protocolVersion", PROTOCOL),
            "capabilities": {"tools": {"listChanged": False}},
            "serverInfo": {"name": "repotopo", "version": __version__},
            "instructions": "Analyse topologique de dépôts GitHub. Commencer par analyze_repo, puis list_issues, suggest_links ou get_prompt. Les liaisons proposées sont des hypothèses à vérifier dans le code."}}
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
        except Exception as err:  # noqa: BLE001 - l'erreur est rendue au client
            traceback.print_exc(file=sys.stderr)
            result = {"content": [{"type": "text", "text": f"{type(err).__name__}: {err}"}], "isError": True}
        return {"jsonrpc": "2.0", "id": mid, "result": result}
    if mid is None:
        return None  # notification
    return {"jsonrpc": "2.0", "id": mid, "error": {"code": -32601, "message": f"méthode inconnue : {method}"}}


def main():
    for line in sys.stdin:
        line = line.strip()
        if not line:
            continue
        try:
            msg = json.loads(line)
        except json.JSONDecodeError:
            out = {"jsonrpc": "2.0", "id": None, "error": {"code": -32700, "message": "JSON invalide"}}
        else:
            out = handle(msg)
        if out is not None:
            sys.stdout.write(json.dumps(out, ensure_ascii=False) + "\n")
            sys.stdout.flush()
