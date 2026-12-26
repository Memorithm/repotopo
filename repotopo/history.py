"""Git : activité récente, co-modifications, échantillons d'historique et
différence entre deux révisions."""

import collections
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
    """Liste des commits (premier parent) avec leurs fichiers."""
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
    """Commits récents par nœud, date de dernière modification et
    co-modifications entre nœuds (pour proposer des liaisons)."""
    today = today or (datetime.date.fromisoformat(commits[0]["date"]) if commits else datetime.date.today())
    since = (today - datetime.timedelta(days=days)).isoformat()
    recent = collections.Counter()
    last = {}
    cochange = collections.Counter()
    for c in commits:
        touched = {n for n in (node_of(f, idx) for f in c["files"]) if n}
        for n in touched:
            last.setdefault(n, c["date"])
            # Un commit de masse (formatage, renommage) ne dit rien du travail
            # en cours sur un module.
            if c["date"] >= since and len(touched) <= 40:
                recent[n] += 1
        if 1 < len(touched) <= 25:
            ordered = sorted(touched)
            for i, a in enumerate(ordered):
                for b in ordered[i + 1:]:
                    cochange[(a, b)] += 1
    return {"since": since, "days": days, "recent": dict(recent), "last": last, "cochange": cochange}


def sample_revisions(commits, weeks):
    """Un commit par semaine (le dernier de chaque semaine), du plus ancien au
    plus récent, sans la tête."""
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


MAX_MEMBERS = 80_000
MAX_BYTES = 1_500_000_000
MAX_SECONDS = 300


def resolve(root, rev):
    """SHA exact d'une révision (refuse les options déguisées en révision)."""
    if not rev or rev.startswith("-"):
        raise ValueError(f"révision invalide : {rev!r}")
    return git(root, "rev-parse", "--verify", "--quiet", f"{rev}^{{commit}}").strip()


def safe_extract(fileobj, dest, deadline=None, max_members=MAX_MEMBERS, max_bytes=MAX_BYTES):
    """Extrait une archive tar en flux dans `dest`. Ignore liens et fichiers
    spéciaux ; refuse chemins absolus ou remontants ; borne le nombre
    d'entrées, les octets et la durée."""
    deadline = deadline or (time.monotonic() + MAX_SECONDS)
    real = os.path.realpath(dest)
    members = total = 0
    with tarfile.open(fileobj=fileobj, mode="r|") as tar:
        for m in tar:
            members += 1
            if members > max_members:
                raise UnsafeArchive(f"plus de {max_members} entrées")
            if time.monotonic() > deadline:
                raise UnsafeArchive("durée d'extraction dépassée")
            name = m.name
            if name.startswith("/") or ".." in name.replace("\\", "/").split("/"):
                raise UnsafeArchive(f"chemin refusé : {name}")
            if m.issym() or m.islnk():
                continue
            target = os.path.join(dest, name)
            if not os.path.realpath(target).startswith(real + os.sep):
                raise UnsafeArchive(f"chemin refusé : {name}")
            if m.isdir():
                os.makedirs(target, exist_ok=True)
                continue
            if not m.isfile():
                continue
            total += m.size
            if total > max_bytes:
                raise UnsafeArchive(f"plus de {max_bytes} octets")
            os.makedirs(os.path.dirname(target), exist_ok=True)
            src = tar.extractfile(m)
            with open(target, "wb") as out:
                while True:
                    chunk = src.read(1 << 20)
                    if not chunk:
                        break
                    out.write(chunk)
    return members


def checkout(root, rev, owner_dir=None):
    """Copie d'une révision exacte dans un dossier temporaire possédé
    (supprimé en cas d'échec)."""
    sha = resolve(root, rev)
    tmp = tempfile.mkdtemp(prefix="repotopo-rev-", dir=owner_dir)
    proc = subprocess.Popen(["git", "archive", "--format=tar", sha], cwd=root, stdout=subprocess.PIPE,
                            stderr=subprocess.DEVNULL)
    deadline = time.monotonic() + MAX_SECONDS
    try:
        with proc.stdout:
            safe_extract(proc.stdout, tmp, deadline)
        if proc.wait(timeout=max(1, deadline - time.monotonic())) != 0:
            raise UnsafeArchive("git archive a échoué")
    except BaseException:
        proc.kill()
        proc.wait()
        cleanup(tmp)
        raise
    return tmp


def sweep(owner_dir=None, max_age=3600):
    """Supprime les copies temporaires abandonnées (processus tué)."""
    base = owner_dir or tempfile.gettempdir()
    now = time.time()
    for name in os.listdir(base) if os.path.isdir(base) else []:
        path = os.path.join(base, name)
        if name.startswith("repotopo-rev-") and now - os.path.getmtime(path) > max_age:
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
        "loc_delta": sum(n["loc"] for n in hn.values()) - sum(n["loc"] for n in bn.values()),
    }


def cleanup(path):
    """Supprime un dossier créé par `checkout` (préfixe vérifié)."""
    if path and os.path.basename(path).startswith("repotopo-rev-") and os.path.isdir(path) and not os.path.islink(path):
        shutil.rmtree(path, ignore_errors=True)
