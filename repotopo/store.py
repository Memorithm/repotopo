"""Report store: provenance, cache keys, atomic writes, locks and private
permissions.

A cached report is reused only when everything that produced it is the
same: the immutable GitHub id of the repository (never its name alone: a
repository renamed then recreated under the same name has a new id), the
full commit SHA, the exact repotopo code, the profile fingerprint, the graph
version and the analysis parameters. Without a known repository id, nothing
is reused.
"""

import contextlib
import hashlib
import json
import os
import subprocess
import tempfile

from . import __version__

GRAPH_VERSION = 2
PKG = os.path.dirname(os.path.abspath(__file__))
_TOOL = None


def _digest_tree(base, skip=("__pycache__",)):
    h = hashlib.sha256()
    for root, dirs, files in os.walk(base):
        dirs[:] = sorted(d for d in dirs if d not in skip and not d.startswith("."))
        for fname in sorted(files):
            if fname.endswith((".pyc", ".pyo")):
                continue
            path = os.path.join(root, fname)
            if os.path.islink(path):
                continue
            rel = os.path.relpath(path, base).replace(os.sep, "/")
            h.update(rel.encode() + b"\0")
            with open(path, "rb") as handle:
                h.update(hashlib.sha256(handle.read()).digest())
    return h.hexdigest()


def tool_identity():
    """Version, digest of the package files, and git commit of repotopo when
    it runs from a clone (its own repository, never the analysed one)."""
    global _TOOL
    if _TOOL is None:
        git = None
        try:
            out = subprocess.run(["git", "-C", os.path.dirname(PKG), "rev-parse", "--show-toplevel", "HEAD"],
                                 capture_output=True,
                                 text=True, timeout=10, env={"PATH": os.environ.get("PATH", ""), "GIT_CONFIG_NOSYSTEM": "1"})
            dirty = subprocess.run(["git", "-C", os.path.dirname(PKG), "status", "--porcelain", "--", "repotopo"],
                                   capture_output=True, text=True, timeout=10,
                                   env={"PATH": os.environ.get("PATH", ""), "GIT_CONFIG_NOSYSTEM": "1"})
            lines = [x for x in out.stdout.splitlines() if x.strip()]  # a root path may hold spaces
            # Only repotopo's own clone: an installed copy inside some other repository
            # (a virtualenv in a project folder) must not borrow that repository's commit.
            own = len(lines) == 2 and os.path.normcase(os.path.realpath(lines[0])) == \
                os.path.normcase(os.path.realpath(os.path.dirname(PKG)))
            if out.returncode == 0 and own and len(lines[1]) == 40:
                git = lines[1] + ("-dirty" if dirty.stdout.strip() else "")
        except (OSError, subprocess.SubprocessError):
            git = None
        _TOOL = {"version": __version__, "digest": _digest_tree(PKG), "git": git}
    return dict(_TOOL)


def profile_digest(pdir):
    return _digest_tree(pdir) if pdir and os.path.isdir(pdir) else None


def cache_key(repo_id, sha, tool, profile, params):
    blob = json.dumps({"repo_id": repo_id, "sha": sha, "tool": tool["digest"], "profile": profile,
                       "graph": GRAPH_VERSION, "params": params}, sort_keys=True)
    return hashlib.sha256(blob.encode()).hexdigest()


def private_dir(path):
    os.makedirs(path, mode=0o700, exist_ok=True)
    with contextlib.suppress(OSError):
        os.chmod(path, 0o700)
    return path


def write_atomic(path, data):
    """Write through a private temporary file in the same folder, then rename."""
    private_dir(os.path.dirname(path))
    if isinstance(data, str):
        data = data.encode("utf-8")
    fd, tmp = tempfile.mkstemp(prefix=".tmp-", dir=os.path.dirname(path))
    try:
        with os.fdopen(fd, "wb") as handle:
            handle.write(data)
            handle.flush()
            os.fsync(handle.fileno())
        os.chmod(tmp, 0o600)
        os.replace(tmp, path)
    except BaseException:
        with contextlib.suppress(OSError):
            os.unlink(tmp)
        raise


@contextlib.contextmanager
def file_lock(path):
    """Exclusive lock between processes (fcntl, or msvcrt on Windows)."""
    private_dir(os.path.dirname(path))
    fd = os.open(path, os.O_RDWR | os.O_CREAT, 0o600)
    try:
        try:
            import fcntl
            fcntl.flock(fd, fcntl.LOCK_EX)
            unlock = lambda: fcntl.flock(fd, fcntl.LOCK_UN)  # noqa: E731
        except ImportError:  # Windows
            import msvcrt
            os.lseek(fd, 0, 0)
            msvcrt.locking(fd, msvcrt.LK_LOCK, 1)
            unlock = lambda: (os.lseek(fd, 0, 0), msvcrt.locking(fd, msvcrt.LK_UNLCK, 1))  # noqa: E731
        try:
            yield
        finally:
            unlock()
    finally:
        os.close(fd)
