"""Git: recent activity, co-modifications, history samples and
diff between two revisions."""

import collections
import contextlib
import ntpath
import sqlite3
import threading
import datetime
import os
import shutil
import subprocess
import tarfile
import tempfile
import time


def git(root, *args):
    return subprocess.check_output(["git", *args], cwd=root, text=True, stderr=subprocess.DEVNULL)


def commit_info(root, rev="HEAD"):
    try:
        sha, date, subject = git(root, "log", "-1", "--format=%H%x1f%cs%x1f%s", rev).strip().split("\x1f", 2)
        return {"sha": sha, "short": sha[:7], "date": date, "subject": subject}
    except (OSError, subprocess.CalledProcessError, ValueError):
        return {"sha": None, "short": "inconnu", "date": datetime.date.today().isoformat(), "subject": ""}


def log_files(root, rev="HEAD", limit=3000):
    """List of commits (first parent) with their files."""
    try:
        out = git(root, "log", "--first-parent", f"-n{limit}", "--format=@%H\x1f%cs\x1f%s", "--name-only", rev)
    except (OSError, subprocess.CalledProcessError):
        return []
    commits, cur = [], None
    for line in out.splitlines():
        if line.startswith("@"):
            sha, date, subject = line[1:].split("\x1f", 2)
            cur = {"sha": sha, "date": date, "subject": subject, "files": []}
            commits.append(cur)
        elif line.strip() and cur is not None:
            cur["files"].append(line.strip())
    return commits


def activity(commits, idx, node_of, days=30, today=None):
    """Recent commits per node, last modification date and
    co-modifications between nodes (to suggest links)."""
    today = today or (datetime.date.fromisoformat(commits[0]["date"]) if commits else datetime.date.today())
    since = (today - datetime.timedelta(days=days)).isoformat()
    recent = collections.Counter()
    last = {}
    cochange = collections.Counter()
    for c in commits:
        touched = {n for n in (node_of(f, idx) for f in c["files"]) if n}
        for n in touched:
            last.setdefault(n, c["date"])
            # A mass commit (formatting, renaming) says nothing about the work
            # in progress on a module.
            if c["date"] >= since and len(touched) <= 40:
                recent[n] += 1
        if 1 < len(touched) <= 25:
            ordered = sorted(touched)
            for i, a in enumerate(ordered):
                for b in ordered[i + 1:]:
                    cochange[(a, b)] += 1
    return {"since": since, "days": days, "recent": dict(recent), "last": last, "cochange": cochange}


def sample_revisions(commits, weeks):
    """One commit per week (the last of each week), from oldest to
    newest, excluding the head."""
    if not commits:
        return []
    head_date = datetime.date.fromisoformat(commits[0]["date"])
    picked, seen = [], set()
    for c in commits[1:]:
        d = datetime.date.fromisoformat(c["date"])
        week = (head_date - d).days // 7
        if week >= weeks:
            break
        if week in seen:
            continue
        seen.add(week)
        picked.append(c)
    return list(reversed(picked))


class UnsafeArchive(Exception):
    pass


MAX_IDLE_SECONDS = 300
MAX_METADATA_BYTES = 1 << 20
_active = set()
_active_lock = threading.Lock()


def resolve(root, rev):
    """Exact SHA of a revision (rejects options disguised as revisions)."""
    if not rev or rev.startswith("-"):
        raise ValueError(f"invalid revision: {rev!r}")
    return git(root, "rev-parse", "--verify", "--quiet", f"{rev}^{{commit}}").strip()


class _StrictTarInfo(tarfile.TarInfo):
    """Do not accept a broken or missing end marker as a complete stream."""

    @classmethod
    def fromtarfile(cls, archive):
        try:
            return super().fromtarfile(archive)
        except tarfile.EOFHeaderError:
            if archive.fileobj.read(tarfile.BLOCKSIZE) != bytes(tarfile.BLOCKSIZE):
                raise tarfile.ReadError("missing second end-of-archive block") from None
            raise
        except tarfile.HeaderError as err:
            raise tarfile.ReadError(str(err)) from err

    def _proc_member(self, archive):
        if self.type in (tarfile.XHDTYPE, tarfile.XGLTYPE, tarfile.SOLARIS_XHDTYPE,
                         tarfile.GNUTYPE_LONGNAME, tarfile.GNUTYPE_LONGLINK):
            if not 0 <= self.size <= MAX_METADATA_BYTES:
                raise tarfile.ReadError("oversized archive metadata record")
        if self.type == tarfile.GNUTYPE_SPARSE:
            raise tarfile.ReadError("sparse archives are not supported")
        return super()._proc_member(archive)

    def _proc_gnusparse_00(self, *args):
        raise tarfile.ReadError("sparse archives are not supported")

    _proc_gnusparse_01 = _proc_gnusparse_00
    _proc_gnusparse_10 = _proc_gnusparse_00


def _check_deadline(deadline):
    if deadline is not None and time.monotonic() > deadline:
        raise UnsafeArchive("extraction deadline exceeded")


def _check_space(dest, size=0):
    """Admit on actual filesystem capacity, not archive cardinality."""
    if hasattr(os, "statvfs"):
        v = os.statvfs(dest)
        block = v.f_frsize or v.f_bsize
        if size > v.f_bavail * block or (v.f_files and not v.f_favail):
            raise UnsafeArchive("insufficient free disk space or inodes")
    elif size > shutil.disk_usage(dest).free:
        raise UnsafeArchive("insufficient free disk space")


def _path_parts(member):
    name = member.name
    if member.isdir():
        name = name.rstrip("/")
    parts = name.split("/")
    if ("\\" in name or ntpath.splitdrive(name)[0] or
            any(p in ("", ".", "..") or "\x00" in p for p in parts)):
        raise UnsafeArchive(f"path refused: {member.name}")
    if os.name == "nt" and any(":" in p or p.endswith((".", " ")) or
                              p.split(".")[0].upper() in
                              {"CON", "PRN", "AUX", "NUL", *(f"COM{i}" for i in range(1, 10)),
                               *(f"LPT{i}" for i in range(1, 10))} for p in parts):
        raise UnsafeArchive(f"path refused: {member.name}")
    return parts


def _directory(dest, parts):
    path = dest
    for part in parts:
        path = os.path.join(path, part)
        if os.path.lexists(path):
            if os.path.islink(path) or not os.path.isdir(path) or (
                    hasattr(os.path, "isjunction") and os.path.isjunction(path)):
                raise UnsafeArchive(f"unsafe directory: {path}")
        else:
            _check_space(dest)
            os.mkdir(path)
    return path


def safe_extract(fileobj, dest, deadline=None, max_members=None, max_bytes=None):
    """Stream plain Git tar, with optional caller budgets and a disk-backed
    duplicate ledger. Links/special files are never materialized. An invalid
    stream is not a valid snapshot; checkout always discards it on failure."""
    dest = os.path.abspath(dest)
    if os.path.islink(dest) or not os.path.isdir(dest):
        raise UnsafeArchive("unsafe extraction destination")
    members = total = 0
    try:
        # Keep bookkeeping outside the repository snapshot and MMU cache small.
        with tempfile.TemporaryDirectory(prefix="repotopo-archive-", dir=os.path.dirname(dest)) as work:
            with contextlib.closing(sqlite3.connect(os.path.join(work, "paths.db"))) as paths:
                paths.execute("PRAGMA cache_size=-512")
                paths.execute("CREATE TABLE paths (name BLOB PRIMARY KEY) WITHOUT ROWID")
                with tarfile.open(fileobj=fileobj, mode="r|", tarinfo=_StrictTarInfo) as tar:
                    while True:
                        _check_deadline(deadline)
                        m = tar.next()
                        # Python 3.11/3.12 TarFile.next retains each TarInfo even
                        # in stream mode. We never perform random member access.
                        tar.members.clear()
                        if m is None:
                            break
                        members += 1
                        if max_members is not None and members > max_members:
                            raise UnsafeArchive(f"more than {max_members} entries")
                        parts = _path_parts(m)
                        key = os.fsencode(os.path.normcase(os.path.join(*parts)))
                        try:
                            paths.execute("INSERT INTO paths VALUES (?)", (key,))
                        except sqlite3.IntegrityError as err:
                            raise UnsafeArchive(f"duplicate archive entry: {m.name}") from err
                        if members % 1024 == 0:
                            paths.commit()
                        if m.size < 0:
                            raise UnsafeArchive("negative archive entry size")
                        if m.isdir():
                            _directory(dest, parts)
                            continue
                        if not m.isfile():
                            continue
                        total += m.size
                        if max_bytes is not None and total > max_bytes:
                            raise UnsafeArchive(f"more than {max_bytes} bytes")
                        _check_space(dest, m.size)
                        base = _directory(dest, parts[:-1])
                        target = os.path.join(base, parts[-1])
                        # Exclusive creation also rejects filesystem-specific
                        # aliases that the normalized path ledger cannot see.
                        with tar.extractfile(m) as src, open(target, "xb") as out:
                            remaining = m.size
                            while remaining:
                                _check_deadline(deadline)
                                chunk = src.read(min(1 << 20, remaining))
                                if not chunk:
                                    raise UnsafeArchive("truncated archive entry")
                                out.write(chunk)
                                remaining -= len(chunk)
                    # Verify the full stream, including Git's record padding.
                    while True:
                        _check_deadline(deadline)
                        chunk = tar.fileobj.read(1 << 20)
                        if not chunk:
                            break
                        if chunk.strip(b"\0"):
                            raise UnsafeArchive("nonzero data after archive end")
    except (OSError, sqlite3.Error, tarfile.TarError, MemoryError, RecursionError) as err:
        raise UnsafeArchive(f"archive failed: {err}") from err
    return members


class _ProgressReader:
    def __init__(self, source):
        self.source = source
        self.last = time.monotonic()

    def read(self, size):
        chunk = self.source.read(size)
        if chunk:
            self.last = time.monotonic()
        return chunk


def checkout(root, rev, owner_dir=None):
    """Copy an exact revision; abort on producer inactivity or actual failure,
    with no wall-time limit for a repository that is making progress."""
    sha = resolve(root, rev)
    with _active_lock:
        tmp = tempfile.mkdtemp(prefix="repotopo-rev-", dir=owner_dir)
        _active.add(tmp)
    done = threading.Event()
    stalled = threading.Event()
    proc = watchdog = None
    try:
        with tempfile.TemporaryFile() as err:
            proc = subprocess.Popen(["git", "archive", "--format=tar", sha], cwd=root,
                                    stdout=subprocess.PIPE, stderr=err)
            with proc.stdout:
                reader = _ProgressReader(proc.stdout)

                def monitor():
                    while not done.wait(1):
                        if time.monotonic() - reader.last > MAX_IDLE_SECONDS:
                            stalled.set()
                            proc.kill()
                            break

                watchdog = threading.Thread(target=monitor, daemon=True)
                watchdog.start()
                safe_extract(reader, tmp)
            if proc.wait(timeout=MAX_IDLE_SECONDS) != 0:
                err.seek(0)
                raise UnsafeArchive("git archive failed: " + err.read(2000).decode("utf-8", "replace").strip())
        if stalled.is_set():
            raise UnsafeArchive("git archive stalled")
    except BaseException as err:
        if proc is not None:
            proc.kill()
            proc.wait()
        cleanup(tmp)
        if stalled.is_set():
            raise UnsafeArchive("git archive stalled") from err
        raise
    finally:
        done.set()
        if watchdog is not None:
            watchdog.join()
    return tmp


def sweep(owner_dir=None, max_age=3600):
    """Remove abandoned temporary copies (killed process)."""
    base = owner_dir or tempfile.gettempdir()
    now = time.time()
    for name in os.listdir(base) if os.path.isdir(base) else []:
        path = os.path.join(base, name)
        if name.startswith("repotopo-rev-"):
            with _active_lock:
                active = path in _active
            if not active and now - os.path.getmtime(path) > max_age:
                cleanup(path)


def issue_diff(base_issues, head_issues):
    b = {i["key"]: i for i in base_issues if not i.get("accepted")}
    h = {i["key"]: i for i in head_issues if not i.get("accepted")}
    return {
        "new": [h[k] for k in h if k not in b],
        "resolved": [b[k] for k in b if k not in h],
    }


def structure_diff(base, head):
    bn = {n["id"]: n for n in base["nodes"]}
    hn = {n["id"]: n for n in head["nodes"]}
    bt = {t["id"]: t for t in base["targets"]}
    ht = {t["id"]: t for t in head["targets"]}
    rank = {s: i for i, s in enumerate(["produit", "workflow", "bin_hors_ci", "api", "test_ci", "test_seul", "lib_seul", "orphelin"])}
    changes = []
    for k in sorted(set(bn) & set(hn)):
        a, b = bn[k]["status"], hn[k]["status"]
        if a != b:
            changes.append({"id": k, "from": a, "to": b, "better": rank[b] < rank[a]})
    be = {(a, b) for a, b, _ in base["edges"]} | {(t["id"], m) for t in base["targets"] for m in t["uses"]}
    he = {(a, b) for a, b, _ in head["edges"]} | {(t["id"], m) for t in head["targets"] for m in t["uses"]}
    bf = {(t["id"], f) for t in base["targets"] for f in t.get("flags", [])}
    hf = {(t["id"], f) for t in head["targets"] for f in t.get("flags", [])}
    return {
        "modules_added": sorted(set(hn) - set(bn)),
        "modules_removed": sorted(set(bn) - set(hn)),
        "targets_added": sorted(set(ht) - set(bt)),
        "targets_removed": sorted(set(bt) - set(ht)),
        "flags_added": sorted(f"{t.split(':')[-1]} {f}" for t, f in hf - bf),
        "flags_removed": sorted(f"{t.split(':')[-1]} {f}" for t, f in bf - hf),
        "status_changes": changes,
        "edges_added": sorted([a, b] for a, b in he - be),
        "edges_removed": sorted([a, b] for a, b in be - he),
        "loc_delta": sum(n["loc"] for n in hn.values()) - sum(n["loc"] for n in bn.values()),
    }


def cleanup(path):
    """Remove a directory created by `checkout` (prefix checked)."""
    if path and os.path.basename(path).startswith("repotopo-rev-") and os.path.isdir(path) and not os.path.islink(path):
        with _active_lock:
            _active.discard(path)
        shutil.rmtree(path, ignore_errors=True)
