"""Optional detailed layers from a repository profile:

* declared architecture maps (`overlays/*.json`): boxes and arrows drawn by
  hand for one layer, each claim carrying evidence checked against the code
  at every analysis;
* measured snapshots (`snapshots/*.json.gz`), for example activations of a
  checkpoint, with the digests of the source files they depend on: if the
  code changes, the snapshot is reported as stale.
"""

import glob
import gzip
import hashlib
import json
import os
import re

from .i18n import M, render
from .issues import make_issue


def sha256(path):
    h = hashlib.sha256()
    with open(path, "rb") as handle:
        for chunk in iter(lambda: handle.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def _find(root, rel, pattern):
    path = os.path.join(root, rel)
    if not os.path.exists(path):
        return None, M("overlay.file_missing")
    text = open(path, encoding="utf-8", errors="replace").read()
    m = re.search(pattern, text, re.M)
    if not m:
        return None, M("overlay.pattern_missing")
    return text[: m.start()].count("\n") + 1, None


def _result(ok, why, path, line, text):
    """Evidence result; `text` and `why` are messages, rendered in English
    next to their message form so that the report can translate them."""
    out = {"ok": ok, "path": path, "line": line, "text": render(text), "why": render(why) if why else None,
           "text_msg": text}
    if why:
        out["why_msg"] = why
    return out


def check(root, ev, data):
    """Check one piece of evidence; returns {ok, why, path, line, text}."""
    nodes = {n["id"]: n for n in data["nodes"]}
    if "pattern" in ev:
        line, err = _find(root, ev["file"], ev["pattern"])
        return _result(line is not None, err, ev["file"], line, M("overlay.present", pattern=ev["pattern"]))
    if "absent" in ev:
        files = sorted(glob.glob(os.path.join(root, ev["file"]), recursive=True)) if any(c in ev["file"] for c in "*?") else [os.path.join(root, ev["file"])]
        for f in files:
            if not os.path.exists(f):
                continue
            text = open(f, encoding="utf-8", errors="replace").read()
            m = re.search(ev["absent"], text, re.M)
            if m:
                rel = os.path.relpath(f, root)
                return _result(False, M("overlay.pattern_appeared"), rel, text[: m.start()].count("\n") + 1,
                               M("overlay.absent", pattern=ev["absent"]))
        return _result(True, None, ev["file"], None, M("overlay.absent", pattern=ev["absent"]))
    if "module" in ev:
        n = nodes.get(ev["module"])
        if not n:
            return _result(False, M("overlay.module_gone"), None, None, M("overlay.module_exists", module=ev["module"]))
        ok = n["status"] in ev["status"]
        return _result(ok, None if ok else M("overlay.status_became", status=n["status"]), n["path"], None,
                       M("overlay.status_is", module=ev["module"], statuses=" / ".join(ev["status"])))
    if "flag" in ev:
        owners = [t["name"] for t in data["targets"] if ev["flag"] in t["flags"]]
        return _result(bool(owners), None if owners else M("overlay.flag_missing"), None, None,
                       M("overlay.flag", flag=ev["flag"], owners=", ".join(owners) if owners else M("overlay.no_bin")))
    return _result(False, M("overlay.unknown"), None, None, json.dumps(ev))


def load(root, here, data):
    maps, snaps, issues = [], [], []
    for path in sorted(glob.glob(os.path.join(here, "overlays", "*.json"))):
        spec = json.load(open(path, encoding="utf-8"))
        rel_spec = "profile/" + os.path.relpath(path, here)
        stale = 0
        for kind in ("nodes", "edges", "notes"):
            for item in spec.get(kind, []):
                results = [check(root, ev, data) for ev in item.get("evidence", [])]
                item["checks"] = results
                ok = all(r["ok"] for r in results) if results else None
                item["verified"] = ok
                if ok is False:
                    stale += 1
                    missing = item.get("kind") == "missing" or kind == "notes"
                    name = item.get("title") or item.get("label") or item.get("id") or f"{item.get('from')} → {item.get('to')}"
                    bad = next(r for r in results if not r["ok"])
                    key = f"carte:{spec['id']}:{kind}:{item.get('id') or item.get('from', '') + '>' + item.get('to', '')}"
                    why = bad.get("why_msg") or bad.get("why") or ""
                    detail = (M("overlay.detail_at", text=bad["text_msg"], why=why, path=bad["path"], line=bad["line"])
                              if bad.get("line") else M("overlay.detail", text=bad["text_msg"], why=why))
                    issue = make_issue(key, "info" if missing else "élevé", "link_maybe_done" if missing else "stale_map",
                                       M("overlay.link_done.title" if missing else "overlay.stale.title", map=spec["title"], name=name),
                                       detail, M("overlay.link_done.fix" if missing else "overlay.stale.fix", spec=rel_spec),
                                       path=bad.get("path") or rel_spec, line=bad.get("line"))
                    issues.append(issue)
        spec["file"] = rel_spec
        spec["stale"] = stale
        maps.append(spec)
    for path in sorted(glob.glob(os.path.join(here, "snapshots", "*.json.gz"))):
        with gzip.open(path, "rt", encoding="utf-8") as handle:
            snap = json.load(handle)
        prov = snap.get("provenance", {})
        changed = []
        for rel, digest in prov.get("sources", {}).items():
            full = os.path.join(root, rel)
            if not os.path.exists(full) or sha256(full) != digest:
                changed.append(rel)
        snap["file"] = "profile/" + os.path.relpath(path, here)
        snap["changed_sources"] = changed
        if changed:
            fix = prov["refresh"] if prov.get("refresh") else M("snapshot.fix")
            issues.append(make_issue(f"instantane:{os.path.basename(path)}", "faible", "stale_snapshot",
                                     M("snapshot.title", title=snap.get("title", os.path.basename(path))),
                                     M("snapshot.detail", files=", ".join(changed)), fix, path=changed[0]))
        snaps.append(snap)
    return {"maps": maps, "snapshots": snaps, "issues": issues}
