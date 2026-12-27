"""Rendering: standalone HTML page and Markdown summary."""

import json
import os

from . import i18n

LIBS = ["cytoscape.min.js", "layout-base.js", "cose-base.js", "cytoscape-fcose.js", "3d-force-graph.min.js"]
SEV_ICON = {"critique": "🟥", "élevé": "🟧", "moyen": "🟨", "faible": "⬜", "info": "ℹ️"}
METRIC_LABEL = [
    ("critique", "critical issues"), ("eleve", "high issues"), ("orphelins", "orphan modules"),
    ("tests_seuls", "modules reached only by tests"), ("jamais_lances", "binaries and examples with no launch reference found"),
    ("cycles", "cycles"), ("modules", "modules"),
]


def _link(repo, sha, path, line=None):
    if not path:
        return ""
    url = f"https://github.com/{repo}/blob/{sha}/{path}" + (f"#L{line}" if line else "")
    return f"[`{path}{':' + str(line) if line else ''}`]({url})"


def markdown(r):
    head, diff, m = r["head"], r.get("diff") or {}, r["metrics"]
    pr = f" (PR #{head['pr']})" if head.get("pr") else ""
    out = [f"## Topology analysis — {head['short']}{pr}", ""]
    new, resolved = diff.get("new", []), diff.get("resolved", [])
    if diff:
        base = diff["base"]["short"]
        if new or resolved:
            out.append(f"Compared with `{base}`: **{len(new)} issue(s) introduced**, {len(resolved)} resolved.")
        else:
            out.append(f"Compared with `{base}`: no issue introduced or resolved.")
        out.append("")
    if new:
        out.append("### Introduced by this merge")
        for i in new[:20]:
            out.append(f"- {SEV_ICON[i['severity']]} **{i['title']}** — {i['fix']} {_link(r['repo'], head['sha'], i.get('path'), i.get('line'))}")
            for link in i.get("links", [])[:1]:
                out.append(f"  - Proposed wiring (hypothesis): {link['label']} — {'; '.join(link['reasons'])}")
        if len(new) > 20:
            out.append(f"- … and {len(new) - 20} more")
        out.append("")
    if resolved:
        out.append("### Resolved")
        for i in resolved[:15]:
            out.append(f"- ✅ {i['title']}")
        out.append("")
    if diff:
        parts = []
        for key, label in (("modules_added", "modules added"), ("modules_removed", "modules removed"),
                           ("targets_added", "targets added"), ("flags_added", "flags added")):
            if diff.get(key):
                parts.append(f"{len(diff[key])} {label}")
        better = [c for c in diff.get("status_changes", []) if c["better"]]
        worse = [c for c in diff.get("status_changes", []) if not c["better"]]
        if better:
            parts.append(f"{len(better)} module(s) better wired")
        if worse:
            parts.append(f"{len(worse)} module(s) less wired")
        if parts:
            out += ["Structure: " + ", ".join(parts) + ".", ""]
    bm = diff.get("base_metrics", {})
    out.append("| Metric | Value | Change |")
    out.append("|---|---:|---:|")
    for key, label in METRIC_LABEL:
        delta = m[key] - bm[key] if key in bm else None
        out.append(f"| {label} | {m[key]} | {'' if delta is None else ('+' if delta > 0 else '') + str(delta) if delta else '='} |")
    out.append("")
    live = [i for i in r["issues"] if not i.get("accepted") and i["severity"] in ("critique", "élevé")]
    if live:
        out.append("<details><summary>Open critical and high issues</summary>\n")
        for i in live[:30]:
            out.append(f"- {SEV_ICON[i['severity']]} {i['title']} (since {i.get('since', '?')})")
        out.append("\n</details>")
    return "\n".join(out) + "\n"


def html(report, here):
    site = os.path.join(here, "site")
    with open(os.path.join(site, "template.html"), encoding="utf-8") as handle:
        page = handle.read()
    libs = []
    for lib in LIBS:
        with open(os.path.join(here, "vendor", lib), encoding="utf-8") as handle:
            libs.append("<script>\n" + handle.read().replace("</script", "<\\/script") + "\n</script>")
    scripts = []
    for name in ("i18n.js", "export.js", "layer_export.js", "path_export.js", "app.js", "operation.js", "code.js", "paths.js", "graph3d_flow.js", "graph3d.js", "r3.js", "studio.js"):
        with open(os.path.join(site, name), encoding="utf-8") as handle:
            scripts.append("<script>\n" + handle.read() + "\n</script>")
    data = json.dumps(report, ensure_ascii=False, separators=(",", ":")).replace("</", "<\\/")
    page = page.replace("<!--LIBS-->", "\n".join(libs))
    cats = json.dumps(i18n.catalogs(), ensure_ascii=False, separators=(",", ":")).replace("</", "<\\/")
    page = page.replace("<!--DATA-->", f"<script>window.TOPO={data};window.TOPO_I18N={cats};</script>")
    page = page.replace("<!--APP-->", "\n".join(scripts))
    page = page.replace("__TITLE__", f"{report['repo']} structure — {report['head']['short']}")
    return page
