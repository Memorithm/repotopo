"""Optional local RepoTopo Studio handoff. No repository fetch or execution."""

import base64
import hashlib
import json
import os
from pathlib import Path, PurePosixPath
import re
import shutil
import stat
import subprocess
import tempfile
import threading

from . import engine, evidence, fetch, store

SCHEMA = "repotopo.studio/v1"
MAX_REPORT_BYTES = 64 * 1024 * 1024
MAX_MANIFEST_BYTES = 32 * 1024 * 1024
MAX_NODES = 10_000
MAX_EDGES = 100_000
MAX_ISSUES = 50_000
MAX_RECEIPTS = 10_000
SHA = re.compile(r"[0-9a-f]{40}")
DIGEST = re.compile(r"[0-9a-f]{64}")
RECEIPT_ID = re.compile(r"[0-9a-f]{12}")
BINARY_NAME = re.compile(r"RepoTopoStudio(?:-(?:Win64|Linux|Mac)-(?:Shipping|Development))?(?:\.exe)?", re.I)
_lock = threading.Lock()
_process = None


class StudioError(ValueError):
    """Invalid or unsupported Studio handoff."""


class StudioBusy(StudioError):
    pass


def _obj(value):
    if not isinstance(value, dict):
        raise StudioError("expected an object in the saved report")
    return value


def _array(value, limit):
    if not isinstance(value, list) or len(value) > limit:
        raise StudioError("saved report array is invalid or exceeds the Studio budget")
    return value


def _text(value, limit=512, optional=False):
    if optional and value is None:
        return ""
    if not isinstance(value, str) or len(value) > limit or any(ord(c) < 32 or ord(c) == 127 for c in value):
        raise StudioError("invalid or oversized graph label")
    try:
        # Keep the same limits on both UTF-16 TCHAR and Python platforms.
        if len(value.encode("utf-16-le")) // 2 > limit:
            raise StudioError("invalid or oversized graph label")
    except UnicodeError as err:
        raise StudioError("invalid Unicode graph label") from err
    if not optional and not value:
        raise StudioError("missing graph label")
    return value


def _path(value):
    if value in ("", None):
        return ""
    value = _text(value, 2048)
    path = PurePosixPath(value)
    if path.is_absolute() or ".." in path.parts or "\\" in value or "://" in value or re.match(r"^[A-Za-z]:", value):
        raise StudioError("source reference is not a repository-relative path")
    return value


def _integer(value, low=0, high=2**31 - 1):
    if type(value) is not int or not low <= value <= high:
        raise StudioError("invalid graph count or source line")
    return value


def _revision(value):
    if not isinstance(value, str) or not SHA.fullmatch(value):
        raise StudioError("invalid full revision")
    return value


def _pairs(pairs):
    out = {}
    for key, value in pairs:
        if key in out:
            raise StudioError("duplicate key in saved report JSON")
        out[key] = value
    return out


def _nonfinite(_):
    raise StudioError("nonfinite number in saved report JSON")


def _local_path(path):
    raw = os.fspath(path)
    if raw.startswith(("\\\\", "//")):
        raise StudioError("Studio requires a local path, not a network share")
    return Path(raw)


def read_report(path):
    path = _local_path(path)
    try:
        info = path.lstat()
        if not stat.S_ISREG(info.st_mode) or info.st_size > MAX_REPORT_BYTES:
            raise StudioError("saved report is not a bounded regular file")
        fd = os.open(path, os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0) | getattr(os, "O_BINARY", 0))
        with os.fdopen(fd, "rb") as handle:
            opened = os.fstat(handle.fileno())
            if not stat.S_ISREG(opened.st_mode) or opened.st_size > MAX_REPORT_BYTES or (opened.st_dev, opened.st_ino) != (info.st_dev, info.st_ino):
                raise StudioError("saved report changed while opening")
            blob = handle.read(MAX_REPORT_BYTES + 1)
        if len(blob) > MAX_REPORT_BYTES:
            raise StudioError("saved report exceeds the Studio input budget")
        return _obj(json.loads(blob, object_pairs_hook=_pairs, parse_constant=_nonfinite))
    except (OSError, UnicodeError, json.JSONDecodeError, RecursionError) as err:
        raise StudioError("cannot read the saved report") from err


def _identity(report):
    repo = _text(report.get("repo"), 140)
    try:
        owner, name, ref = fetch.parse_spec(repo)
    except fetch.FetchError as err:
        raise StudioError("invalid report repository identity") from err
    if ref is not None or repo != f"{owner}/{name}":
        raise StudioError("invalid report repository identity")
    sha = _revision(_obj(report.get("head")).get("sha"))
    prov = _obj(report.get("provenance"))
    key = prov.get("key")
    if (prov.get("repo") != repo or prov.get("sha") != sha or prov.get("graph_version") != store.GRAPH_VERSION
            or not isinstance(key, str) or not DIGEST.fullmatch(key)):
        raise StudioError("report provenance does not match the repository, revision or supported graph version")
    repo_id = prov.get("repo_id")
    if repo_id is not None:
        _integer(repo_id, 1, 2**63 - 1)
    return repo, sha, key, repo_id


def _receipt_roster(axes, sha):
    roster = {}
    for item in _array(axes.get("receipts", []), MAX_RECEIPTS):
        item = _obj(item)
        receipt_id = item.get("id")
        digest = item.get("sha256")
        revision = _revision(item.get("sha"))
        kind = item.get("kind")
        if (not isinstance(receipt_id, str) or not RECEIPT_ID.fullmatch(receipt_id)
                or not isinstance(digest, str) or not DIGEST.fullmatch(digest) or digest[:12] != receipt_id
                or kind not in ("ci", "trace", "ablation") or item.get("current") is not (revision == sha)
                or receipt_id in roster):
            raise StudioError("invalid or ambiguous receipt roster")
        roster[receipt_id] = (revision, kind)
    return roster


def _axes(row, roster, sha):
    row = _obj(row)
    result = {}
    for name in evidence.AXES:
        raw = _obj(row.get(name, {}))
        state = raw.get("s", "unknown")
        if state not in evidence.STATES:
            raise StudioError("unknown evidence state")
        reason = _obj(raw.get("why", {}))
        value = {"state": state, "reason": _text(reason.get("k", ""), 256, optional=True)}
        ref = _obj(raw.get("ref", {}))
        clean_ref = {}
        if "path" in ref:
            clean_ref["path"] = _path(ref["path"])
        if ref.get("line") is not None:
            clean_ref["line"] = _integer(ref["line"])
        if "receipt" in ref:
            receipt_id = _text(ref["receipt"], 12)
            revision = _revision(ref.get("sha"))
            kind = ref.get("kind")
            if roster.get(receipt_id) != (revision, kind):
                raise StudioError("evidence reference does not match its saved receipt")
            clean_ref.update(receipt=receipt_id, sha=revision, kind=kind)
        if clean_ref:
            value["ref"] = clean_ref
        if name in ("observed", "decision", "efficacy") and state == "proven":
            if clean_ref.get("sha") != sha or not clean_ref.get("receipt"):
                raise StudioError("runtime proof lacks a current receipt")
            if name == "observed":
                params = _obj(reason.get("p", {}))
                value["count"] = _integer(params.get("n"), 1, 2**53 - 1)
        result[name] = value
    return result


def make_manifest(report):
    """Bounded, deterministic projection. This is report metadata, never a trace."""
    report = _obj(report)
    repo, sha, key, repo_id = _identity(report)
    graph = _obj(report.get("graph"))
    modules = _array(graph.get("nodes"), MAX_NODES)
    targets = _array(graph.get("targets"), MAX_NODES)
    if len(modules) + len(targets) > MAX_NODES:
        raise StudioError("Studio node budget exceeded")
    axes = _obj(report.get("axes"))
    node_axes = _obj(axes.get("nodes"))
    edge_axes = _obj(axes.get("edges"))
    roster = _receipt_roster(axes, sha)
    receipts = _array(report["provenance"].get("receipts", []), MAX_RECEIPTS)
    if any(not isinstance(x, str) for x in receipts) or len(receipts) != len(roster) or set(receipts) != set(roster):
        raise StudioError("saved report receipt roster does not match provenance")
    nodes = {}
    for kind, entries in (("module", modules), ("target", targets)):
        for entry in entries:
            entry = _obj(entry)
            nid = _text(entry.get("id"))
            if nid in nodes:
                raise StudioError("duplicate graph node ID")
            node_kind = kind if kind == "module" else _text(entry.get("kind"), 40)
            nodes[nid] = {"id": nid, "name": _text(entry.get("name")), "crate": _text(entry.get("crate")),
                          "kind": node_kind, "status": _text(entry.get("status"), 80),
                          "lines": _integer(entry.get("loc")), "path": _path(entry.get("path")),
                          "axes": _axes(node_axes.get(nid, {}), roster, sha)}
    cycles = {}
    for i, group in enumerate(_array(graph.get("sccs", []), MAX_NODES)):
        for nid in _array(group, MAX_NODES):
            if not isinstance(nid, str) or nid not in nodes or nid in cycles:
                raise StudioError("invalid strongly connected component")
            cycles[nid] = i
    edges = {}
    static_pairs = set()

    def add(source, target, kind, count=1):
        source, target = _text(source), _text(target)
        if source not in nodes or target not in nodes:
            raise StudioError("graph edge endpoint does not exist")
        pair = (source, target)
        identity = (source, target, kind)
        if identity in edges:
            if kind == "proposal":
                return
            raise StudioError("duplicate graph edge")
        if len(edges) >= MAX_EDGES:
            raise StudioError("Studio edge budget exceeded")
        if kind != "proposal":
            if pair in static_pairs:
                raise StudioError("ambiguous static edge")
            static_pairs.add(pair)
        a = _axes(edge_axes.get(f"{source}>{target}", {}) if kind != "proposal" else {}, roster, sha)
        verified = kind != "proposal" and a["observed"]["state"] == "proven"
        edges[identity] = {"source": source, "target": target, "kind": kind, "count": _integer(count, 1),
                           "cycle": kind == "import" and source in cycles and cycles[source] == cycles.get(target),
                           "runtime_verified": verified, "axes": a}

    for row in _array(graph.get("edges"), MAX_EDGES):
        if not isinstance(row, list) or len(row) != 3:
            raise StudioError("invalid module edge")
        add(row[0], row[1], "import", row[2])
    for target in targets:
        for module in _array(target.get("uses"), MAX_EDGES):
            add(target["id"], module, "entry")

    issues = []
    skipped_proposals = 0
    for issue in _array(report.get("issues"), MAX_ISSUES):
        issue = _obj(issue)
        issue_node = issue.get("node")
        if issue_node is not None:
            issue_node = _text(issue_node)
        row = {"key": _text(issue.get("key"), 4096), "node": issue_node if issue_node in nodes else None,
               "title": _text(issue.get("title"), 4096), "severity": _text(issue.get("severity"), 40),
               "accepted": bool(issue.get("accepted", False)), "path": _path(issue.get("path"))}
        if issue.get("line") is not None:
            row["line"] = _integer(issue["line"])
        issues.append(row)
        if row["accepted"]:
            continue
        for link in _array(issue.get("links", []), MAX_EDGES):
            host = _text(_obj(link).get("host"))
            if host in nodes and issue_node in nodes:
                add(host, issue_node, "proposal")
            else:
                skipped_proposals += 1
    edge_list = [edges[k] for k in sorted(edges)]
    counts = {"modules": len(modules), "targets": len(targets), "static_edges": len(static_pairs),
              "proposals": len(edge_list) - len(static_pairs), "unbound_proposals": skipped_proposals,
              "runtime_verified_edges": sum(e["runtime_verified"] for e in edge_list), "issues": len(issues)}
    result = {"schema": SCHEMA, "repo": repo, "revision": sha, "repo_id": repo_id, "report_key": key,
              "graph_version": store.GRAPH_VERSION, "flow": "illustrative_static_references",
              "nodes": [nodes[k] for k in sorted(nodes)], "edges": edge_list,
              "issues": sorted(issues, key=lambda x: (x["key"], x["node"] or "", x["title"])), "counts": counts}
    return result


def encode_manifest(report):
    content = json.dumps(make_manifest(report), ensure_ascii=False, sort_keys=True,
                         separators=(",", ":"), allow_nan=False).encode("utf-8")
    if len(content) > MAX_MANIFEST_BYTES:
        raise StudioError("Studio handoff exceeds the output budget")
    return content


def export_manifest(report_path, output_path):
    """Explicit local export; do not overwrite an existing path or chmod its parent."""
    report = read_report(report_path)
    content = encode_manifest(report)
    output_path = _local_path(output_path)
    fd = os.open(output_path, os.O_CREAT | os.O_EXCL | os.O_WRONLY | getattr(os, "O_BINARY", 0), 0o600)
    try:
        with os.fdopen(fd, "wb") as handle:
            handle.write(content)
            handle.flush()
            os.fsync(handle.fileno())
    except BaseException:
        output_path.unlink(missing_ok=True)
        raise
    return hashlib.sha256(content).hexdigest()


def saved_report(report_id, revision, report_key):
    path = Path(engine.safe_report_dir(report_id)) / "report.json"
    report = read_report(path)
    repo, sha, key, repo_id = _identity(report)
    expected = engine.report_id_of(engine.report_dir(repo, sha, key, repo_id))
    base = report["provenance"].get("base_sha")
    compare_id = expected + "-vs-" + base[:7] if isinstance(base, str) and SHA.fullmatch(base) else None
    if report_id not in (expected, compare_id) or revision != sha or report_key != key:
        raise StudioError("saved report revision or provenance changed; reopen the report")
    return report


def binary_path():
    configured = os.environ.get("REPOTOPO_STUDIO_BINARY")
    if not configured:
        raise StudioError("Studio is not configured")
    path = _local_path(configured)
    if not path.is_absolute() or not BINARY_NAME.fullmatch(path.name):
        raise StudioError("configure an absolute, packaged RepoTopoStudio executable")
    try:
        if path.is_symlink():
            raise StudioError("configure the actual standalone executable, not a symbolic link")
        path = _local_path(path.resolve(strict=True))
        if not path.is_file() or not BINARY_NAME.fullmatch(path.name) or (os.name == "nt" and path.suffix.lower() != ".exe"):
            raise StudioError("configured Studio executable is invalid")
        if os.name != "nt" and not os.access(path, os.X_OK):
            raise StudioError("configured Studio executable is not executable")
    except (OSError, RuntimeError) as err:
        raise StudioError("configured Studio executable is unavailable") from err
    return path


def available():
    try:
        binary_path()
        return True
    except StudioError:
        return False


def _environment():
    # Keep only OS/session essentials; never forward repository authentication,
    # arbitrary injected library/module paths, or unrelated environment secrets.
    allowed = {"PATH", "SYSTEMROOT", "WINDIR", "HOME", "USERPROFILE", "APPDATA",
               "LOCALAPPDATA", "TMP", "TEMP", "TMPDIR", "DISPLAY", "WAYLAND_DISPLAY",
               "XDG_RUNTIME_DIR", "XAUTHORITY", "XDG_DATA_HOME", "XDG_CONFIG_HOME",
               "LANG", "LC_ALL", "LC_CTYPE"}
    return {k: v for k, v in os.environ.items() if k.upper() in allowed}


def _cleanup(proc, directory):
    global _process
    try:
        proc.wait()
    finally:
        shutil.rmtree(directory, ignore_errors=True)
        with _lock:
            if _process is proc:
                _process = None


def launch(report, wait=False):
    """Start only the owner's configured standalone Studio (no shell)."""
    global _process
    binary = binary_path()
    with _lock:
        if _process is not None and _process.poll() is None:
            raise StudioBusy("Studio is already running")
        content = encode_manifest(report)
        sha = _identity(report)[1]
        root = _local_path(fetch.home()) / "studio"
        if root.is_symlink():
            raise StudioError("Studio scratch directory is not local")
        store.private_dir(str(root))
        directory = Path(tempfile.mkdtemp(prefix="session-", dir=root)).resolve()
        path = directory / "manifest.json"
        try:
            store.write_atomic(str(path), content)
            encoded = base64.b64encode(str(path).encode("utf-8")).decode("ascii")
            argv = [str(binary), "-RepoTopoManifestB64=" + encoded, "-RepoTopoRevision=" + sha]
            proc = subprocess.Popen(argv, cwd=str(binary.parent), env=_environment(),
                                    stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                                    shell=False)
        except BaseException:
            shutil.rmtree(directory, ignore_errors=True)
            raise
        _process = proc
        if not wait:
            threading.Thread(target=_cleanup, args=(proc, directory), daemon=True).start()
    if wait:
        _cleanup(proc, directory)
    return proc
