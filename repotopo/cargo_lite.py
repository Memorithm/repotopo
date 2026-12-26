"""Minimal equivalent of `cargo metadata --no-deps`, read directly from the
Cargo.toml (tomllib). No tool from the analyzed repository is run: no
cargo, no build.rs, no network."""

import glob
import os
import tomllib


def _load(path):
    with open(path, "rb") as handle:
        return tomllib.load(handle)


def _deps(manifest):
    out = []
    tables = [(manifest.get("dependencies", {}), None), (manifest.get("dev-dependencies", {}), "dev"),
              (manifest.get("build-dependencies", {}), "build")]
    for spec in manifest.get("target", {}).values():
        tables += [(spec.get("dependencies", {}), None), (spec.get("dev-dependencies", {}), "dev"),
                   (spec.get("build-dependencies", {}), "build")]
    for table, kind in tables:
        for key, val in table.items():
            name = val.get("package", key) if isinstance(val, dict) else key
            out.append({"name": name, "kind": kind, "rename": key if isinstance(val, dict) and "package" in val else None})
    return out


def _auto(base, sub):
    found = []
    folder = os.path.join(base, sub)
    for f in sorted(glob.glob(os.path.join(folder, "*.rs"))):
        found.append((os.path.basename(f)[:-3], f))
    for f in sorted(glob.glob(os.path.join(folder, "*", "main.rs"))):
        found.append((os.path.basename(os.path.dirname(f)), f))
    return found


def _targets(base, manifest, name):
    pkg = manifest.get("package", {})
    targets = []
    lib = manifest.get("lib", {})
    lib_path = os.path.join(base, lib.get("path", "src/lib.rs"))
    if os.path.exists(lib_path):
        targets.append({"kind": ["lib"], "name": lib.get("name", name.replace("-", "_")), "src_path": lib_path})
    for kind, key, sub in (("bin", "bin", "src/bin"), ("example", "example", "examples"), ("test", "test", "tests"), ("bench", "bench", "benches")):
        explicit = manifest.get(key, [])
        names, paths = set(), set()
        for t in explicit:
            tname = t.get("name")
            path = t.get("path")
            if not path:
                cand = [os.path.join(base, sub, f"{tname}.rs"), os.path.join(base, sub, tname or "", "main.rs")]
                if kind == "bin" and tname == name:
                    cand.insert(0, os.path.join(base, "src", "main.rs"))
                path = next((c for c in cand if os.path.exists(c)), cand[0])
            else:
                path = os.path.join(base, path)
            targets.append({"kind": [kind], "name": tname, "src_path": path})
            names.add(tname)
            paths.add(os.path.normpath(path))
        if pkg.get(f"auto{key}s", True) is False:
            continue
        # Cargo suppresses automatic discovery by source path as well as
        # by name. A renamed src/main.rs is still the same executable.
        inferred = _auto(base, sub)
        if kind == "bin":
            inferred.insert(0, (name, os.path.join(base, "src", "main.rs")))
        for tname, path in inferred:
            if tname not in names and os.path.normpath(path) not in paths:
                targets.append({"kind": [kind], "name": tname, "src_path": path})
    return [t for t in targets if t["name"] and os.path.exists(t["src_path"])]


def metadata(root):
    root = os.path.abspath(root)
    top = os.path.join(root, "Cargo.toml")
    if not os.path.exists(top):
        return None
    manifest = _load(top)
    members = []
    ws = manifest.get("workspace")
    if ws:
        excluded = {os.path.normpath(os.path.join(root, e)) for e in ws.get("exclude", [])}
        for pattern in ws.get("members", []):
            for d in sorted(glob.glob(os.path.join(root, pattern))):
                d = os.path.normpath(d)
                if d not in excluded and os.path.exists(os.path.join(d, "Cargo.toml")):
                    members.append(d)
    if manifest.get("package") and root not in members:
        members.insert(0, root)
    packages = []
    for d in members:
        m = manifest if d == root else _load(os.path.join(d, "Cargo.toml"))
        if "package" not in m:
            continue
        name = m["package"]["name"]
        packages.append({"name": name, "manifest_path": os.path.join(d, "Cargo.toml"),
                         "dependencies": _deps(m), "targets": _targets(d, m, name)})
    return {"packages": packages}
