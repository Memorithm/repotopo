"""Static reading of a Rust workspace (crates, modules, targets, workflows).

Produces a "raw" dictionary: crates, library modules and their
`use` items, cargo targets (bins, examples, tests, benches), workflows and scripts that
launch them, `cargo test` filters, command-line flags and names of
functions. No dependency outside the standard library; only `cargo metadata`
is run: the manifests are read by `cargo_lite`.
"""

import collections
import json
import os
import re
import subprocess

from . import rust_resolve as rr
from .rust_resolve import Resolution

TEXT_SUFFIXES = (".rs", ".yml", ".yaml", ".sh", ".py", ".toml", ".md")


def rd(path):
    from .walk import read_text
    return read_text(path)


def strip_tests(text):
    """Remove the `#[cfg(test)] mod x {` block and everything after it (heuristic
    usual for this repository: the test module is at the end of the file)."""
    match = re.search(r"^\s*#\[cfg\(test\)\]\s*\n\s*(pub\s+)?mod\s+\w+\s*\{", text, re.M)
    return text[: match.start()] if match else text


TOKEN_START = re.compile(r"//|/\*|(?<![\w])b?r#*\"|(?<![\w])b\"|\"|'(?:\\.|[^\\'\n])'")
BLOCK = re.compile(r"/\*|\*/")
STR_BODY = re.compile(r'(?:\\.|[^"\\])*"', re.S)


def strip_comments(text):
    """Remove comments (nested), string and char literals, while
    keeping line breaks: a path cited in a string or a
    comment is not a use."""
    out, i, n = [], 0, len(text)
    while True:
        m = TOKEN_START.search(text, i)
        if not m:
            out.append(text[i:])
            break
        out.append(text[i:m.start()])
        tok, j = m.group(0), m.start()
        if tok == "//":
            e = text.find("\n", j)
            i = n if e < 0 else e
        elif tok == "/*":
            depth, k = 1, m.end()
            while depth:
                mm = BLOCK.search(text, k)
                if not mm:
                    k = n
                    break
                depth += 1 if mm.group(0) == "/*" else -1
                k = mm.end()
            out.append("\n" * text.count("\n", j, k))
            i = k
        elif tok[0] == "'":
            out.append("' '")
            i = m.end()
        elif "r" in tok:
            hashes = tok.count("#")
            e = text.find('"' + "#" * hashes, m.end())
            e = n if e < 0 else e + 1 + hashes
            out.append('""' + "\n" * text.count("\n", j, e))
            i = e
        else:
            mm = STR_BODY.match(text, m.end())
            e = mm.end() if mm else n
            out.append('""' + "\n" * text.count("\n", j, e))
            i = e
    return "".join(out)


_STRIPPED = {}


def stripped(path):
    """Comment-free text of a file, cached for one extraction."""
    if path not in _STRIPPED:
        _STRIPPED[path] = strip_comments(rd(path))
    return _STRIPPED[path]


def loc(text):
    return sum(1 for line in text.splitlines() if line.strip())


def refs(text, prefix):
    """Names reached by `prefix::name` or `prefix::{a, b::{..}, c}` (nested
    trees). Returns a Counter name -> occurrences."""
    out = collections.Counter()
    for match in re.finditer(prefix + r"\s*::\s*(\w+)", text):
        out[match.group(1)] += 1
    for match in re.finditer(prefix + r"\s*::\s*\{", text):
        i, depth, cur, parts = match.end(), 1, "", []
        while i < len(text) and depth > 0:
            ch = text[i]
            if ch == "{":
                depth += 1
            elif ch == "}":
                depth -= 1
                if depth == 0:
                    break
            if depth == 1 and ch == ",":
                parts.append(cur)
                cur = ""
            else:
                cur += ch
            i += 1
        parts.append(cur)
        for part in parts:
            head = re.match(r"\s*(\w+)", part)
            if head:
                out[head.group(1)] += 1
    return out


def rs_files(directory):
    found = []
    for base, _, files in os.walk(directory):
        found += [os.path.join(base, f) for f in files if f.endswith(".rs")]
    return sorted(found)


def pub_items(text):
    """Top-level public items (functions, types, traits)."""
    items = re.findall(r"^pub\s+(?:const\s+|async\s+|unsafe\s+)*(fn|struct|enum|trait|type)\s+(\w+)", text, re.M)
    return [f"{kind} {name}" for kind, name in items]


def cargo_metadata(root):
    from . import cargo_lite
    return cargo_lite.metadata(root)


MOD_ITEM = re.compile(r"^[ \t]*(?:#\[[^\]]*\]\s*)*(pub(?:\([^)]*\))?\s+)?mod\s+(\w+)\s*;", re.M)
MOD_DECL = re.compile(r"^\s*(?:#\[[^\]]*\]\s*)*(?:pub(?:\([^)]*\))?\s+)?mod\s+(\w+)\s*;", re.M)
PATH_ATTR = re.compile(r"#\[path\s*=\s*\"([^\"]+)\"\]\s*(?:pub(?:\([^)]*\))?\s+)?mod\s+(\w+)\s*;")


def _target_files(src_path):
    """Files of a target: its root and the modules it declares
    (`mod x;`), recursively. The other files of the folder (library,
    other binaries) are not part of it."""
    seen, stack = [], [src_path]
    while stack:
        path = stack.pop()
        if path in seen or not os.path.isfile(path):
            continue
        seen.append(path)
        text = stripped(path)
        name = os.path.basename(path)
        # Submodule folder: the file's own folder for main.rs, lib.rs and
        # mod.rs; otherwise the sibling `name/` folder.
        sub = os.path.dirname(path) if name in ("main.rs", "lib.rs", "mod.rs") or path == src_path else path[:-3]
        if path == src_path and name not in ("main.rs", "lib.rs", "mod.rs"):
            # bin `src/bin/outil.rs`: its modules live in `src/bin/outil/`.
            sub = path[:-3]
        explicit = {m: os.path.normpath(os.path.join(os.path.dirname(path), p)) for p, m in PATH_ATTR.findall(text)}
        for mod in MOD_DECL.findall(text):
            if mod in explicit:
                stack.append(explicit[mod])
                continue
            for cand in (os.path.join(sub, mod + ".rs"), os.path.join(sub, mod, "mod.rs")):
                if os.path.isfile(cand):
                    stack.append(cand)
                    break
    return seen


def launched(text, launch_re, target_names, any_dir=False):
    """Targets launched by a text: `--bin x`, `--example x`, `--test x`,
    or a path `release/x` (`/x` for scripts)."""
    flag_re, dir_re, slash_re = launch_re
    hits = set()
    for m in flag_re.finditer(text):
        kind = m.group(1)[2:]
        if m.group(2) in target_names[kind]:
            hits.add(f"{kind}:{m.group(2)}")
    for m in (slash_re if any_dir else dir_re).finditer(text):
        if m.group(1) in target_names["bin"]:
            hits.add(f"bin:{m.group(1)}")
    return hits


def cargo_commands(text, packages=None):
    """Logical cargo commands (lines joined on `\\`) that target this
    repository: `--manifest-path` is excluded, as are packages outside the workspace."""
    packages_known = packages
    out, buf, start = [], "", 0
    for line_no, line in enumerate(text.splitlines(), 1):
        if not buf:
            start = line_no
        stripped = line.rstrip()
        if stripped.endswith("\\"):
            buf += stripped[:-1] + " "
            continue
        cmd = buf + stripped
        buf = ""
        if not re.search(r"\bcargo\b", cmd) or "--manifest-path" in cmd:
            continue
        packages = re.findall(r"(?:-p|--package)[ =]+([\w-]+)", cmd)
        if packages_known is not None and any(p not in packages_known for p in packages):
            continue
        out.append((start, cmd))
    return out


VALUE_FLAGS = {"--features", "-F", "-j", "--jobs", "--target", "--profile", "--target-dir", "--manifest-path",
               "--color", "--message-format", "-Z", "--config"}


def triggers(text):
    """Workflow events, in block form (`pull_request:`, `- push`) or flow form (`on: [pull_request, push]`)."""
    flow = " ".join(re.findall(r"^\s*[\"']?on[\"']?\s*:\s*([^\n#]+)", text, re.M))

    def has(ev):
        return bool(re.search(rf"\b{ev}\b", flow) or re.search(rf"^\s*(?:-\s*)?{ev}\b(?![\w-])", text, re.M))
    return {"pr": has("pull_request"), "push": has("push"), "schedule": has("schedule")}


def parse_cargo(line):
    """One cargo command: verb, packages, targets, test filter and scope.
    `cargo test -p x --bin y` runs the unit tests of `y` only, not those of
    the library; `--no-run` compiles without running; `-- --ignored` runs only
    ignored tests."""
    toks = line.split()
    try:
        k = next(i for i, t in enumerate(toks) if t == "cargo" or t.endswith("/cargo"))
    except StopIteration:
        return None
    rest = [t for t in toks[k + 1:] if not t.startswith("+")]
    if not rest:
        return None
    verb = rest[0]
    if verb == "nextest" and len(rest) > 1 and rest[1] == "run":
        verb, rest = "test", rest[1:]
    if verb not in ("test", "build", "check", "clippy", "run", "bench", "doc", "t", "b", "c", "r"):
        return None
    verb = {"t": "test", "b": "build", "c": "check", "r": "run"}.get(verb, verb)
    out = {"verb": verb, "packages": [], "exclude": [], "targets": [], "filter": None, "workspace": False,
           "lib": False, "all_targets": False, "no_run": False, "doc": False, "features": [], "all_features": False,
           "ignored_only": False}
    i, after = 1, []
    while i < len(rest):
        tok = rest[i]
        val = rest[i + 1] if i + 1 < len(rest) else None
        if tok == "--":
            after = rest[i + 1:]
            break
        if "=" in tok and tok.startswith("--"):
            tok, val = tok.split("=", 1)
            i -= 1
        if tok in ("-p", "--package"):
            out["packages"].append(val)
            i += 2
            continue
        if tok == "--exclude":
            out["exclude"].append(val)
            i += 2
            continue
        if tok in ("--bin", "--test", "--example", "--bench"):
            out["targets"].append(f"{tok[2:]}:{val}")
            i += 2
            continue
        if tok in ("--features", "-F"):
            out["features"] += [f for f in re.split(r"[ ,]+", (val or "").strip("\"'")) if f]
            i += 2
            continue
        if tok in VALUE_FLAGS:
            i += 2
            continue
        if tok in ("--bins", "--tests", "--examples", "--benches"):
            out["targets"].append(f"{tok[2:-1]}:*")
        elif tok == "--lib":
            out["lib"] = True
        elif tok in ("--workspace", "--all"):
            out["workspace"] = True
        elif tok == "--all-targets":
            out["all_targets"] = True
        elif tok == "--no-run":
            out["no_run"] = True
        elif tok == "--doc":
            out["doc"] = True
        elif tok == "--all-features":
            out["all_features"] = True
        elif (verb == "test" and out["filter"] is None and not tok.startswith(("-", "$", '"', "'", "|", ">", "&"))
              and re.match(r"^[a-z_][\w:]*$", tok)):
            out["filter"] = tok
        elif tok in ("|", "&&", ";", "||", ">", "2>&1"):
            break
        i += 1
    out["ignored_only"] = "--ignored" in after
    # Without explicit target selection, `cargo test` runs the library, bins and tests.
    out["lib"] = out["lib"] or out["all_targets"] or not out["targets"]
    return out


FLAG_RE = re.compile(r"\"(--[a-z][a-z0-9-]{2,})\"")


def extract(root, metadata=None):
    root = os.path.abspath(root)
    _STRIPPED.clear()
    meta = metadata or cargo_metadata(root)
    if not meta:
        return None
    ws_names = {p["name"] for p in meta["packages"]}

    def rel(path):
        # Workflow literals, Git paths and the repository inventory use "/".
        return os.path.relpath(path, root).replace(os.sep, "/")

    crates, targets = {}, []
    lib_dirs = {}
    texts = {}        # (crate, mod) -> [(rel, stripped, prod, test, Lines)]
    lib_texts = {}    # crate -> (rel, stripped, prod, test, Lines)
    root_tests = {}   # crate -> [(rel, test text, Lines)] for `#[cfg(test)] mod x;` of lib.rs
    renames = {}
    for pkg in meta["packages"]:
        cdir = os.path.dirname(pkg["manifest_path"])
        if not os.path.abspath(cdir).startswith(root):
            continue
        name = pkg["name"]
        lib = [t for t in pkg["targets"] if "lib" in t["kind"] or "rlib" in t["kind"]]
        ident = (lib[0]["name"] if lib else name).replace("-", "_")
        normal = [d["name"] for d in pkg["dependencies"] if d.get("kind") is None]
        deps = sorted({d for d in normal if d in ws_names})
        dev = sorted({d["name"] for d in pkg["dependencies"] if d["name"] in ws_names and d.get("kind") == "dev"})
        ext = sorted({d for d in normal if d not in ws_names})
        renames[name] = {d["rename"].replace("-", "_"): d["name"] for d in pkg["dependencies"]
                         if d.get("rename") and d["name"] in ws_names}
        mods = {}
        if lib:
            lib_path = lib[0]["src_path"]
            src_dir = os.path.dirname(lib_path)
            lib_dirs[name] = src_dir
            lib_raw = rd(lib_path)
            lib_st = stripped(lib_path)
            lib_prod, lib_test = rr.split_tests(lib_st)
            lib_texts[name] = (rel(lib_path), lib_st, lib_prod, lib_test, rr.Lines(lib_st))
            for match in MOD_ITEM.finditer(lib_raw):
                mod = match.group(2)
                attrs = match.group(0)
                files = []
                single = os.path.join(src_dir, mod + ".rs")
                folder = os.path.join(src_dir, mod)
                if os.path.exists(single):
                    files.append(single)
                if os.path.isdir(folder):
                    files += rs_files(folder)
                cfgs = re.findall(r"#\[\s*cfg\s*\((.*?)\)\s*\]", attrs, re.S)
                if any(rr.is_test_cfg(c) for c in cfgs):
                    # unit test module of the crate root, not library code
                    root_tests.setdefault(name, [])
                    for f in files:
                        st = stripped(f)
                        root_tests[name].append((rel(f), st, rr.Lines(st)))
                    continue
                ftexts, tests, raw_text = [], [], ""
                for f in files:
                    raw_text += rd(f)
                    st = stripped(f)
                    prod, test = rr.split_tests(st)
                    lines = rr.Lines(st)
                    ftexts.append((rel(f), None, prod, test, lines))
                    tests += [{"name": n, "path": rel(f), "line": lines(o), "ignored": ig} for n, o, ig in rr.unit_tests(st)]
                texts[(name, mod)] = ftexts
                main_file = files[0] if files else lib_path
                main_prod = ftexts[0][2] if ftexts else ""
                mods[mod] = {
                    "files": len(files),
                    "loc": loc(raw_text),
                    "pub": bool(match.group(1)),
                    "path": rel(main_file),
                    "line": lib_raw[: match.start(2)].count("\n") + 1,
                    "reexported": False,
                    "items": [f"{k} {n}" for k, n in re.findall(
                        r"^pub\s+(?:const\s+|async\s+|unsafe\s+)*(fn|struct|enum|trait|type)\s+(\w+)", main_prod, re.M)][:40],
                    "all_files": [rel(f) for f in files],
                    "cfg": [c.strip() for c in cfgs],
                    "unit_tests": tests,
                    "_pub": rr.pub_names(main_prod),
                    "_traits": set(re.findall(r"^pub(?:\s*\([^)]*\))?\s+(?:unsafe\s+)?trait\s+(\w+)", main_prod, re.M)),
                }
        crate_text = "".join(stripped(f) for f in rs_files(os.path.join(cdir, "src")))
        all_text = "".join(stripped(f) for f in rs_files(cdir))
        dep_idents = {d: d.replace("-", "_") for d in deps}
        dep_idents.update({d: r for r, d in renames[name].items() if d in deps})
        crates[name] = {
            "ident": ident,
            "deps": deps,
            "dev_deps": dev,
            "ext": ext,
            "mods": mods,
            "dir": rel(cdir),
            "lib": rel(lib[0]["src_path"]) if lib else None,
            "manifest": rel(pkg["manifest_path"]),
            "deps_used": sorted(d for d in deps if re.search(r"(?<!\w)" + dep_idents[d] + r"\b", crate_text)),
            "deps_any": sorted(d for d in deps if re.search(r"(?<!\w)" + dep_idents[d] + r"\b", all_text)),
        }
        for tgt in pkg["targets"]:
            kind = tgt["kind"][0]
            if kind in ("lib", "rlib", "proc-macro", "custom-build"):
                continue
            files = _target_files(tgt["src_path"])
            raw = "".join(rd(f) for f in files)
            ftexts, tests = [], []
            for f in files:
                st = stripped(f)
                prod, test = (st, rr._blank(st)) if kind in ("test", "bench") else rr.split_tests(st)
                lines = rr.Lines(st)
                ftexts.append((rel(f), st, prod, test, lines))
                tests += [{"name": n, "path": rel(f), "line": lines(o), "ignored": ig} for n, o, ig in rr.unit_tests(st)]
            targets.append(
                {
                    "crate": name,
                    "kind": kind,
                    "name": tgt["name"],
                    "path": rel(tgt["src_path"]),
                    "files": [rel(f) for f in files],
                    "loc": loc(raw),
                    "flags": sorted(set(FLAG_RE.findall(raw))) if kind == "bin" else [],
                    "unit_tests": tests,
                    "_texts": ftexts,
                }
            )

    res = Resolution(crates, lib_texts, texts, renames)
    for name, crate in crates.items():
        for mod_name, mod in crate["mods"].items():
            uses, xuses, at, tuse, unresolved = res.scan_module(name, mod_name, texts[(name, mod_name)])
            mod["uses"], mod["use_at"], mod["test_uses"], mod["unresolved"] = uses, at, tuse, unresolved
            if xuses:
                mod["xuses"] = xuses
            mod["reexported"] = mod_name in res.reexported.get(name, set())
            mod["macros"] = sorted(res.macro_names.get((name, mod_name), []))
        crate["root_items"] = {k: v for k, v in sorted(res.root_items.get(name, {}).items())}
        crate["root_tests"] = []
        crate["root_test_uses"] = {}
        for relp, st, lines in root_tests.get(name, []):
            crate["root_tests"] += [{"name": n, "path": relp, "line": lines(o), "ignored": ig} for n, o, ig in rr.unit_tests(st)]
            for nid, where in res.scan_refs(name, None, [(relp, st, st, st, lines)], test=True)[0].items():
                crate["root_test_uses"].setdefault(nid, where[1:3])
        if name in lib_texts:
            relp, st, prod, test, lines = lib_texts[name]
            crate["root_tests"] += [{"name": n, "path": relp, "line": lines(o), "ignored": ig} for n, o, ig in rr.unit_tests(test)]
            for nid, where in res.scan_refs(name, None, [(relp, st, test, test, lines)], test=True)[0].items():
                crate["root_test_uses"].setdefault(nid, where[1:3])
    for mod in (m for c in crates.values() for m in c["mods"].values()):
        mod.pop("_pub", None)
        mod.pop("_traits", None)

    for tgt in targets:
        found, unresolved = res.scan_refs(tgt["crate"], None, tgt["_texts"], target=True)
        tested, _ = res.scan_refs(tgt["crate"], None, tgt["_texts"], test=True, target=True)
        uses = collections.defaultdict(set)
        for nid in found:
            c, m = nid.split("::", 1)
            uses[c].add(m)
        tgt["uses"] = {c: sorted(ms) for c, ms in sorted(uses.items())}
        tgt["use_at"] = {nid: v[1:] for nid, v in sorted(found.items())}
        tgt["test_uses"] = {nid: v[1:3] for nid, v in sorted(tested.items()) if nid not in found}
        tgt["unresolved"] = unresolved
        tgt.pop("_texts")
    texts.clear()

    # Test names per crate (to check `cargo test` filters).
    test_names = {}
    for name, crate in crates.items():
        cands = set()
        cdir = os.path.join(root, crate["dir"])
        for path in rs_files(cdir):
            relp = os.path.relpath(path, cdir)
            parts = relp[:-3].split(os.sep)
            if parts and parts[0] in ("src", "tests", "examples", "benches"):
                parts = parts[1:]
            parts = [p for p in parts if p not in ("lib", "main", "mod")]
            modpath = "::".join(parts)
            text = rd(path)
            for fn in re.findall(r"\bfn\s+(\w+)", text):
                cands.add(fn)
                if modpath:
                    cands.add(f"{modpath}::{fn}")
                    cands.add(f"{modpath}::tests::{fn}")
            for sub in re.findall(r"\bmod\s+(\w+)", text):
                cands.add(f"{modpath}::{sub}" if modpath else sub)
            if modpath:
                cands.add(modpath)
        test_names[name] = sorted(cands)

    # Workflows: launched targets, packages, test filters, broken references.
    workflows = {}
    wdir = os.path.join(root, ".github", "workflows")
    target_names = collections.defaultdict(set)
    for tgt in targets:
        target_names[tgt["kind"]].add(tgt["name"])
    all_names = "|".join(sorted({re.escape(t["name"]) for t in targets}, key=len, reverse=True))
    launch_re = (
        re.compile(r"(--bin|--example|--test|--bench)[ =]+(" + all_names + r")(?![\w-])"),
        re.compile(r"(?:release|debug)/(" + all_names + r")(?![\w-])"),
        re.compile(r"/(" + all_names + r")(?![\w-])"),
    )
    for fname in sorted(os.listdir(wdir)) if os.path.isdir(wdir) else []:
        text = rd(os.path.join(wdir, fname))
        hits, broken = launched(text, launch_re, target_names), set()
        commands = cargo_commands(text, ws_names)
        cargo_lines = "\n".join(cmd for _, cmd in commands)
        for flag, kind in (("--bin", "bin"), ("--example", "example"), ("--test", "test")):
            for ref in re.findall(re.escape(flag) + r"[ =]+([A-Za-z][\w-]*)", cargo_lines):
                if ref not in target_names[kind]:
                    broken.add(f"{kind}:{ref}")
        packages = {p for _, cmd in commands for p in re.findall(r"(?:-p|--package)[ =]+([\w-]+)", cmd)}
        for pkg in packages - set(crates):
            broken.add(f"package:{pkg}")
        filters, builds = [], []
        for line_no, line in commands:
            run = parse_cargo(line)
            if not run:
                continue
            run["line"] = line_no
            builds.append(run)
            if run["verb"] != "test" or run["doc"]:
                continue
            for pkg in run["packages"] or (["*"] if run["workspace"] else []):
                filters.append({"package": pkg, "filter": run["filter"], "line": line_no, "lib": run["lib"],
                                "targets": run["targets"], "no_run": run["no_run"], "ignored_only": run["ignored_only"],
                                "exclude": run["exclude"]})
        research = sorted(set(re.findall(r"research/[A-Za-z0-9_/.-]+\.rs", text)))
        workflows[fname] = {
            "targets": sorted(hits),
            "packages": sorted(packages),
            "calls": sorted(set(re.findall(r"uses:\s*\./\.github/workflows/([\w.-]+)", text))),
            "dispatch": "workflow_dispatch" in text,
            **triggers(text),
            "selfhosted": "self-hosted" in text,
            "broken": sorted(broken),
            "filters": filters,
            "builds": builds,
            "research": research,
            "scripts": sorted(set(re.findall(r"\b(scripts/[\w./-]+\.(?:sh|py))", text))),
        }

    scripts = {}
    if os.path.isdir(os.path.join(root, "scripts")):
        for base, _, files in os.walk(os.path.join(root, "scripts")):
            for fname in files:
                path = os.path.join(base, fname)
                if not fname.endswith((".sh", ".py", ".rs")):
                    continue
                text = rd(path)
                hits = {h for h in launched(text, launch_re, target_names, any_dir=True) if not h.startswith(("test:", "bench:"))}
                if hits:
                    scripts[rel(path)] = sorted(hits)

    research_files = sorted(rel(p) for p in rs_files(os.path.join(root, "research")))
    docs = []
    ddir = os.path.join(root, "docs")
    for base, _, files in os.walk(ddir):
        for fname in files:
            if fname.endswith(".md"):
                path = os.path.join(base, fname)
                text = rd(path)
                title = re.search(r"^#\s+(.+)$", text, re.M)
                cited = sorted(set(re.findall(r"(?<![\w/.:-])((?:[A-Za-z0-9_.-]+/)+[A-Za-z0-9_.-]+\.(?:rs|sh|py|toml|go|ts|js))\b", text)))
                docs.append({"path": rel(path), "title": title.group(1).strip() if title else fname, "cited": cited})
    docs.sort(key=lambda d: d["path"])

    _STRIPPED.clear()
    return {
        "crates": crates,
        "targets": targets,
        "workflows": workflows,
        "scripts": scripts,
        "test_names": test_names,
        "research_files": research_files,
        "docs": docs,
    }


def scan_external(repos, targets):
    """Search other repositories for launches of the
    bins and examples of the analyzed repository. `repos`: {name: path}."""
    hits = collections.defaultdict(set)
    commits = {}
    kinds = collections.defaultdict(set)
    for t in targets:
        if t["kind"] in ("bin", "example"):
            kinds[t["name"]].add(t["kind"])
    names = "|".join(sorted((re.escape(n) for n in kinds), key=len, reverse=True))
    pat = re.compile(r"(--bin|--example)[ =]+(" + names + r")(?![\w-])|(?:release|debug)/(" + names + r")(?![\w-])")
    for name, path in repos.items():
        try:
            commits[name] = subprocess.check_output(["git", "rev-parse", "--short", "HEAD"], cwd=path, text=True).strip()
        except (OSError, subprocess.CalledProcessError):
            commits[name] = None
        for sub in (".github/workflows", "ops", "sml", "scripts"):
            for base, _, files in os.walk(os.path.join(path, sub)):
                for fname in files:
                    if not fname.endswith(TEXT_SUFFIXES):
                        continue
                    fpath = os.path.join(base, fname)
                    if os.path.getsize(fpath) > 2_000_000:
                        continue
                    text = rd(fpath)
                    where = f"{name}/{os.path.relpath(fpath, path)}"
                    for m in pat.finditer(text):
                        if m.group(2):
                            kind = "bin" if m.group(1) == "--bin" else "example"
                            if kind in kinds[m.group(2)]:
                                hits[f"{kind}:{m.group(2)}"].add(where)
                        elif "bin" in kinds[m.group(3)]:
                            hits[f"bin:{m.group(3)}"].add(where)
    return {"repos": commits, "hits": {k: sorted(v) for k, v in sorted(hits.items())}}
