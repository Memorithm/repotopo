"""Detected problems, fix suggestions and wiring suggestions
(where to plug in an isolated module or layer)."""

import collections
import os
import re

from .i18n import M, render, t as tr

SEVERITIES = ["critique", "élevé", "moyen", "faible", "info"]
COMMON_WORDS = {"py", "js", "ts", "go", "pkg", "cmd", "internal", "index", "init", "utils", "util", "core", "mod", "lib", "src", "rs", "the", "of", "v1", "v2", "bin", "main", "test", "tests", "and"}


def words(name):
    return {w for w in re.split(r"[^a-z0-9]+", name.lower()) if w and w not in COMMON_WORDS and len(w) > 1}


def _ident(crate):
    return crate.replace("-", "_")


def _fn_items(node):
    items = [i for i in node.get("items", []) if " " in i]
    fns = [i.split(" ", 1)[1] for i in items if i.startswith("fn ")]
    types = [i.split(" ", 1)[1] for i in items if not i.startswith("fn ")]
    return fns, types


def import_line(lang, m, items, same=False):
    crate, name = m["crate"], m["name"]
    if lang == "python":
        return f"from {crate}.{name} import {', '.join(items)}"
    if lang == "javascript":
        return f"import {{ {', '.join(items)} }} from '{crate}/{name}';"
    if lang == "go":
        return f'import "{crate}/{name}"' if name != "." else f'import "{crate}"'
    prefix = "crate" if same else _ident(crate)
    return f"use {prefix}::{name}::{{{', '.join(items)}}};"


def smoke_command(t, crate):
    """Smoke-test command, suggesting `--help` only when help really exists."""
    lang = crate.get("lang", "rust")
    helps = "--help" in t.get("flags", []) or any(d in crate.get("ext", []) for d in ("clap", "argh", "structopt", "click", "typer", "commander", "yargs", "cobra"))
    if lang == "rust":
        base = f"cargo run -p {t['crate']} --{t['kind']} {t['name']} --"
    elif lang == "python":
        base = f"python {t['path']}"
    elif lang == "go":
        base = f"go run ./{os.path.dirname(t['path'])}"
    else:
        base = f"node {t['path']}"
    if helps:
        return f"`{base} --help`"
    known = ", ".join(f"`{f}`" for f in t.get("flags", [])[:4])
    if known:
        return M("smoke.nohelp_flags", base=base, flags=known)
    return M("smoke.nohelp", base=base)


EVIDENCE_KEYS = ("statique", "invocation", "contribution", "efficacite")
EVIDENCE = {k: tr(f"evidence.{k}") for k in EVIDENCE_KEYS}


class Linker:
    """Suggests where an isolated module could be wired in."""

    def __init__(self, data, act):
        self.nodes = {n["id"]: n for n in data["nodes"]}
        self.targets = {t["id"]: t for t in data["targets"]}
        self.uses = collections.defaultdict(set)
        for a, b, _ in data["edges"]:
            self.uses[a].add(b)
        for t in data["targets"]:
            self.uses[t["id"]] |= set(t["uses"])
        self.hosts = [t["id"] for t in data["targets"] if t["kind"] in ("bin", "example") and t["status"] in ("produit", "workflow")]
        self.hosts += [n["id"] for n in data["nodes"] if n["status"] == "produit"]
        self.lang = {c["id"]: c.get("lang", "rust") for c in data["crates"]}
        self.co = collections.Counter()
        for (a, b), n in act["cochange"].items():
            self.co[(a, b)] = n
            self.co[(b, a)] = n

    def label(self, hid):
        if hid in self.targets:
            t = self.targets[hid]
            return f"{t['kind']} `{t['name']}`", t["path"]
        n = self.nodes[hid]
        return f"module `{hid}`", n["path"]

    def suggest(self, mid, k=2):
        m = self.nodes[mid]
        mu = self.uses[mid]
        mw = words(m["name"])
        out = []
        # A host the module already depends on (even indirectly) would create
        # a cycle: skip it.
        deps, stack = set(), list(mu)
        while stack:
            x = stack.pop()
            if x not in deps:
                deps.add(x)
                stack.extend(self.uses[x])
        for hid in self.hosts:
            if hid == mid or hid in deps:
                continue
            reasons, score = [], 0.0
            hu = self.uses[hid]
            if mu:
                shared = mu & hu
                if shared:
                    score += 2.0 * len(shared) / len(mu)
                    reasons.append(M("reason.shared", n=len(shared), total=len(mu)))
            co = self.co.get((mid, hid), 0)
            if co:
                score += min(3.0, 1.0 * co)
                reasons.append(M("reason.cochange", n=co))
            hname = self.targets[hid]["name"] if hid in self.targets else self.nodes[hid]["name"]
            common = mw & words(hname)
            if common:
                score += 2.0 * len(common) / max(1, len(mw))
                reasons.append(M("reason.name", words=", ".join(sorted(common))))
            hcrate = self.targets[hid]["crate"] if hid in self.targets else self.nodes[hid]["crate"]
            if hcrate == m["crate"] and score > 0:
                score += 0.3
            if hid in self.nodes:
                score *= 0.7  # a launched entry point beats an intermediate module
            if score >= 0.8:
                out.append((round(score, 2), hid, reasons))
        out.sort(key=lambda x: (-x[0], x[1]))
        result = []
        fns, types = _fn_items(m)
        lang = self.lang.get(m["crate"], "rust")
        for score, hid, reasons in out[:k]:
            label, path = self.label(hid)
            hcrate = self.targets[hid]["crate"] if hid in self.targets else self.nodes[hid]["crate"]
            items = (fns[:2] + types[:1]) or ["…"]
            code = import_line(lang, m, items, same=(hcrate == m["crate"] and hid in self.nodes))
            result.append({"host": hid, "label": label, "path": path, "score": score,
                           "reasons": [render(r) for r in reasons], "reasons_msg": reasons, "code": code,
                           "hypothesis": True})
        return result


def make_issue(key, severity, cat, title, detail, fix, path=None, line=None, node=None, links=None, active=0,
               evidence="statique"):
    """An issue whose texts are messages (see i18n); English is rendered in place."""
    msg = {"category": M(f"cat.{cat}"), "title": title, "detail": detail, "fix": fix}
    issue = {"key": key, "severity": severity, "cat": cat, "path": path, "line": line, "node": node,
             "links": links or [], "recent": active, "evidence": evidence, "msg": msg}
    for field, value in msg.items():
        issue[field] = render(value)
    return issue


def build(data, act, layers_info, config, overlays, root, axes=None):
    issues = []
    accepted = config.get("accepted", {})
    recent = act["recent"]
    linker = Linker(data, act)
    nodes = {n["id"]: n for n in data["nodes"]}
    crates = {c["id"]: c for c in data["crates"]}

    def add(*args, **kwargs):
        issues.append(make_issue(*args, **kwargs))

    # 1. Broken CI references: a job that passes without testing anything.
    for wf in data["workflows"]:
        wpath = f".github/workflows/{wf['id']}"
        for ref in wf["broken"]:
            kind, name = ref.split(":", 1)
            if wf.get("foreign"):
                add(f"ci_ref:{wf['id']}:{ref}", "info", "external_ref",
                    M("issue.ci_ref_foreign.title", wf=wf["id"], kind=kind, name=name),
                    M("issue.ci_ref_foreign.detail"), M("issue.ci_ref_foreign.fix"),
                    path=wpath, evidence="invocation")
                continue
            add(f"ci_ref:{wf['id']}:{ref}", "critique", "broken_ci",
                M("issue.ci_ref.title", wf=wf["id"], kind=kind, name=name),
                M("issue.ci_ref.detail"), M("issue.ci_ref.fix", path=wpath),
                path=wpath, evidence="invocation")
    for f in data["empty_filters"]:
        add(f"ci_filter:{f['workflow']}:{f['package']}:{f['filter']}", "critique", "broken_ci",
            M("issue.ci_filter.title", package=f["package"], filter=f["filter"]),
            M("issue.ci_filter.detail", wf=f["workflow"]), M("issue.ci_filter.fix"),
            path=f".github/workflows/{f['workflow']}", line=f["line"])
    for r in data["research"]["missing"]:
        citing = [wf for wf in data["workflows"] if r in wf["research"]]
        if citing and all(wf.get("foreign") for wf in citing):
            add(f"ci_research:{r}", "info", "external_ref", M("issue.research_foreign.title", path=r),
                M("issue.research_foreign.detail"), M("issue.ci_ref_foreign.fix"), path=r)
            continue
        add(f"ci_research:{r}", "critique", "broken_ci", M("issue.research_missing.title", path=r),
            M("issue.research_missing.detail"), M("issue.research_missing.fix"), path=r)
    for p in data["missing_products"]:
        add(f"product:{p}", "critique", "entry_point", M("issue.product.title", name=p),
            M("issue.product.detail"), M("issue.product.fix"))

    # 2. Modules without consumers, or isolated.
    for n in data["nodes"]:
        st, nid = n["status"], n["id"]
        act_n = recent.get(nid, 0)
        crate_lib = next((c["lib"] for c in data["crates"] if c["id"] == n["crate"]), None)
        if st == "orphelin":
            links = linker.suggest(nid)
            if n.get("facade"):
                add(f"facade:{nid}", "info", "facade", M("issue.facade.title", id=nid, loc=n["loc"]),
                    M("issue.facade.detail"), M("issue.facade.fix"), path=n["path"], node=nid, active=act_n)
                continue
            where = crate_lib or n["path"]
            fix = (M("issue.orphan.fix_line", where=where, line=n["decl_line"], files=n["files"], loc=n["loc"])
                   if n.get("decl_line") else M("issue.orphan.fix", where=where, files=n["files"], loc=n["loc"]))
            detail = M("issue.orphan.detail", loc=n["loc"])
            if n.get("unresolved"):
                detail = [detail, M("issue.unresolved", n=len(n["unresolved"]),
                                    refs=", ".join(u["ref"] for u in n["unresolved"][:3]))]
            add(f"orphelin:{nid}", "élevé", "orphan_module", M("issue.orphan.title", id=nid),
                detail, fix, path=n["path"], node=nid, links=links, active=act_n)
        elif st in ("test_seul", "test_ci", "lib_seul"):
            links = linker.suggest(nid)
            sev = "élevé" if act_n else "moyen"
            detail = [M("issue.island.recent", n=act_n, days=act["days"])] if act_n else []
            if n.get("unit_tests"):
                wfs = ", ".join(f"{w}:{line}" for w, line in n.get("unit_wf_at", [])[:2]) or ", ".join(n.get("unit_wf", [])[:2])
                detail.append(M("issue.island.unit", n=n["unit_tests"], wf=wfs) if n.get("unit_wf")
                              else M("issue.island.unit_local", n=n["unit_tests"]))
            users = ", ".join((n["in_test"] + n.get("in_unit", []) or n["in_lib"] + n["in_x"])[:4])
            if users:
                detail.append(M("issue.island.consumers", users=users))
            elif not n.get("unit_tests"):
                detail.append(M("issue.island.consumers_unit"))
            if n.get("unresolved"):
                detail.append(M("issue.unresolved", n=len(n["unresolved"]),
                                refs=", ".join(u["ref"] for u in n["unresolved"][:3])))
            add(f"ilot:{nid}", sev, "unwired_island" if st != "lib_seul" else "unreached_module",
                M("issue.island.title_tests" if st != "lib_seul" else "issue.island.title_dead", id=nid),
                detail if len(detail) != 1 else detail[0], M("issue.island.fix"), path=n["path"], node=nid,
                links=links, active=act_n)
        if n["loc"] > config.get("giant_module_loc", 8000):
            add(f"geant:{nid}", "faible", "giant_module", M("issue.giant.title", id=nid, loc=n["loc"]),
                M("issue.giant.detail"), M("issue.giant.fix"), path=n["path"], node=nid, active=act_n)

    # 3. Binaries and examples never launched.
    for t in data["targets"]:
        if t["kind"] in ("bin", "example") and t["status"] == "jamais_lance":
            cmd = smoke_command(t, crates.get(t["crate"], {}))
            script = t["crate"].startswith("py:")
            add(f"jamais_lance:{t['id']}", "info" if script else "faible", "never_run_script" if script else "never_run",
                M("issue.never_run.title", kind=t["kind"], name=t["name"], crate=t["crate"]),
                M("issue.never_run.detail"), M("issue.never_run.fix", cmd=cmd),
                path=t["path"], node=t["id"], active=recent.get(t["id"], 0), evidence="invocation")

    # 4. Cycles.
    edge_n = {(a, b): n for a, b, n in data["edges"]}
    for comp in data["sccs"]:
        inner = sorted(((edge_n[(a, b)], a, b) for a in comp for b in comp if (a, b) in edge_n))
        weakest = inner[0] if inner else None
        add("cycle:" + "|".join(comp), "moyen", "cycle",
            M("issue.cycle.title", names=" ⇄ ".join(c.split("::")[-1] for c in comp)),
            M("issue.cycle.detail", n=len(comp), crate=comp[0].split("::")[0]),
            M("issue.cycle.fix", a=weakest[1], b=weakest[2], n=weakest[0]) if weakest else M("issue.cycle.fix_any"),
            path=nodes[comp[0]]["path"], node=comp[0])

    # 5. Declared but unused dependencies.
    for c in data["crates"]:
        for dep in c["deps_unused"]:
            add(f"dep:{c['id']}:{dep}", "faible", "unused_dep", M("issue.dep.title", crate=c["id"], dep=dep),
                M("issue.dep.detail"), M("issue.dep.fix", dep=dep, manifest=c["manifest"]), path=c["manifest"])
        for dep in c["deps_test_only"]:
            add(f"dep_test:{c['id']}:{dep}", "moyen", "test_only_dep",
                M("issue.dep_test.title", crate=c["id"], dep=dep), M("issue.dep_test.detail", dep=dep),
                M("issue.dep_test.fix", crate=c["id"], dep=dep, manifest=c["manifest"]), path=c["manifest"])

    # 6. Documents citing files that are gone.
    for d in data["docs"]:
        missing = [p for p in d["cited"]
                   if os.path.isdir(os.path.join(root, p.split("/")[0]))
                   and not os.path.exists(os.path.join(root, p))
                   and not os.path.exists(os.path.join(root, os.path.dirname(d["path"]), p))]
        if missing:
            add(f"doc:{d['path']}", "faible", "stale_doc", M("issue.doc.title", path=d["path"], n=len(missing)),
                M("issue.doc.detail", paths=", ".join(missing[:5]) + ("…" if len(missing) > 5 else "")),
                M("issue.doc.fix"), path=d["path"])

    # 7. Layers that are not wired in.
    for layer in layers_info["layers"]:
        mods = [c for c in layer["code"] if c in nodes]
        isolated = [c for c in mods if nodes[c]["status"] in ("test_ci", "test_seul", "lib_seul", "orphelin")]
        if layer["state"] in ("tests", "non_atteint") and isolated:
            links = []
            for c in isolated[:2]:
                links += linker.suggest(c, k=1)
            sev = "élevé" if layer["recent"] else "moyen"
            add(f"couche:{layer['id']}", sev, "unwired_layer", M("issue.layer.title", id=layer["id"]),
                M("issue.layer.detail", code=", ".join(layer["code"][:4]),
                  state=M("issue.layer.state_tests" if layer["state"] == "tests" else "issue.layer.state_unreached")),
                M("issue.layer.fix"), path=nodes[mods[0]]["path"] if mods else None,
                node=mods[0] if mods else None, links=links, active=layer["recent"])

    # 8. Detailed layers (declared maps, snapshots) that became false.
    issues += overlays.get("issues", [])

    if data["research"]["unreferenced"]:
        add("recherche:non_referencee", "info", "research",
            M("issue.research_unref.title", n=len(data["research"]["unreferenced"])),
            M("issue.research_unref.detail"), M("issue.research_unref.fix"))

    for i in issues:
        if i["key"] in accepted:
            i["accepted"] = accepted[i["key"]]
    rank(issues, data, axes)
    issues.sort(key=lambda i: (bool(i.get("accepted")), -i["impact"], i.get("cat", ""), i["key"]))
    return issues


SEV_WEIGHT = {"critique": 100, "élevé": 60, "moyen": 30, "faible": 10, "info": 0}


def rank(issues, data, axes=None):
    """Impact of each issue, from what it actually touches rather than from
    module size alone: severity, product path, entry points and modules that
    depend on it, recent work, tests invested, and execution receipts.
    `impact_why` keeps the breakdown so the ranking can be checked."""
    import math
    nodes = {n["id"]: n for n in data["nodes"]}
    rev = {}
    for a, b, _n in data["edges"]:
        rev.setdefault(b, set()).add(a)
    adj = {}
    for a, b, _n in data["edges"]:
        adj.setdefault(a, set()).add(b)

    def closure(starts, graph):
        seen, stack = set(), list(starts)
        while stack:
            x = stack.pop()
            if x in seen:
                continue
            seen.add(x)
            stack.extend(graph.get(x, ()))
        return seen

    entries = {}
    for t in data["targets"]:
        if t["kind"] in ("bin", "example") and t.get("status") in ("produit", "workflow"):
            for m in closure(t["uses"], adj):
                entries[m] = entries.get(m, 0) + 1
    for i in issues:
        n = nodes.get(i.get("node"))
        why = [["severity", SEV_WEIGHT.get(i["severity"], 0)]]
        if n:
            if n["status"] in ("produit", "workflow"):
                why.append(["product_path", 15])
            dependents = len(closure(rev.get(n["id"], ()), rev))
            if dependents:
                why.append(["dependents", round(5 * math.log2(1 + dependents), 1)])
            if entries.get(n["id"]):
                why.append(["entries", round(4 * math.log2(1 + entries[n["id"]]), 1)])
            if n.get("unit_tests"):
                why.append(["tests", round(3 * math.log2(1 + n["unit_tests"]), 1)])
            if n.get("loc"):
                why.append(["size", round(2 * math.log10(1 + n["loc"]), 1)])
            ax = (axes or {}).get("nodes", {}).get(n["id"], {})
            if any(ax.get(k, {}).get("s") == "proven" for k in ("observed", "decision")):
                why.append(["runs", 10])
        if i.get("recent"):
            why.append(["recent", round(8 * math.log2(1 + i["recent"]), 1)])
        # Context counts fully for defects, little for advice (size, info).
        scale = {"critique": 1, "élevé": 1, "moyen": 0.8, "faible": 0.3, "info": 0.1}.get(i["severity"], 1)
        why = [why[0]] + [[k, round(v * scale, 1)] for k, v in why[1:]]
        i["impact"] = round(sum(v for _, v in why), 1)
        i["impact_why"] = why


def global_prompt(head, issues, diff, layers_info, repo, rules=None, lang="en"):
    """A single prompt, ready to paste into a coding agent, describing the
    wiring work to do."""
    from .i18n import localize_issue

    def L(i):
        return localize_issue(i, lang)

    def T(key, **p):
        return tr(key, lang, **p)

    live = [L(i) for i in issues if not i.get("accepted")]
    by = collections.defaultdict(list)
    for i in live:
        by[i["severity"]].append(i)
    lines = [T("prompt.intro", repo=repo, short=head["short"], date=head["date"]), T("prompt.rules")]
    if rules:
        lines.append(rules)
    lines += ["", T("prompt.goal"), ""]
    if diff and diff.get("new"):
        lines.append(T("prompt.lot0"))
        for i in diff["new"][:12]:
            i = L(i)
            lines.append(f"- {i['title']}. {i['fix']}")
        lines.append("")
    sections = [("critique", "prompt.lot1"), ("élevé", "prompt.lot2"), ("moyen", "prompt.lot3")]
    for sev, key in sections:
        if not by[sev]:
            continue
        lines.append(T(key))
        for i in by[sev][:25]:
            where = ""
            if i.get("path"):
                where = f" (`{i['path']}`" + (T("prompt.line", line=i["line"]) if i.get("line") else "") + ")"
            lines.append(f"- {i['title']}{where}. {i['fix']}")
            for link in i["links"][:1]:
                lines.append(T("prompt.hypothesis", label=link["label"], path=link["path"],
                               reasons="; ".join(link["reasons"]), code=link["code"]))
        if len(by[sev]) > 25:
            lines.append(T("prompt.more", n=len(by[sev]) - 25))
        lines.append("")
    low = by["faible"]
    if low:
        cats = collections.Counter(i["category"] for i in low)
        lines.append(T("prompt.lot4", cats=", ".join(f"{n} × {c}" for c, n in cats.most_common())))
        lines.append("")
    lines += [T("prompt.accepted"), T("prompt.end")]
    return "\n".join(lines)
