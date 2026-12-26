"""Lecture statique d'un workspace Rust (crates, modules, cibles, workflows).

Produit un dictionnaire « brut » : crates, modules de bibliothèque et leurs
`use`, cibles cargo (bins, exemples, tests, benchs), workflows et scripts qui
les lancent, filtres `cargo test`, drapeaux de ligne de commande et noms de
fonctions. Aucune dépendance hors bibliothèque standard ; seul `cargo metadata`
n'est exécuté : les manifestes sont lus par `cargo_lite`.
"""

import collections
import json
import os
import re
import subprocess

TEXT_SUFFIXES = (".rs", ".yml", ".yaml", ".sh", ".py", ".toml", ".md")


def rd(path):
    from .walk import read_text
    return read_text(path)


def strip_tests(text):
    """Retire le bloc `#[cfg(test)] mod x {` et tout ce qui suit (heuristique
    usuelle du dépôt : le module de tests est en fin de fichier)."""
    match = re.search(r"^\s*#\[cfg\(test\)\]\s*\n\s*(pub\s+)?mod\s+\w+\s*\{", text, re.M)
    return text[: match.start()] if match else text


CHAR_LIT = re.compile(r"'(?:\\.|[^\\'\n])'")
RAW_STR = re.compile(r'b?r(#*)"')


def strip_comments(text):
    """Retire commentaires (imbriqués), chaînes et caractères littéraux, en
    gardant les sauts de ligne : un chemin cité dans une chaîne ou un
    commentaire n'est pas un usage."""
    out, i, n = [], 0, len(text)
    while i < n:
        c = text[i]
        if c == "/" and text.startswith("//", i):
            j = text.find("\n", i)
            i = n if j < 0 else j
            continue
        if c == "/" and text.startswith("/*", i):
            depth, i = 1, i + 2
            while i < n and depth:
                if text.startswith("/*", i):
                    depth, i = depth + 1, i + 2
                elif text.startswith("*/", i):
                    depth, i = depth - 1, i + 2
                else:
                    if text[i] == "\n":
                        out.append("\n")
                    i += 1
            continue
        if c in "rb" and (i == 0 or not (text[i - 1].isalnum() or text[i - 1] == "_")):
            m = RAW_STR.match(text, i)
            if m:
                end = text.find('"' + m.group(1), m.end())
                end = n if end < 0 else end + 1 + len(m.group(1))
                out.append('""' + "\n" * text.count("\n", i, end))
                i = end
                continue
        if c == '"':
            j = i + 1
            while j < n and text[j] != '"':
                j += 2 if text[j] == "\\" else 1
            out.append('""' + "\n" * text.count("\n", i, j))
            i = j + 1
            continue
        if c == "'":
            m = CHAR_LIT.match(text, i)
            if m:
                out.append("' '")
                i = m.end()
                continue
        out.append(c)
        i += 1
    return "".join(out)


def loc(text):
    return sum(1 for line in text.splitlines() if line.strip())


def refs(text, prefix):
    """Noms atteints par `prefix::nom` ou `prefix::{a, b::{..}, c}` (arbres
    imbriqués). Renvoie un Counter nom -> occurrences."""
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
    """Éléments publics de premier niveau (fonctions, types, traits)."""
    items = re.findall(r"^pub\s+(?:const\s+|async\s+|unsafe\s+)*(fn|struct|enum|trait|type)\s+(\w+)", text, re.M)
    return [f"{kind} {name}" for kind, name in items]


def cargo_metadata(root):
    from . import cargo_lite
    return cargo_lite.metadata(root)


MOD_DECL = re.compile(r"^\s*(?:#\[[^\]]*\]\s*)*(?:pub(?:\([^)]*\))?\s+)?mod\s+(\w+)\s*;", re.M)
PATH_ATTR = re.compile(r"#\[path\s*=\s*\"([^\"]+)\"\]\s*(?:pub(?:\([^)]*\))?\s+)?mod\s+(\w+)\s*;")


def _target_files(src_path):
    """Fichiers d'une cible : sa racine et les modules qu'elle déclare
    (`mod x;`), récursivement. Les autres fichiers du dossier (bibliothèque,
    autres binaires) n'en font pas partie."""
    seen, stack = [], [src_path]
    while stack:
        path = stack.pop()
        if path in seen or not os.path.isfile(path):
            continue
        seen.append(path)
        text = strip_comments(rd(path))
        name = os.path.basename(path)
        # Dossier des sous-modules : celui du fichier pour main.rs, lib.rs et
        # mod.rs ; sinon le dossier frère `nom/`.
        sub = os.path.dirname(path) if name in ("main.rs", "lib.rs", "mod.rs") or path == src_path else path[:-3]
        if path == src_path and name not in ("main.rs", "lib.rs", "mod.rs"):
            # bin `src/bin/outil.rs` : ses modules vivent dans `src/bin/outil/`.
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
    """Cibles lancées par un texte : `--bin x`, `--example x`, `--test x`,
    ou un chemin `release/x` (`/x` pour les scripts)."""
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
    """Commandes cargo logiques (lignes jointes sur `\\`) qui visent ce
    dépôt : on écarte `--manifest-path` et les paquets hors du workspace."""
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


FLAG_RE = re.compile(r"\"(--[a-z][a-z0-9-]{2,})\"")


def extract(root, metadata=None):
    root = os.path.abspath(root)
    meta = metadata or cargo_metadata(root)
    if not meta:
        return None
    ws_names = {p["name"] for p in meta["packages"]}
    rel = lambda p: os.path.relpath(p, root)  # noqa: E731
    crates, targets = {}, []
    lib_dirs = {}
    for pkg in meta["packages"]:
        cdir = os.path.dirname(pkg["manifest_path"])
        if not os.path.abspath(cdir).startswith(root):
            continue
        name = pkg["name"]
        ident = name.replace("-", "_")
        normal = [d["name"] for d in pkg["dependencies"] if d.get("kind") is None]
        deps = sorted({d for d in normal if d in ws_names})
        dev = sorted({d["name"] for d in pkg["dependencies"] if d["name"] in ws_names and d.get("kind") == "dev"})
        ext = sorted({d for d in normal if d not in ws_names})
        lib = [t for t in pkg["targets"] if "lib" in t["kind"] or "rlib" in t["kind"]]
        mods = {}
        lib_text = ""
        if lib:
            lib_path = lib[0]["src_path"]
            src_dir = os.path.dirname(lib_path)
            lib_dirs[name] = src_dir
            lib_text = rd(lib_path)
            for match in re.finditer(
                r"^\s*(?:#\[[^\]]*\]\s*)*(pub(?:\([^)]*\))?\s+)?mod\s+(\w+)\s*;", lib_text, re.M
            ):
                mod = match.group(2)
                before = lib_text[max(0, match.start() - 200): match.start()].rstrip().splitlines()[-1:] or [""]
                if "cfg(test" in match.group(0) or "cfg(test" in before[0]:
                    continue  # module de tests unitaires, pas du code de bibliothèque
                files = []
                single = os.path.join(src_dir, mod + ".rs")
                folder = os.path.join(src_dir, mod)
                if os.path.exists(single):
                    files.append(single)
                if os.path.isdir(folder):
                    files += rs_files(folder)
                raw_text = "".join(rd(f) for f in files)
                body = strip_comments("".join(strip_tests(rd(f)) for f in files))
                uses = refs(body, r"crate")
                if len(files) == 1:
                    uses.update(refs(body, r"(?<!\w)super"))
                main_file = files[0] if files else lib_path
                mods[mod] = {
                    "files": len(files),
                    "loc": loc(raw_text),
                    "pub": bool(match.group(1)),
                    "uses": dict(uses),
                    "path": rel(main_file),
                    "line": lib_text[: match.start()].count("\n") + 1,
                    "reexported": bool(re.search(r"pub\s+use\s+(?:self::)?" + mod + r"::", lib_text)),
                    "items": pub_items(strip_tests(rd(main_file)))[:40],
                    "all_files": [rel(f) for f in files],
                }
            names = set(mods)
            for mod in mods.values():
                mod["uses"] = {u: n for u, n in mod["uses"].items() if u in names}
            for mod_name, mod in mods.items():
                mod["uses"].pop(mod_name, None)
        # Une dépendance normale utilisée seulement par tests/ ou examples/
        # devrait être une dev-dependency : on ne lit que src/.
        crate_text = "".join(strip_comments(rd(f)) for f in rs_files(os.path.join(cdir, "src")))
        all_text = "".join(strip_comments(rd(f)) for f in rs_files(cdir))
        crates[name] = {
            "ident": ident,
            "deps": deps,
            "dev_deps": dev,
            "ext": ext,
            "mods": mods,
            "dir": rel(cdir),
            "lib": rel(lib[0]["src_path"]) if lib else None,
            "manifest": rel(pkg["manifest_path"]),
            "deps_used": sorted(d for d in deps if re.search(r"(?<!\w)" + d.replace("-", "_") + r"\b", crate_text)),
            "deps_any": sorted(d for d in deps if re.search(r"(?<!\w)" + d.replace("-", "_") + r"\b", all_text)),
        }
        for tgt in pkg["targets"]:
            kind = tgt["kind"][0]
            if kind in ("lib", "rlib", "proc-macro", "custom-build"):
                continue
            files = _target_files(tgt["src_path"])
            text = "".join(rd(f) for f in files)
            targets.append(
                {
                    "crate": name,
                    "kind": kind,
                    "name": tgt["name"],
                    "path": rel(tgt["src_path"]),
                    "files": [rel(f) for f in files],
                    "loc": loc(text),
                    "flags": sorted(set(FLAG_RE.findall(text))) if kind == "bin" else [],
                    "_text": strip_comments(text),
                }
            )

    idents = {c["ident"]: n for n, c in crates.items()}
    for tgt in targets:
        uses = {}
        present = set(re.findall(r"\b(\w+)\s*::", tgt["_text"]))
        for ident, crate in idents.items():
            if ident not in present:
                continue
            hit = set(refs(tgt["_text"], r"(?<!\w)" + ident)) & set(crates[crate]["mods"])
            if hit:
                uses[crate] = sorted(hit)
        tgt["uses"] = uses

    # Usages entre crates depuis les modules de bibliothèque.
    for name, crate in crates.items():
        if name not in lib_dirs:
            continue
        for mod_name, mod in crate["mods"].items():
            text = strip_comments("".join(strip_tests(rd(os.path.join(root, f))) for f in mod["all_files"]))
            present = set(re.findall(r"\b(\w+)\s*::", text))
            for ident, other in idents.items():
                if other == name or ident not in present:
                    continue
                hit = refs(text, r"(?<!\w)" + ident)
                hit = {u: n for u, n in hit.items() if u in crates[other]["mods"]}
                if hit:
                    mod.setdefault("xuses", {})[other] = hit

    # Noms de tests par crate (pour vérifier les filtres `cargo test`).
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

    # Workflows : cibles lancées, paquets, filtres de tests, références cassées.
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
        filters = []
        for line_no, line in commands:
            if not re.search(r"cargo (?:\+\S+ )?(?:test|nextest run)\b", line):
                continue
            toks = line.split()
            pkg = filt = None
            started = skip = False
            for i, tok in enumerate(toks):
                if tok in ("test", "run") and not started:
                    started = True
                    continue
                if not started:
                    continue
                if tok == "--":
                    break
                if skip:
                    skip = False
                    continue
                if tok in ("-p", "--package"):
                    pkg = toks[i + 1] if i + 1 < len(toks) else None
                    skip = True
                    continue
                if tok in ("--features", "--test", "--example", "--bin", "-j", "--target", "--profile", "-F", "--target-dir", "--manifest-path"):
                    skip = True
                    continue
                if tok.startswith("-") or tok.startswith("$") or tok.startswith('"'):
                    continue
                if re.match(r"^[a-z_][\w:]*$", tok):
                    filt = tok
                    break
            if pkg and filt:
                filters.append({"package": pkg, "filter": filt, "line": line_no})
            elif not filt and (pkg or re.search(r"--(?:workspace|all)\b", line)) and "--doc" not in line:
                filters.append({"package": pkg or "*", "filter": None, "line": line_no})
        research = sorted(set(re.findall(r"research/[A-Za-z0-9_/.-]+\.rs", text)))
        workflows[fname] = {
            "targets": sorted(hits),
            "packages": sorted(packages),
            "calls": sorted(set(re.findall(r"uses:\s*\./\.github/workflows/([\w.-]+)", text))),
            "dispatch": "workflow_dispatch" in text,
            "pr": bool(re.search(r"^\s*pull_request", text, re.M)),
            "push": bool(re.search(r"^\s*push\s*:", text, re.M)),
            "schedule": bool(re.search(r"^\s*schedule\s*:", text, re.M)),
            "selfhosted": "self-hosted" in text,
            "broken": sorted(broken),
            "filters": filters,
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

    for tgt in targets:
        del tgt["_text"]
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
    """Cherche dans d'autres dépôts les lancements des
    bins et exemples du dépôt analysé. `repos` : {nom: chemin}."""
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
