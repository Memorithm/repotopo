"""Automatic inventory of a repository's layers (families named by a
prefix and a number: A27, R3, NIR-02, V2…) inferred from names: command-line flags, files
of code, documents and workflows. No fixed list: a new layer
appears as soon as a name carries it."""

import collections
import os
import re

# Prefixes that denote units, formats or versions, not layers.
STOP = {
    "f", "u", "i", "v", "x", "q", "k", "w", "b", "l", "n", "m", "t", "s", "o", "y", "z", "j",
    "sha", "utf", "bf", "fp", "md", "int", "uint", "arm", "win", "py", "gpt", "qwen", "llama", "mxfp",
    "nf", "iq", "pr", "top", "lr", "smollm", "ipv", "x86", "aarch", "cuda", "sm", "log", "base64", "rfc",
    "iso", "ed", "crc", "mix", "u8", "rust", "edition", "phi", "gemma", "mistral", "dim", "tmp",
}
WORD = re.compile(r"^([a-zA-Z]{1,5})(\d{1,3})([a-z]{0,2})$")
NUM = re.compile(r"^(\d{1,3})([a-z]{0,2})$")
PREFIX = re.compile(r"^[A-Za-z]{1,5}$")


def layer_id(prefix, number, suffix):
    prefix = prefix.upper()
    n = int(number)
    return (f"{prefix}{n}{suffix}" if len(prefix) == 1 else f"{prefix}-{n}{suffix}"), prefix, n


def tokens(name):
    words = [w for w in re.split(r"[-_./\s]+", name) if w]
    out = set()
    for i, w in enumerate(words):
        m = WORD.match(w)
        if m and m.group(1).lower() not in STOP:
            out.add(layer_id(*m.groups()))
            continue
        if NUM.match(w) and i > 0 and PREFIX.match(words[i - 1]) and words[i - 1].lower() not in STOP:
            n = NUM.match(w)
            if len(words[i - 1]) >= 2 or words[i - 1].isupper():
                out.add(layer_id(words[i - 1], n.group(1), n.group(2)))
    return out


def discover(raw, data, act):
    by = collections.defaultdict(lambda: {"flags": [], "code": [], "docs": [], "workflows": [], "files": []})
    tstatus = {t["id"]: t for t in data["targets"]}
    nstatus = {n["id"]: n for n in data["nodes"]}

    for t in data["targets"]:
        for flag in t["flags"]:
            for lid, fam, num in tokens(flag[2:]):
                by[(lid, fam, num)]["flags"].append({"target": t["id"], "flag": flag})
        for f in t["files"]:
            for key in tokens(os.path.splitext(os.path.basename(f))[0]):
                by[key]["code"].append(t["id"])
                by[key]["files"].append(f)
        for key in tokens(t["name"]):
            by[key]["code"].append(t["id"])
            by[key]["files"].append(t["path"])
    for cname, crate in raw["crates"].items():
        for mname, mod in crate["mods"].items():
            nid = f"{cname}::{mname}"
            sources = [(mname, mod["path"])] + [
                (os.path.splitext(os.path.basename(f))[0], f) for f in mod["all_files"]]
            for nm, source in sources:
                for key in tokens(nm):
                    by[key]["code"].append(nid)
                    by[key]["files"].append(source)
    for d in raw["docs"]:
        for key in tokens(os.path.splitext(os.path.basename(d["path"]))[0]):
            by[key]["docs"].append(d["path"])
    for w in raw["workflows"]:
        for key in tokens(w.rsplit(".", 1)[0]):
            by[key]["workflows"].append(w)

    # A name match does not establish that its CLI mode was invoked. In
    # particular, a launched parent executable may register an unused flag.
    # A public library API may be used out of repository. Neither is evidence
    # of dead code, nor is a static path evidence of runtime execution.
    layers = []
    for (lid, fam, num), r in by.items():
        code = sorted(set(r["code"]))
        code_refs = []
        for c in code:
            if c in nstatus:
                code_refs.append({"id": c, "kind": "module", "status": nstatus[c]["status"]})
            elif c in tstatus:
                code_refs.append({"id": c, "kind": tstatus[c]["kind"], "status": tstatus[c]["status"]})
        statuses = {c["status"] for c in code_refs}
        flag_refs = [{"target": target, "flag": flag, "target_status": tstatus[target]["status"]}
                     for target, flag in sorted({(f["target"], f["flag"]) for f in r["flags"]})]
        if statuses & {"produit", "workflow"}:
            state = "en_service"
            basis = "static_entry_path"
        elif statuses & {"jamais_lance", "bin_hors_ci"} or flag_refs:
            state = "lancable"
            basis = "declared_mode_or_unobserved_target"
        elif "api" in statuses:
            state = "api"
            basis = "public_api_external_use_unknown"
        elif statuses & {"test_ci", "test_seul"}:
            state = "tests"
            basis = "test_path_only"
        elif code:
            state = "non_atteint"
            basis = "no_static_consumer_found"
        else:
            state = "doc"
            basis = "name_in_document_or_workflow_only"
        last = max([act["last"].get(c, "") for c in code] + [""])
        recent = sum(act["recent"].get(c, 0) for c in code)
        layers.append({
            "id": lid, "family": fam, "num": num, "state": state,
            "activation_basis": basis,
            "flags": sorted({f"{f['target'].split(':')[-1]} {f['flag']}" for f in r["flags"]}),
            "flag_refs": flag_refs,
            "code": code, "code_refs": code_refs, "files": sorted(set(r["files"])),
            "docs": sorted(set(r["docs"])), "workflows": sorted(set(r["workflows"])),
            "last": last, "recent": recent,
        })
    fam_members = collections.defaultdict(list)
    for layer in layers:
        fam_members[layer["family"]].append(layer)
    families = []
    for fam, members in fam_members.items():
        substantive = [m for m in members if m["code"] or m["flags"]]
        if len(members) < 2 and not any(m["flags"] or m["docs"] or m["workflows"] for m in members):
            continue
        if not substantive and len(members) < 3:
            continue
        members.sort(key=lambda m: (m["num"], m["id"]))
        states = collections.Counter(m["state"] for m in members)
        live = [m for m in members if m["state"] == "en_service"]
        families.append({
            "family": fam, "members": [m["id"] for m in members], "states": dict(states),
            "latest": members[-1]["id"], "latest_live": live[-1]["id"] if live else None,
            "last": max(m["last"] for m in members), "recent": sum(m["recent"] for m in members),
            "size": sum(len(m["code"]) + len(m["docs"]) for m in members),
        })
    keep = {f["family"] for f in families}
    families.sort(key=lambda f: (-f["recent"], -f["size"]))
    layers = sorted((m for m in layers if m["family"] in keep), key=lambda m: (m["family"], m["num"], m["id"]))
    return {"classification_schema": "repotopo.layer-classification/v2", "families": families, "layers": layers}
