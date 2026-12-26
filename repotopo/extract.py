"""Point d'entrée de l'extraction : combine les extracteurs par langage en un
seul dictionnaire brut (schéma de `rust.py`)."""

import os
import re

from . import polyglot, rust
from .walk import iter_files, read_text

DOC_CITE = re.compile(r"(?<![\w/.:-])((?:[A-Za-z0-9_.-]+/)+[A-Za-z0-9_.-]+\.(?:rs|sh|py|toml|go|ts|tsx|js|mjs))\b")
WHOLE_TESTS = {
    "python": re.compile(r"\bpytest\b|python3? -m (?:pytest|unittest)\b|\btox\b|\bnox\b"),
    "javascript": re.compile(r"\b(?:npm|pnpm|yarn|bun)\s+(?:run\s+)?test\b|\b(?:jest|vitest|mocha)\b"),
    "go": re.compile(r"\bgo test\b"),
}


def _empty():
    return {"crates": {}, "targets": [], "workflows": {}, "scripts": {}, "test_names": {},
            "research_files": [], "docs": [], "languages": {}}


def _workflow_meta(text):
    return {
        "calls": sorted(set(re.findall(r"uses:\s*\./\.github/workflows/([\w.-]+)", text))),
        "dispatch": "workflow_dispatch" in text,
        "pr": bool(re.search(r"^\s*pull_request", text, re.M)),
        "push": bool(re.search(r"^\s*push\s*:", text, re.M)),
        "schedule": bool(re.search(r"^\s*schedule\s*:", text, re.M)),
        "selfhosted": "self-hosted" in text,
        # Un workflow qui récupère un autre dépôt peut citer ses chemins à lui.
        "foreign": bool(re.search(r"^\s*repository:\s*\S|\bgit clone\b|\bgh repo clone\b|https://github\.com/[\w.-]+/[\w.-]+\.git", text, re.M)),
        "scripts": sorted(set(re.findall(r"(?<![\w/.-])((?:\./)?[\w.-]+(?:/[\w.-]+)*\.(?:sh|py|js|mjs|ts))\b", text))),
    }


TOKEN = re.compile(r"[\w@][\w./@-]*")
PYMOD = re.compile(r"python[\d.]* -m ([\w.]+)")


def _launch_index(targets):
    """Chaînes de lancement connues -> cibles. La recherche se fait par jetons
    (dictionnaire), pas par une alternance géante (trop lente)."""
    by = {}
    for t in targets:
        for s in t.get("launch", []):
            if s and len(s) > 2:
                by.setdefault(s.removeprefix("./").rstrip("/"), set()).add(f"{t['kind']}:{t['name']}")
    return by


def _launched(corpus, by):
    hits = set()
    if not by:
        return hits
    for tok in TOKEN.findall(corpus):
        tok = tok.removeprefix("./").rstrip("/.")
        if tok in by:
            hits |= by[tok]
    for mod in PYMOD.findall(corpus):
        hits |= by.get(f"python -m {mod}", set())
    return hits


REEXPORT = re.compile(r"^\s*(?:pub\s+use\b|pub\s+mod\b|from\s+\S+\s+import\b|import\s+\S+|export\s+(?:\*|\{[^}]*\})\s+from\b|export\s+\*)")
IGNORABLE = re.compile(r"^\s*(?:$|//|#|/\*|\*|\"\"\"|'''|__all__|package\s|[})\]]|\w+,\s*$)")


def mark_facades(root, raw, max_loc=8):
    """Un module court dont toutes les lignes utiles réexportent est une façade
    (compatibilité), pas du code mort."""
    for crate in raw["crates"].values():
        for mod in crate["mods"].values():
            if mod["loc"] > max_loc or not mod.get("all_files"):
                continue
            lines = [line for f in mod["all_files"] for line in read_text(os.path.join(root, f)).splitlines()]
            useful = [line for line in lines if not IGNORABLE.match(line)]
            mod["facade"] = bool(useful) and all(REEXPORT.match(line) for line in useful)


def extract(root, max_files=None):
    root = os.path.abspath(root)
    files = iter_files(root, max_files) if max_files else iter_files(root)
    raw = _empty()
    if os.path.exists(os.path.join(root, "Cargo.toml")):
        try:
            got = rust.extract(root)
        except Exception as err:  # noqa: BLE001 - un manifeste illisible ne bloque pas les autres langages
            got = None
            raw.setdefault("warnings", []).append(f"Rust ignoré : {err}")
        if got:
            for key in ("crates", "targets", "workflows", "scripts", "test_names", "research_files", "docs"):
                raw[key] = got[key]
            for c in raw["crates"].values():
                c["lang"] = "rust"
            for t in raw["targets"]:
                t["lang"] = "rust"
            raw["languages"]["rust"] = len(got["crates"])

    poly_targets = []
    for lang, fn in (("python", polyglot.python), ("javascript", polyglot.javascript), ("go", polyglot.golang)):
        try:
            got = fn(root, files)
        except RecursionError:
            got = None
        if not got:
            continue
        for name, crate in got["crates"].items():
            key = name if name not in raw["crates"] else f"{lang}:{name}"
            raw["crates"][key] = crate
            for t in got["targets"]:
                if t["crate"] == name:
                    t["crate"] = key
        raw["targets"] += got["targets"]
        poly_targets += got["targets"]
        raw["languages"][lang] = len(got["crates"])

    # Workflows pour les cibles non Rust (et métadonnées si Rust absent).
    by = _launch_index(poly_targets)
    langs = {c["lang"] for c in raw["crates"].values()}
    wdir = os.path.join(root, ".github", "workflows")
    for fname in sorted(os.listdir(wdir)) if os.path.isdir(wdir) and not os.path.islink(wdir) else []:
        if not fname.endswith((".yml", ".yaml")):
            continue
        text = read_text(os.path.join(wdir, fname))
        meta = _workflow_meta(text)
        wf = raw["workflows"].setdefault(fname, {"targets": [], "packages": [], "broken": [], "filters": [],
                                                 "research": [], **meta})
        for k, v in meta.items():
            wf.setdefault(k, v)
        corpus = text + "".join(read_text(os.path.join(root, s.removeprefix("./"))) for s in meta["scripts"])
        wf["targets"] = sorted(set(wf["targets"]) | _launched(corpus, by))
        for lang, rx in WHOLE_TESTS.items():
            if lang in langs and rx.search(corpus):
                for cname, crate in raw["crates"].items():
                    if crate["lang"] == lang:
                        wf["filters"].append({"package": cname, "filter": None, "line": 0})
        for s in meta["scripts"]:
            s = s.removeprefix("./")
            if s not in files:
                if s.startswith(("scripts/", "tools/", "ci/", ".github/")):
                    wf["broken"] = sorted(set(wf["broken"]) | {f"script:{s}"})

    if not raw["docs"]:
        for f in files:
            if f.endswith(".md") and f.count("/") <= 3:
                text = read_text(os.path.join(root, f))
                title = re.search(r"^#\s+(.+)$", text, re.M)
                raw["docs"].append({"path": f, "title": title.group(1).strip() if title else os.path.basename(f),
                                    "cited": sorted(set(DOC_CITE.findall(text)))})
    mark_facades(root, raw)
    raw["file_count"] = len(files)
    for t in raw["targets"]:
        t.pop("launch", None)
    return raw
