"""Fetch a GitHub repository into a local cache, without running anything from the
repository: bare clone (no working copy, no hooks, no submodules),
optional token passed through git's environment (never in the URL, never
on the command line, never written to disk)."""

import base64
import datetime
import os
import re
import shutil
import subprocess
import threading
import json
import urllib.error
import urllib.request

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
    """`owner/repo`, `owner/repo@ref` or a URL https://github.com/owner/repo[/tree/ref]."""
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
            raise FetchError("give a repository as owner/repo or a github.com URL")
        owner, name = parts
        name = name.removesuffix(".git")
    if not OWNER_RE.match(owner) or not NAME_RE.match(name) or name in (".", ".."):
        raise FetchError(f"invalid repository name: {owner}/{name}")
    if ref is not None and (not REF_RE.match(ref) or ref.startswith("-") or ".." in ref):
        raise FetchError(f"invalid reference: {ref}")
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
        raise FetchError("timed out while fetching") from err
    if out.returncode != 0:
        msg = (out.stderr or "").strip().splitlines()
        hint = msg[-1] if msg else "erreur git"
        if token:
            hint = hint.replace(token, "***")
        if "not found" in hint.lower() or "could not read" in hint.lower() or "authentication" in hint.lower():
            hint += " (private repository? set GITHUB_TOKEN in the server environment)"
        raise FetchError(hint)
    return out.stdout


def repo_identity(owner, name, token=None, timeout=10):
    """Immutable identity of a GitHub repository (id, node_id, full name,
    visibility) from the REST API, or None when it cannot be read (offline,
    rate limit, private without token). The token, if any, is sent only in
    the Authorization header of this one request and never stored."""
    token = token if token is not None else (os.environ.get("REPOTOPO_GITHUB_TOKEN") or os.environ.get("GITHUB_TOKEN"))
    req = urllib.request.Request(f"https://api.github.com/repos/{owner}/{name}",
                                 headers={"Accept": "application/vnd.github+json", "User-Agent": "repotopo",
                                          "X-GitHub-Api-Version": "2022-11-28"})
    if token:
        req.add_header("Authorization", f"Bearer {token}")
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:  # noqa: S310 - fixed https host
            data = json.loads(resp.read(1_000_000))
    except (urllib.error.URLError, OSError, ValueError):
        return None
    if not isinstance(data, dict) or not isinstance(data.get("id"), int):
        return None
    return {"id": data["id"], "node_id": data.get("node_id"), "full_name": data.get("full_name"),
            "private": bool(data.get("private")), "default_branch": data.get("default_branch")}


def _lock(key):
    with _locks_guard:
        return _locks.setdefault(key, threading.Lock())


def fetch(spec, history_days=120, token=None, progress=None, repo_id=None):
    """Update the bare clone in the cache and return (path, owner, repo, sha).

    History is limited to `history_days` days (at least 50 commits)."""
    owner, name, ref = parse_spec(spec)
    token = token if token is not None else (os.environ.get("REPOTOPO_GITHUB_TOKEN") or os.environ.get("GITHUB_TOKEN"))
    key = f"{owner.lower()}__{name.lower()}"
    path = os.path.join(home(), "repos", key + ".git")
    url = f"https://github.com/{owner}/{name}.git"
    since = (datetime.date.today() - datetime.timedelta(days=history_days)).isoformat()
    with _lock(key):
        os.makedirs(os.path.dirname(path), mode=0o700, exist_ok=True)
        id_file = os.path.join(path, "repotopo-repo-id")
        if repo_id is not None and os.path.isdir(path):
            known = open(id_file).read().strip() if os.path.exists(id_file) else None
            if known != str(repo_id):
                # Same name, other repository (renamed then recreated): never reuse its objects.
                shutil.rmtree(path, ignore_errors=True)
        if not os.path.isdir(path):
            if progress:
                progress(f"cloning {owner}/{name}")
            tmp = path + ".partial"
            shutil.rmtree(tmp, ignore_errors=True)
            try:
                _run(["init", "--bare", "-q", tmp])
                _run(["remote", "add", "origin", url], cwd=tmp)
            except FetchError:
                shutil.rmtree(tmp, ignore_errors=True)
                raise
            os.replace(tmp, path)
            if repo_id is not None:
                with open(id_file, "w") as handle:
                    handle.write(str(repo_id))
        elif progress:
            progress(f"updating {owner}/{name}")
        want = ref or "HEAD"
        try:
            _run(["fetch", "-q", "--no-tags", f"--shallow-since={since}", "origin", want], cwd=path, token=token)
        except FetchError as err:
            # Repository inactive for `history_days`: take the last 50 commits.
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
