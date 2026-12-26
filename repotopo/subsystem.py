"""Prompt targeted at one subsystem (a package, a module prefix or a layer)
for a coding agent: its justified anomalies ranked by impact, its evidence
gaps and the entry paths that reach it."""

from . import i18n, paths
from .evidence import BREAK


def members(report, subsystem):
    """Module and target ids in the subsystem: package name, id prefix or layer id."""
    q = (subsystem or "").strip()
    layer = next((lay for lay in report.get("layers", {}).get("layers", []) if lay["id"].lower() == q.lower()), None)
    if layer:
        return set(layer["code"])
    out = set()
    for n in report["graph"]["nodes"]:
        if n["crate"] == q or n["id"] == q or n["id"].startswith(q + "::"):
            out.add(n["id"])
    for t in report["graph"]["targets"]:
        if t["crate"] == q or t["id"] == q:
            out.add(t["id"])
    return out


def prompt(report, subsystem, lang="en", limit=30):
    def T(key, **p):
        return i18n.t(key, lang, **p)

    mem = members(report, subsystem)
    if not mem:
        raise LookupError(f"unknown subsystem: {subsystem}")
    head = report["head"]
    lines = [T("prompt.intro", repo=report["repo"], short=head["short"], date=head["date"]), T("prompt.rules"), "",
             T("prompt.sub.scope", name=subsystem, n=len(mem)), ""]
    issues = [i18n.localize_issue(i, lang) for i in report["issues"] if not i.get("accepted") and i.get("node") in mem]
    issues.sort(key=lambda i: -i.get("impact", 0))
    lines.append(T("prompt.sub.issues", n=len(issues)))
    for i in issues[:limit]:
        where = f" (`{i['path']}`" + (T("prompt.line", line=i["line"]) if i.get("line") else "") + ")" if i.get("path") else ""
        lines.append(f"- {i['title']}{where}. {i['detail'] if isinstance(i['detail'], str) else ''} {i['fix']}".replace("  ", " "))
        for link in i.get("links", [])[:1]:
            lines.append(T("prompt.hypothesis", label=link["label"], path=link["path"], reasons="; ".join(link["reasons"]),
                           code=link["code"]))
    if not issues:
        lines.append(T("prompt.sub.none"))
    axes = (report.get("axes") or {}).get("nodes", {})
    untested = sorted(m for m in mem if axes.get(m, {}).get("tested", {}).get("s") == "absent")
    gated = sorted(m for m in mem if axes.get(m, {}).get("compiled", {}).get("s") in ("partial", "absent"))
    unobserved = [m for m in mem if m in axes and axes[m].get("observed", {}).get("s", "unknown") != "proven"]
    lines.append("")
    if untested:
        lines.append(T("prompt.sub.untested", mods=", ".join(f"`{m}`" for m in untested[:12])))
    if gated:
        lines.append(T("prompt.sub.gated", mods=", ".join(f"`{m}`" for m in gated[:12])))
    if unobserved:
        lines.append(T("prompt.sub.receipts", n=len(unobserved)))
    adj = paths.adjacency(report)
    shown = 0
    targets = [i["node"] for i in issues if i.get("node")] or sorted(mem)
    for entry in paths.entries(report)[:40]:
        if shown >= 3:
            break
        for dst in targets[:10]:
            found = paths.shortest(adj, entry, dst, k=1)
            if not found:
                continue
            p = found[0]
            hops = [paths.hop(report, a, b, "tested") for a, b in zip(p, p[1:])]
            brk = next((h for h in hops if h["state"] in BREAK), None)
            if shown == 0:
                lines += ["", T("prompt.sub.paths")]
            lines.append("- " + " → ".join(f"`{x}`" for x in p))
            if brk:
                lines.append(T("prompt.sub.break", a=brk["from"], b=brk["to"],
                               where=f"{brk['path']}:{brk['line']}" if brk["path"] else "?"))
            shown += 1
            break
    lines += ["", T("prompt.accepted"), T("prompt.end")]
    return "\n".join(lines).strip() + "\n"
