"""Récupération d'un dépôt GitHub dans un cache local, sans rien exécuter du
dépôt : clone nu (pas de copie de travail, pas de hooks, pas de sous-modules),
jeton optionnel passé par l'environnement de git (jamais dans l'URL, jamais
sur la ligne de commande, jamais écrit sur disque)."""

import base64
import datetime
import os
import re
import shutil
import subprocess
import threading

OWNER_RE = re.compile(r"^[A-Za-z0-9](?:[A-Za-z0-9-]{0,38})$")
NAME_RE = re.compile(r"^[A-Za-z0-9._-]{1,100}$")
REF_RE = re.compile(r"^[A-Za-z0-9._/-]{1,200}$")
TIMEOUT = 900

_locks = {}
_locks_guard = threading.Lock()


class FetchError(Exception):
    pass


def home():
    return os.path.abspath(os.environ.get("REPOTOPO_HOME") or os.path.join(os.path.expanduser("~"), ".cache", "repotopo"))


def parse_spec(spec):
    """`owner/repo`, `owner/repo@ref` ou une URL https://github.com/owner/repo[/tree/ref]."""
    spec = (spec or "").strip()
    ref = None
    m = re.match(r"^(?:https?://)?(?:www\.)?github\.com/([^/\s]+)/([^/\s#?]+?)(?:\.git)?(?:/tree/([^\s#?]+))?/?$", spec)
    if m:
        owner, name, ref = m.group(1), m.group(2), m.group(3)
    else:
        if "@" in spec:
            spec, ref = spec.rsplit("@", 1)
        parts = spec.split("/")
        if len(parts) != 2:
            raise FetchError("indiquer un dépôt sous la forme owner/repo ou une URL github.com")
        owner, name = parts
        name = name.removesuffix(".git")
    if not OWNER_RE.match(owner) or not NAME_RE.match(name) or name in (".", ".."):
        raise FetchError(f"nom de dépôt invalide : {owner}/{name}")
    if ref is not None and (not REF_RE.match(ref) or ref.startswith("-") or ".." in ref):
        raise FetchError(f"référence invalide : {ref}")
    return owner, name, ref


def _env(token):
    env = {k: v for k, v in os.environ.items() if not k.startswith("GIT_")}
    env.update({"GIT_TERMINAL_PROMPT": "0", "GIT_ASKPASS": "/bin/false", "GIT_CONFIG_NOSYSTEM": "1",
                "GIT_LFS_SKIP_SMUDGE": "1"})
    configs = [("protocol.file.allow", "never"), ("protocol.ext.allow", "never"), ("core.hooksPath", "/dev/null"),
               ("submodule.recurse", "false"), ("fetch.recurseSubmodules", "false")]
    if token:
        basic = base64.b64encode(f"x-access-token:{token}".encode()).decode()
        configs.append(("http.https://github.com/.extraheader", f"AUTHORIZATION: basic {basic}"))
    env["GIT_CONFIG_COUNT"] = str(len(configs))
    for i, (k, v) in enumerate(configs):
        env[f"GIT_CONFIG_KEY_{i}"] = k
        env[f"GIT_CONFIG_VALUE_{i}"] = v
    return env


def _run(args, cwd=None, token=None):
    try:
        out = subprocess.run(["git", *args], cwd=cwd, env=_env(token), capture_output=True, text=True, timeout=TIMEOUT)
    except subprocess.TimeoutExpired as err:
        raise FetchError("délai dépassé pendant la récupération") from err
    if out.returncode != 0:
        msg = (out.stderr or "").strip().splitlines()
        hint = msg[-1] if msg else "erreur git"
        if token:
            hint = hint.replace(token, "***")
        if "not found" in hint.lower() or "could not read" in hint.lower() or "authentication" in hint.lower():
            hint += " (dépôt privé ? définir GITHUB_TOKEN dans l'environnement du serveur)"
        raise FetchError(hint)
    return out.stdout


def _lock(key):
    with _locks_guard:
        return _locks.setdefault(key, threading.Lock())


def fetch(spec, history_days=120, token=None, progress=None):
    """Met à jour le clone nu du cache et renvoie (chemin, owner, repo, sha).

    L'historique est limité à `history_days` jours (au moins 50 commits)."""
    owner, name, ref = parse_spec(spec)
    token = token if token is not None else (os.environ.get("REPOTOPO_GITHUB_TOKEN") or os.environ.get("GITHUB_TOKEN"))
    key = f"{owner.lower()}__{name.lower()}"
    path = os.path.join(home(), "repos", key + ".git")
    url = f"https://github.com/{owner}/{name}.git"
    since = (datetime.date.today() - datetime.timedelta(days=history_days)).isoformat()
    with _lock(key):
        os.makedirs(os.path.dirname(path), exist_ok=True)
        if not os.path.isdir(path):
            if progress:
                progress(f"clonage de {owner}/{name}")
            tmp = path + ".partial"
            shutil.rmtree(tmp, ignore_errors=True)
            try:
                _run(["init", "--bare", "-q", tmp])
                _run(["remote", "add", "origin", url], cwd=tmp)
            except FetchError:
                shutil.rmtree(tmp, ignore_errors=True)
                raise
            os.replace(tmp, path)
        elif progress:
            progress(f"mise à jour de {owner}/{name}")
        want = ref or "HEAD"
        try:
            _run(["fetch", "-q", "--no-tags", f"--shallow-since={since}", "origin", want], cwd=path, token=token)
        except FetchError as err:
            # Dépôt inactif depuis `history_days` : on prend les 50 derniers commits.
            try:
                _run(["fetch", "-q", "--no-tags", "--depth=50", "origin", want], cwd=path, token=token)
            except FetchError:
                raise err from None
        sha = _run(["rev-parse", "--verify", "FETCH_HEAD^{commit}"], cwd=path).strip()
        _run(["update-ref", f"refs/repotopo/{re.sub(r'[^A-Za-z0-9._-]', '_', want)}", sha], cwd=path)
        count = int(_run(["rev-list", "--count", sha], cwd=path).strip() or 0)
        if count < 50:
            try:
                _run(["fetch", "-q", "--no-tags", "--deepen=50", "origin", want], cwd=path, token=token)
            except FetchError:
                pass
    return path, owner, name, sha, ref
