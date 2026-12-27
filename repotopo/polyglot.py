"""Static extraction for Python, JavaScript/TypeScript and Go.

Produces the same raw dictionary as `rust.py`: "packages" (key
`crates`, to keep a single schema), their modules, the targets (executables
and tests) and the import links. Nothing is executed: Python is read with `ast`,
JS/TS and Go with bounded regular expressions.

Mapping:
* Python: a package = a root folder with `__init__.py` (or the scripts
  of the same folder); a module = a top-level submodule.
* JS/TS: a package = a `package.json`; a module = the first element under
  `src/` (or under the package root).
* Go: a package = a `go.mod`; a module = a Go package folder.
"""

import ast
import collections
import json
import os
import posixpath
import re
import sys
import tomllib

from .walk import read_text

STDLIB = set(getattr(sys, "stdlib_module_names", ())) | {"__future__"}
JS_EXT = (".js", ".jsx", ".ts", ".tsx", ".mjs", ".cjs", ".mts", ".cts")
TEST_RE = re.compile(r"(^|/)(tests?|__tests__|spec)/|(^|/)test_[^/]*\.py$|_test\.(py|go)$|\.(test|spec)\.[cm]?[jt]sx?$")


def _loc(text):
    return sum(1 for line in text.splitlines() if line.strip())


def _crate(name, cdir, manifest, lib=None):
    return {"ident": name, "deps": [], "dev_deps": [], "ext": [], "mods": {}, "dir": cdir, "lib": lib,
            "manifest": manifest, "deps_used": [], "deps_any": [], "lang": None}


def _module(path, text, line=1, pub=True):
    return {"files": 0, "loc": 0, "pub": pub, "uses": {}, "path": path, "line": line, "reexported": False,
            "items": [], "all_files": []}


def _add_file(mod, rel, text):
    mod["files"] += 1
    mod["loc"] += _loc(text)
    mod["all_files"].append(rel)


# --------------------------------------------------------------------- Python

def _py_items(tree):
    out = []
    for node in tree.body:
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)) and not node.name.startswith("_"):
            out.append(f"fn {node.name}")
        elif isinstance(node, ast.ClassDef) and not node.name.startswith("_"):
            out.append(f"class {node.name}")
    return out


def _py_imports(tree, dotted, is_pkg):
    """Absolute names imported by a file (relative imports resolved)."""
    out = []
    base = dotted.split(".") if dotted else []
    if not is_pkg and base:
        base = base[:-1]
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            out += [a.name for a in node.names]
        elif isinstance(node, ast.ImportFrom):
            if node.level:
                up = base[: len(base) - (node.level - 1)] if node.level - 1 <= len(base) else []
                mod = ".".join(up + ([node.module] if node.module else []))
            else:
                mod = node.module or ""
            if mod:
                out.append(mod)
                out += [f"{mod}.{a.name}" for a in node.names if a.name != "*"]
    return out


def _is_main(tree):
    for node in tree.body:
        if isinstance(node, ast.If):
            src = ast.dump(node.test)
            if "__name__" in src and "__main__" in src:
                return True
    return False


def python(root, files):
    py = [f for f in files if f.endswith(".py")]
    if not py:
        return None
    pkg_dirs = {os.path.dirname(f) for f in py if os.path.basename(f) == "__init__.py"}
    # A package at the repository root (folder "") encompasses all the others.
    tops = [""] if "" in pkg_dirs else sorted(d for d in pkg_dirs if os.path.dirname(d) not in pkg_dirs)
    crates, targets, index = {}, [], {}
    parsed = {}
    for f in py:
        text = read_text(os.path.join(root, f))
        try:
            parsed[f] = (text, ast.parse(text))
        except (SyntaxError, ValueError):
            parsed[f] = (text, None)

    file_mod = {}
    for top in tops:
        name = os.path.basename(top) or "root"
        if name in crates:
            name = top.replace("/", ".")
        crate = _crate(name, top, _join(top, "__init__.py"), lib=_join(top, "__init__.py"))
        crate["lang"] = "python"
        crates[name] = crate
        prefix = name
        for f in py:
            if not _under(f, top) or TEST_RE.search(f):
                continue
            rest = _rest(f, top)
            first = rest.split("/")[0]
            if first == "__init__.py":
                continue
            if first == "__main__.py":
                continue
            mname = first[:-3] if first.endswith(".py") else first
            mod = crate["mods"].setdefault(mname, _module(f if first.endswith(".py") else _join(top, first, "__init__.py"), ""))
            text, tree = parsed[f]
            _add_file(mod, f, text)
            if f.endswith("/__init__.py") and rest.count("/") == 1 or first.endswith(".py"):
                mod["path"] = f
                if tree:
                    mod["items"] = _py_items(tree)[:40]
            mod["pub"] = not mname.startswith("_")
            file_mod[f] = (name, mname)
            sub = rest[:-3].replace("/", ".")
            if sub.endswith(".__init__"):
                sub = sub[: -len(".__init__")]
            index[f"{prefix}.{sub}"] = (name, mname)
            if top == "":
                index.setdefault(sub, (name, mname))  # absolute imports from the root
        index[prefix] = (name, None)
        init = parsed.get(_join(top, "__init__.py"))
        if init and init[1]:
            for imp in _py_imports(init[1], prefix, True):
                hit = index.get(imp) or index.get(imp.rsplit(".", 1)[0])
                if hit and hit[0] == name and hit[1] in crate["mods"]:
                    crate["mods"][hit[1]]["reexported"] = True

    # Scripts outside a package: one package per folder, one target per script.
    loose = collections.defaultdict(list)
    for f in py:
        if owner_of(f, tops) is None:
            loose[os.path.dirname(f)].append(f)

    def resolve(imp):
        parts = imp.split(".")
        for i in range(len(parts), 0, -1):
            hit = index.get(".".join(parts[:i]))
            if hit:
                return hit
        return None

    ext_by_crate = collections.defaultdict(set)
    for f, (cname, mname) in file_mod.items():
        text, tree = parsed[f]
        if not tree:
            continue
        dotted = cname + "." + _rest(f, crates[cname]["dir"])[:-3].replace("/", ".")
        for imp in _py_imports(tree, dotted, f.endswith("__init__.py")):
            hit = resolve(imp)
            if not hit:
                head = imp.split(".")[0]
                if head and head not in STDLIB:
                    ext_by_crate[cname].add(head)
                continue
            oc, om = hit
            if om is None or (oc == cname and om == mname):
                continue
            mod = crates[cname]["mods"][mname]
            if oc == cname:
                mod["uses"][om] = mod["uses"].get(om, 0) + 1
            else:
                mod.setdefault("xuses", {}).setdefault(oc, {})
                mod["xuses"][oc][om] = mod["xuses"][oc].get(om, 0) + 1
    for cname, crate in crates.items():
        used = set()
        for mod in crate["mods"].values():
            used |= set(mod.get("xuses", {}))
        crate["deps"] = crate["deps_used"] = crate["deps_any"] = sorted(used)
        crate["ext"] = sorted(ext_by_crate[cname] - set(crates))

    def target_uses(tree, dotted, is_pkg):
        uses = collections.defaultdict(set)
        for imp in _py_imports(tree, dotted, is_pkg):
            hit = resolve(imp)
            if hit and hit[1]:
                uses[hit[0]].add(hit[1])
        return {c: sorted(m) for c, m in uses.items()}

    for f in py:
        text, tree = parsed[f]
        if not tree:
            continue
        top = owner_of(f, tops)
        is_test = bool(TEST_RE.search(f))
        is_main = _is_main(tree) or os.path.basename(f) == "__main__.py"
        if not (is_test or is_main):
            continue
        if top is not None:
            cname = next(c for c, v in crates.items() if v["dir"] == top)
            dotted = cname + "." + _rest(f, top)[:-3].replace("/", ".")
        else:
            cname = _loose_name(os.path.dirname(f), root)
            dotted = os.path.basename(f)[:-3]
            if cname not in crates:
                crates[cname] = _crate(cname, cname[3:], None)
                crates[cname]["lang"] = "python"
        uses = target_uses(tree, dotted, f.endswith("__init__.py"))
        if top is not None and not is_test and f in file_mod:
            uses.setdefault(file_mod[f][0], [])
            if file_mod[f][1] not in uses[file_mod[f][0]]:
                uses[file_mod[f][0]] = sorted(set(uses[file_mod[f][0]]) | {file_mod[f][1]})
        name = os.path.basename(os.path.dirname(f)) if os.path.basename(f) == "__main__.py" else os.path.basename(f)[:-3]
        targets.append({"crate": cname, "kind": "test" if is_test else "bin", "name": name, "path": f, "files": [f],
                        "loc": _loc(text), "flags": sorted(set(re.findall(r"[\"'](--[a-z][a-z0-9-]{2,})[\"']", text))) if not is_test else [],
                        "uses": uses, "lang": "python", "launch": [f, "python -m " + dotted.removesuffix(".__main__")]})

    # Console scripts are a separate executable entry from python -m package.
    # Keep the declared command name stable; distinguish a same-name source
    # target rather than silently collapsing two graph IDs and their evidence.
    direct_targets = list(targets)
    declared = set()
    # Entry points declared in pyproject.toml.
    for f in files:
        if os.path.basename(f) != "pyproject.toml":
            continue
        try:
            with open(os.path.join(root, f), "rb") as handle:
                proj = tomllib.load(handle)
        except (OSError, tomllib.TOMLDecodeError):
            continue
        for sname, spec in (proj.get("project", {}).get("scripts", {}) or {}).items():
            modpath = str(spec).split(":")[0]
            hit = resolve(modpath)
            if hit and hit[1]:
                declared.add((hit[0], sname))
                targets.append({"crate": hit[0], "kind": "bin", "name": sname, "path": f, "files": [f], "loc": 0,
                                "flags": [], "uses": {hit[0]: [hit[1]]}, "lang": "python", "launch": [sname]})
    for target in direct_targets:
        if target["kind"] == "bin" and (target["crate"], target["name"]) in declared:
            if os.path.basename(target["path"]) == "__main__.py":
                target["name"] += ".__main__"
            else:
                target["name"] += "@" + target["path"]
    return {"crates": crates, "targets": targets}


def _under(f, top):
    return top == "" or f.startswith(top + "/")


def _rest(f, top):
    return f if top == "" else f[len(top) + 1:]


def _join(top, *parts):
    return "/".join(([top] if top else []) + list(parts))


def owner_of(f, tops):
    best = None
    for top in tops:
        if _under(f, top) and (best is None or len(top) > len(best)):
            best = top
    return best


def _loose_name(d, root):
    """Scripts outside a package: grouped by top-level folder."""
    return "py:" + (d.split("/")[0] if d else ".")


# ------------------------------------------------------------------ JS / TS

IMPORT_RE = re.compile(
    r"""(?:import\s+(?:[^'";]*?\s+from\s+)?|export\s+[^'";]*?\s+from\s+|require\s*\(\s*|import\s*\(\s*)['"]([^'"\n]+)['"]""")


def _js_resolve(base_dir, spec, file_set):
    # Import specifiers and the walk inventory both use / on every OS.
    path = posixpath.normpath(posixpath.join(base_dir, spec))
    if path in file_set:
        return path
    stem = re.sub(r"\.[cm]?js$", "", path)
    for ext in JS_EXT:
        if stem + ext in file_set:
            return stem + ext
        if f"{path}/index{ext}" in file_set:
            return f"{path}/index{ext}"
    return None


def javascript(root, files):
    js = [f for f in files if f.endswith(JS_EXT) and not f.endswith(".d.ts")]
    if not js:
        return None
    file_set = set(js)
    manifests = sorted(f for f in files if os.path.basename(f) == "package.json")
    pkgs = []
    for m in manifests:
        try:
            meta = json.loads(read_text(os.path.join(root, m)) or "{}")
        except json.JSONDecodeError:
            meta = {}
        pkgs.append((os.path.dirname(m), m, meta))
    if not pkgs:
        pkgs = [("", None, {})]
    pkgs.sort(key=lambda p: -len(p[0]))
    names = {}
    crates, targets = {}, []

    def pkg_of(f):
        for d, m, meta in pkgs:
            if d == "" or f.startswith(d + "/"):
                return d, m, meta
        return None

    for d, m, meta in pkgs:
        name = meta.get("name") or ("js:" + (d or "root"))
        if name in crates:
            name = f"{name}@{d}"
        names[d] = name
        crate = _crate(name, d, m, lib=meta.get("main"))
        crate["lang"] = "javascript"
        crate["ext"] = sorted(set(meta.get("dependencies", {}) or {}))
        crate["_devext"] = sorted(set(meta.get("devDependencies", {}) or {}))
        crates[name] = crate
    pkg_names = {meta.get("name"): names[d] for d, m, meta in pkgs if meta.get("name")}

    file_mod = {}
    for f in js:
        info = pkg_of(f)
        if not info:
            continue
        d, _, meta = info
        cname = names[d]
        rel = f[len(d) + 1:] if d else f
        if rel.startswith("node_modules/") or TEST_RE.search(f):
            continue
        parts = rel.split("/")
        if parts[0] in ("src", "lib") and len(parts) > 1:
            parts = parts[1:]
        mname = re.sub(r"\.[^.]+$", "", parts[0]) if len(parts) == 1 else parts[0]
        mod = crates[cname]["mods"].setdefault(mname, _module(f, "", pub=False))
        _add_file(mod, f, read_text(os.path.join(root, f)))
        file_mod[f] = (cname, mname)

    bins = {}
    for d, m, meta in pkgs:
        b = meta.get("bin")
        if isinstance(b, str):
            b = {meta.get("name", "cli").split("/")[-1]: b}
        for bname, bpath in (b or {}).items():
            bins[posixpath.normpath(posixpath.join(d, bpath))] = (names[d], bname)

    for f in js:
        info = pkg_of(f)
        if not info:
            continue
        d = info[0]
        cname = names[d]
        text = read_text(os.path.join(root, f))
        uses = collections.defaultdict(set)
        for spec in IMPORT_RE.findall(text):
            hit = None
            if spec.startswith("."):
                path = _js_resolve(os.path.dirname(f), spec, file_set)
                hit = file_mod.get(path) if path else None
            else:
                head = "/".join(spec.split("/")[:2]) if spec.startswith("@") else spec.split("/")[0]
                if head in pkg_names:
                    other = pkg_names[head]
                    sub = spec[len(head) + 1:].split("/")[0] if len(spec) > len(head) else ""
                    mods = crates[other]["mods"]
                    hit = (other, sub if sub in mods else ("index" if "index" in mods else next(iter(sorted(mods)), None)))
                elif not spec.startswith(("node:", "http")):
                    crates[cname].setdefault("_seen", set()).add(head)
            if hit and hit[1]:
                uses[hit[0]].add(hit[1])
        here = file_mod.get(f)
        if here:
            mod = crates[here[0]]["mods"][here[1]]
            mod["items"] = (mod["items"] + [f"fn {x}" for x in re.findall(r"export\s+(?:default\s+)?(?:async\s+)?(?:function|class|const)\s+(\w+)", text)])[:40]
            for oc, oms in uses.items():
                for om in oms:
                    if (oc, om) == here:
                        continue
                    if oc == here[0]:
                        mod["uses"][om] = mod["uses"].get(om, 0) + 1
                    else:
                        mod.setdefault("xuses", {}).setdefault(oc, {})[om] = 1
        is_test = bool(TEST_RE.search(f))
        if is_test or f in bins:
            tname = bins[f][1] if f in bins else os.path.basename(f)
            u = {c: sorted(m) for c, m in uses.items()}
            if here and not is_test:
                u.setdefault(here[0], [])
                u[here[0]] = sorted(set(u[here[0]]) | {here[1]})
            targets.append({"crate": cname, "kind": "test" if is_test else "bin", "name": tname, "path": f, "files": [f],
                            "loc": _loc(text), "flags": [], "uses": u, "lang": "javascript", "launch": [f, tname]})
    for cname, crate in crates.items():
        used = {oc for mod in crate["mods"].values() for oc in mod.get("xuses", {})}
        crate["deps"] = crate["deps_used"] = crate["deps_any"] = sorted(used)
        crate["ext"] = sorted((set(crate["ext"]) | crate.pop("_seen", set())) - set(pkg_names))
        crate.pop("_devext", None)
    crates = {k: v for k, v in crates.items() if v["mods"] or any(t["crate"] == k for t in targets)}
    return {"crates": crates, "targets": targets}


# ------------------------------------------------------------------------ Go

GO_IMPORT_RE = re.compile(r'^\s*import\s*\(([^)]*)\)|^\s*import\s+(?:\w+\s+)?"([^"]+)"', re.M)


def golang(root, files):
    gofiles = [f for f in files if f.endswith(".go")]
    mods = [f for f in files if os.path.basename(f) == "go.mod"]
    if not gofiles or not mods:
        return None
    crates, targets = {}, []
    modules = []
    for m in mods:
        text = read_text(os.path.join(root, m))
        hit = re.search(r"^module\s+(\S+)", text, re.M)
        if hit:
            modules.append((os.path.dirname(m), hit.group(1)))
    modules.sort(key=lambda x: -len(x[0]))
    by_path = {}
    for d, mpath in modules:
        crate = _crate(mpath, d, os.path.join(d, "go.mod"), lib=os.path.join(d, "go.mod"))
        crate["lang"] = "go"
        crates[mpath] = crate
        by_path[mpath] = d

    def module_of(f):
        for d, mpath in modules:
            if d == "" or f.startswith(d + "/"):
                return d, mpath
        return None

    pkgs = collections.defaultdict(list)
    for f in gofiles:
        info = module_of(f)
        if info:
            pkgs[(info[1], os.path.dirname(f))].append(f)

    def imports(text):
        out = []
        for block, single in GO_IMPORT_RE.findall(text):
            if single:
                out.append(single)
            out += re.findall(r'"([^"]+)"', block)
        return out

    mains = set()
    for (mpath, pdir), fs in pkgs.items():
        d = by_path[mpath]
        rel = os.path.relpath(pdir, d or ".") if pdir != d else "."
        src = [f for f in fs if not f.endswith("_test.go")]
        texts = {f: read_text(os.path.join(root, f)) for f in fs}
        is_main = any(re.search(r"^package\s+main\b", texts[f], re.M) for f in src)
        if is_main:
            mains.add((mpath, pdir))
        elif src:
            mod = crates[mpath]["mods"].setdefault(rel, _module(src[0], ""))
            for f in src:
                _add_file(mod, f, texts[f])
                mod["items"] += [f"fn {x}" for x in re.findall(r"^func\s+(?:\([^)]*\)\s*)?([A-Z]\w*)", texts[f], re.M)]
            mod["items"] = mod["items"][:40]
            mod["pub"] = "internal" not in rel.split("/")

    def resolve(imp):
        for d, mpath in modules:
            if imp == mpath or imp.startswith(mpath + "/"):
                rel = imp[len(mpath) + 1:] or "."
                if rel in crates[mpath]["mods"]:
                    return mpath, rel
        return None

    for (mpath, pdir), fs in pkgs.items():
        d = by_path[mpath]
        rel = os.path.relpath(pdir, d or ".") if pdir != d else "."
        for f in fs:
            text = read_text(os.path.join(root, f))
            uses = collections.defaultdict(set)
            for imp in imports(text):
                hit = resolve(imp)
                if hit:
                    uses[hit[0]].add(hit[1])
                elif "." in imp.split("/")[0]:
                    crates[mpath]["ext"].append("/".join(imp.split("/")[:3]))
            is_test = f.endswith("_test.go")
            if (mpath, pdir) not in mains and not is_test and rel in crates[mpath]["mods"]:
                mod = crates[mpath]["mods"][rel]
                for oc, oms in uses.items():
                    for om in oms:
                        if (oc, om) == (mpath, rel):
                            continue
                        if oc == mpath:
                            mod["uses"][om] = mod["uses"].get(om, 0) + 1
                        else:
                            mod.setdefault("xuses", {}).setdefault(oc, {})[om] = 1
            if is_test:
                u = {c: sorted(m) for c, m in uses.items()}
                if rel in crates[mpath]["mods"]:
                    u.setdefault(mpath, [])
                    u[mpath] = sorted(set(u[mpath]) | {rel})
                targets.append({"crate": mpath, "kind": "test", "name": f"{rel}/{os.path.basename(f)}", "path": f,
                                "files": [f], "loc": _loc(text), "flags": [], "uses": u, "lang": "go", "launch": []})
        if (mpath, pdir) in mains:
            texts = "".join(read_text(os.path.join(root, f)) for f in fs if not f.endswith("_test.go"))
            u = collections.defaultdict(set)
            for imp in imports(texts):
                hit = resolve(imp)
                if hit:
                    u[hit[0]].add(hit[1])
            name = os.path.basename(pdir) or "(racine)"  # cannot equal the name of a cmd/root folder
            targets.append({"crate": mpath, "kind": "bin", "name": name, "path": fs[0], "files": sorted(fs),
                            "loc": _loc(texts), "flags": sorted(set(re.findall(r'flag\.\w+\("([a-z][\w-]+)"', texts))),
                            "uses": {c: sorted(m) for c, m in u.items()}, "lang": "go", "launch": ["./" + pdir, pdir]})
    for crate in crates.values():
        used = {oc for mod in crate["mods"].values() for oc in mod.get("xuses", {})}
        crate["deps"] = crate["deps_used"] = crate["deps_any"] = sorted(used)
        crate["ext"] = sorted(set(crate["ext"]))
    return {"crates": crates, "targets": targets}
