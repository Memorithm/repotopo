"""Module graph, reachability status of each module, cycles and
indicators, computed from the raw dictionary of `extract.py`."""

import collections
import os
import re

from .i18n import t

STATUS_ORDER = ["produit", "workflow", "bin_hors_ci", "api", "test_ci", "test_seul", "lib_seul", "orphelin"]
STATUS_LABEL = {k: t(f"status.{k}") for k in STATUS_ORDER}


def _filter_matches(filt, names):
    if any(filt in cand for cand in names):
        return True
    segs = filt.split("::")
    if len(segs) > 1:
        last = segs[-1]
        mods = {c.split("::")[0] for c in names}
        return any(last in c.split("::")[-1] for c in names) and all(s in mods or s == "tests" for s in segs[:-1][:1])
    return False


def tarjan(nodes, adj):
    index, low, on, stack, out = {}, {}, set(), [], []
    counter = [0]
    for start in nodes:
        if start in index:
            continue
        work = [(start, iter(sorted(adj[start])))]
        index[start] = low[start] = counter[0]
        counter[0] += 1
        stack.append(start)
        on.add(start)
        while work:
            v, it = work[-1]
            advanced = False
            for w in it:
                if w not in index:
                    index[w] = low[w] = counter[0]
                    counter[0] += 1
                    stack.append(w)
                    on.add(w)
                    work.append((w, iter(sorted(adj[w]))))
                    advanced = True
                    break
                if w in on:
                    low[v] = min(low[v], index[w])
            if advanced:
                continue
            work.pop()
            if work:
                low[work[-1][0]] = min(low[work[-1][0]], low[v])
            if low[v] == index[v]:
                comp = []
                while True:
                    w = stack.pop()
                    on.discard(w)
                    comp.append(w)
                    if w == v:
                        break
                if len(comp) > 1:
                    out.append(sorted(comp))
    return sorted(out)


def analyze(raw, external, config):
    crates, targets, workflows, scripts = raw["crates"], raw["targets"], raw["workflows"], raw["scripts"]
    ext_hits = external.get("hits", {}) if external else {}

    wf_mod = collections.defaultdict(set)
    whole_tests = collections.defaultdict(set)
    whole_at = collections.defaultdict(list)
    tgt_tests = collections.defaultdict(set)
    empty_filters = []
    for fname, wf in workflows.items():
        for f in wf["filters"]:
            pkg, filt = f["package"], f["filter"]
            if f.get("no_run") or f.get("ignored_only"):
                continue
            for tg in f.get("targets", []):
                kind, tname = tg.split(":", 1)
                for t in targets:
                    if t["kind"] == kind and (tname == "*" or t["name"] == tname) and (pkg == "*" or t["crate"] == pkg):
                        tgt_tests[f"{kind}:{t['crate']}:{t['name']}"].add(fname)
            if not f.get("lib", True):
                continue
            if filt is None:
                for cname in crates if pkg == "*" else [pkg]:
                    if cname in crates and cname not in f.get("exclude", []):
                        whole_tests[cname].add(fname)
                        whole_at[cname].append([fname, f["line"]])
                continue
            if pkg not in crates:
                continue
            names = raw["test_names"].get(pkg, [])
            if not _filter_matches(filt, names):
                empty_filters.append({"workflow": fname, "package": pkg, "filter": filt, "line": f["line"]})
                continue
            hit_mods = {c.split("::")[0] for c in names if filt in c} | {filt.split("::")[0]}
            for mod in hit_mods & set(crates[pkg]["mods"]):
                wf_mod[(pkg, mod)].add(fname)

    wf_tgt = collections.defaultdict(set)
    for fname, wf in workflows.items():
        for t in wf["targets"]:
            wf_tgt[t].add(fname)
        for sp in wf["scripts"]:
            for hit in scripts.get(sp, []):
                wf_tgt[hit].add(fname)
    # Reusable workflow calls: the called target inherits.
    nodes = {}
    edges = {}
    edge_info = {}
    for cname, crate in crates.items():
        for mname, mod in crate["mods"].items():
            nid = f"{cname}::{mname}"
            tests = mod.get("unit_tests", [])
            nodes[nid] = {
                "id": nid, "crate": cname, "name": mname, "loc": mod["loc"], "files": mod["files"],
                "path": mod["path"], "decl_line": mod["line"], "pub": mod["pub"], "reexp": mod["reexported"],
                "items": mod["items"], "facade": mod.get("facade", False), "lang": crate.get("lang", "rust"), "in_lib": [], "in_x": [], "in_bin": [], "in_ex": [], "in_test": [],
                "in_unit": [], "unit_tests": sum(1 for t in tests if not t["ignored"]),
                "ignored_tests": sum(1 for t in tests if t["ignored"]),
                "tests": [[t["name"], t["path"], t["line"], t["ignored"]] for t in tests[:60]],
                "cfg": mod.get("cfg", []), "unresolved": mod.get("unresolved", [])[:20],
                "unit_wf": sorted(whole_tests.get(cname, set()) | wf_mod.get((cname, mname), set())),
                "unit_wf_at": whole_at.get(cname, [])[:4],
                "wf": sorted(wf_mod.get((cname, mname), [])),
            }
    for cname, crate in crates.items():
        for mname, mod in crate["mods"].items():
            src = f"{cname}::{mname}"
            at = mod.get("use_at", {})
            for used, n in mod["uses"].items():
                dst = f"{cname}::{used}"
                edges[(src, dst)] = n
                nodes[dst]["in_lib"].append(src)
                if dst in at:
                    edge_info[f"{src}>{dst}"] = at[dst]
            for other, used_map in mod.get("xuses", {}).items():
                for used, n in used_map.items():
                    dst = f"{other}::{used}"
                    if dst not in nodes:
                        continue
                    edges[(src, dst)] = n
                    nodes[dst]["in_x"].append(src)
                    if dst in at:
                        edge_info[f"{src}>{dst}"] = at[dst]
            # A `#[cfg(test)]` reference counts as a test consumer only if tests exist there.
            if any(not t["ignored"] for t in mod.get("unit_tests", [])):
                for dst in mod.get("test_uses", {}):
                    if dst in nodes:
                        nodes[dst]["in_unit"].append(src)
        # Crate-root test modules (`#[cfg(test)] mod tests;`) are test code as a whole.
        for dst in crate.get("root_test_uses", {}):
            if dst in nodes:
                nodes[dst]["in_unit"].append(f"{cname}::(tests)")

    key = {"bin": "in_bin", "example": "in_ex", "test": "in_test", "bench": "in_test"}
    tnodes = []
    for t in targets:
        tid = f"{t['kind']}:{t['crate']}:{t['name']}"
        short = f"{t['kind']}:{t['name']}"
        tn = {
            "id": tid, "crate": t["crate"], "kind": t["kind"], "name": t["name"], "loc": t["loc"], "path": t["path"],
            "files": t["files"], "flags": t["flags"], "wf": sorted(wf_tgt.get(short, [])), "ext": ext_hits.get(short, []),
            "uses": [f"{c}::{m}" for c, ms in t["uses"].items() for m in ms],
            "unit_tests": sum(1 for x in t.get("unit_tests", []) if not x["ignored"]),
            "unit_wf": sorted(tgt_tests.get(tid, set())), "unresolved": t.get("unresolved", [])[:20],
        }
        for m, at in t.get("use_at", {}).items():
            edge_info[f"{tid}>{m}"] = at
        for m in t.get("test_uses", {}) if tn["unit_tests"] else ():
            if m in nodes:
                nodes[m]["in_unit"].append(tid)
        if t["kind"] in ("test", "bench") and not tn["wf"] and t["kind"] == "test":
            tn["wf"] = sorted(whole_tests.get(t["crate"], []))
        tnodes.append(tn)
        for m in tn["uses"]:
            nodes[m][key[t["kind"]]].append(tid)

    tmap0 = {t["id"]: t for t in tnodes}
    adj = collections.defaultdict(set)
    for (a, b) in edges:
        adj[a].add(b)

    def closure(starts):
        seen, stack = set(), list(starts)
        while stack:
            x = stack.pop()
            if x in seen:
                continue
            seen.add(x)
            stack.extend(adj[x])
        return seen

    tmap = {t["id"]: t for t in tnodes}
    product_ids = [p for p in config.get("product_entries", []) if p in tmap]
    missing_products = [p for p in config.get("product_entries", []) if p not in tmap]
    prod = closure(m for p in product_ids for m in tmap[p]["uses"])
    wired = closure(m for t in tnodes if (t["wf"] or t["ext"]) and t["kind"] in ("bin", "example") for m in t["uses"])
    # Unit tests count: a module whose own `#[test]` functions run in a
    # workflow (`cargo test -p crate` or `--workspace`) is tested, even with
    # no product consumer; so are the modules those tests reach.
    unit_src = {nid for nid, n in nodes.items() if n["unit_tests"]}
    unit_ci = {nid for nid in unit_src if nodes[nid]["unit_wf"]}
    test_refs_ci, test_refs_any = set(), set()
    for nid, n in nodes.items():
        for src in n["in_unit"]:
            test_refs_any.add(nid)
            if src in nodes and nodes[src]["unit_wf"]:
                test_refs_ci.add(nid)
            elif src.endswith("::(tests)") and whole_tests.get(src.split("::")[0]):
                test_refs_ci.add(nid)
            elif src in tmap0 and tmap0[src]["unit_wf"]:
                test_refs_ci.add(nid)
    ci_tested = closure(
        [f"{c}::{m}" for (c, m) in wf_mod if f"{c}::{m}" in nodes]
        + [m for t in tnodes if t["wf"] and t["kind"] in ("test", "bench") for m in t["uses"]]
        + list(unit_ci) + list(test_refs_ci)
    )
    binany = closure(m for t in tnodes if t["kind"] in ("bin", "example") for m in t["uses"])
    # Library repository: a public module of a crate/package with
    # a library can be used outside the repository. An "application" profile
    # turns this rule off (everything must be reached from the repository).
    libs = {c for c, crate in crates.items() if crate.get("lib")}
    api = set() if config.get("application") else closure(
        nid for nid, n in nodes.items() if (n["pub"] or n["reexp"]) and n["crate"] in libs)
    testany = closure([m for t in tnodes if t["kind"] in ("test", "bench") for m in t["uses"]]
                      + list(unit_src) + list(test_refs_any))
    libref = {b for (_, b) in edges}
    fan_out = collections.Counter(a for (a, _) in edges)
    for nid, n in nodes.items():
        if nid in prod:
            s = "produit"
        elif nid in wired:
            s = "workflow"
        elif nid in binany:
            s = "bin_hors_ci"
        elif nid in api:
            s = "api"
        elif nid in ci_tested:
            s = "test_ci"
        elif nid in testany:
            s = "test_seul"
        elif nid in libref:
            s = "lib_seul"
        else:
            s = "orphelin"
        n["status"] = s
        n["consumer"] = s if s in ("produit", "workflow", "bin_hors_ci", "api") else ("lib" if nid in libref else "none")
        n["tested"] = "ci" if nid in ci_tested else ("local" if nid in testany else "none")
        n["fan_in"] = len(set(n["in_lib"] + n["in_x"]))
        n["fan_out"] = fan_out[nid]

    for t in tnodes:
        if t["kind"] in ("test", "bench"):
            t["status"] = "test_ci" if t["wf"] else "test_seul"
        elif t["id"] in product_ids:
            t["status"] = "produit"
        elif t["wf"] or t["ext"]:
            t["status"] = "workflow"
        else:
            t["status"] = "jamais_lance"

    sccs = tarjan(sorted(nodes), adj)

    crate_rows = []
    for cname, crate in crates.items():
        tl = [t for t in tnodes if t["crate"] == cname]
        st = collections.Counter(nodes[f"{cname}::{m}"]["status"] for m in crate["mods"])
        crate_rows.append({
            "id": cname, "deps": crate["deps"], "dev_deps": crate["dev_deps"], "ext": crate["ext"],
            "deps_unused": sorted(set(crate["deps"]) - set(crate["deps_any"])),
            "deps_test_only": sorted(set(crate["deps_any"]) - set(crate["deps_used"])), "manifest": crate["manifest"],
            "mods": len(crate["mods"]), "loc_lib": sum(m["loc"] for m in crate["mods"].values()),
            "loc_targets": sum(t["loc"] for t in tl), "bins": sum(t["kind"] == "bin" for t in tl),
            "examples": sum(t["kind"] == "example" for t in tl), "tests": sum(t["kind"] in ("test", "bench") for t in tl),
            "status": dict(st), "lib": crate["lib"], "lang": crate.get("lang", "rust"),
        })

    wf_rows = []
    for fname, wf in workflows.items():
        wf_rows.append({
            "id": fname, "targets": sorted(set(wf["targets"]) | {h for sp in wf["scripts"] for h in scripts.get(sp, [])}),
            "mods": sorted(f"{c}::{m}" for (c, m), fs in wf_mod.items() if fname in fs), "research": wf["research"],
            "calls": wf["calls"], "selfhosted": wf["selfhosted"], "pr": wf["pr"], "push": wf["push"],
            "dispatch": wf["dispatch"], "schedule": wf["schedule"], "broken": wf["broken"],
            "builds": [{k: b[k] for k in ("verb", "packages", "workspace", "exclude", "features", "all_features", "line")}
                       for b in wf.get("builds", [])],
            "foreign": wf.get("foreign", False),
        })
    wf_research = {r for wf in workflows.values() for r in wf["research"]}

    return {
        "nodes": sorted(nodes.values(), key=lambda n: n["id"]),
        "edges": sorted([a, b, n] for (a, b), n in edges.items()),
        "edge_info": edge_info,
        "targets": tnodes,
        "crates": crate_rows,
        "sccs": sccs,
        "workflows": wf_rows,
        "empty_filters": empty_filters,
        "missing_products": missing_products,
        "languages": raw.get("languages", {}),
        "research": {
            "files": len(raw["research_files"]),
            "unreferenced": [p for p in raw["research_files"] if p not in wf_research],
            "missing": sorted(r for r in wf_research if r not in raw["research_files"]),
        },
        "docs": raw["docs"],
    }


def metrics(data, issues):
    st = collections.Counter(n["status"] for n in data["nodes"])
    sev = collections.Counter(i["severity"] for i in issues if not i.get("accepted"))
    return {
        "crates": len(data["crates"]),
        "modules": len(data["nodes"]),
        "loc": sum(c["loc_lib"] + c["loc_targets"] for c in data["crates"]),
        "bins": sum(1 for t in data["targets"] if t["kind"] in ("bin", "example")),
        "workflows": len(data["workflows"]),
        "orphelins": st.get("orphelin", 0),
        "tests_seuls": st.get("test_seul", 0) + st.get("test_ci", 0),
        "non_atteints": st.get("lib_seul", 0) + st.get("orphelin", 0),
        "jamais_lances": sum(1 for t in data["targets"] if t["kind"] in ("bin", "example") and t["status"] == "jamais_lance" and not t["crate"].startswith("py:")),
        "cycles": len(data["sccs"]),
        "critique": sev.get("critique", 0),
        "eleve": sev.get("élevé", 0),
        "moyen": sev.get("moyen", 0),
        "faible": sev.get("faible", 0),
        "statuts": dict(st),
    }


def file_to_node(data):
    """Index from file path -> module or target identifier."""
    idx = {}
    for t in data["targets"]:
        for f in t["files"]:
            idx.setdefault(f, t["id"])
    for n in data["nodes"]:
        base = n["path"]
        idx[base] = n["id"]
        folder = re.sub(r"\.rs$", "", base)
        if os.path.basename(base) == "mod.rs":
            folder = os.path.dirname(base)
        idx[folder + "/"] = n["id"]
    return idx


def node_of(path, idx):
    if path in idx:
        return idx[path]
    parts = path.split("/")
    for i in range(len(parts) - 1, 0, -1):
        hit = idx.get("/".join(parts[:i]) + "/")
        if hit:
            return hit
    return None
