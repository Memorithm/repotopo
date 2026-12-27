#!/usr/bin/env python3
"""Verify and, only when explicitly authorized, publish the separate Unreal variant.

No engine invocation, downloading, test execution, or repository mutation occurs
in default verification mode. Verification checks public package receipts; it
does not independently replay the already performed physical smoke test.
"""
from __future__ import annotations

import argparse
import ast
import hashlib
import json
import os
from pathlib import Path
import re
import stat
import struct
import subprocess
import sys
from dataclasses import dataclass

REPO = "Memorithm/repotopo"
SCHEMA = "repotopo.unreal-windows-package/v1"
APPROVAL = "approve-one-repotopo-unreal-release"
EXE = "RepoTopo-Unreal.exe"
CHECKSUM = EXE + ".sha256"
PROVENANCE = "RepoTopo-Unreal.provenance.json"
ARTIFACTS = (EXE, CHECKSUM, PROVENANCE)
SEMVER = re.compile(r"(0|[1-9][0-9]*)\.(0|[1-9][0-9]*)\.(0|[1-9][0-9]*)")
SHA = re.compile(r"[0-9a-f]{40}")
DIGEST = re.compile(r"[0-9a-f]{64}")
MARKER = "REPOTOPO_STUDIO_SMOKE_OK"
MAX_ASSET = 2 ** 31 - 1  # GitHub release assets must be under 2 GiB.


class Refusal(ValueError):
    """Malformed/unverified input or unsafe publication state."""


def require(condition, reason):
    if not condition:
        raise Refusal(reason)


def exact(obj, expected, label):
    require(type(obj) is dict and set(obj) == set(expected), f"Invalid {label} schema")
    return obj


def matches(pattern, value, label):
    require(isinstance(value, str) and pattern.fullmatch(value) is not None, f"Invalid {label}")
    return value


def integer(value, label, low=0, high=2**63 - 1):
    require(type(value) is int and low <= value <= high, f"Invalid {label}")
    return value


def _pairs(pairs):
    out = {}
    for key, value in pairs:
        require(key not in out, "Duplicate JSON property")
        out[key] = value
    return out


def _constant(_):
    raise Refusal("Non-finite JSON number")


def decode_json(data):
    try:
        return json.loads(data, object_pairs_hook=_pairs, parse_constant=_constant)
    except (UnicodeError, json.JSONDecodeError, RecursionError) as err:
        raise Refusal("Invalid JSON") from err


def open_regular(path, max_size):
    # The artifact is local and already authorized; refuse symlinks/nonregular
    # entries and pin the open descriptor against the lstat observation.
    try:
        before = path.lstat()
        require(stat.S_ISREG(before.st_mode) and 0 < before.st_size <= max_size,
                "Artifact is not a bounded nonempty regular file")
        fd = os.open(path, os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0) | getattr(os, "O_BINARY", 0))
        file = os.fdopen(fd, "rb")
        try:
            opened = os.fstat(fd)
            require(stat.S_ISREG(opened.st_mode) and opened.st_size == before.st_size
                    and (opened.st_dev, opened.st_ino) == (before.st_dev, before.st_ino),
                    "Artifact changed while opening")
        except BaseException:
            file.close()
            raise
        return file, opened
    except OSError as err:
        raise Refusal("Cannot open artifact") from err


def unchanged(file, before):
    after = os.fstat(file.fileno())
    require((after.st_size, after.st_mtime_ns, after.st_ino, after.st_dev)
            == (before.st_size, before.st_mtime_ns, before.st_ino, before.st_dev),
            "Artifact changed while reading")


def read_small(path, limit):
    file, before = open_regular(path, limit)
    with file:
        data = file.read(limit + 1)
        require(len(data) == before.st_size, "Artifact size changed while reading")
        unchanged(file, before)
    return data


def pe_machine(file, size):
    # Inno Setup 6 usually emits an x86 PE32 installer bootstrap even when the
    # installed UE payload is exclusively x64. Verify its PE structure without
    # claiming that this header alone proves the packaged payload architecture.
    head = file.read(64)
    require(len(head) == 64 and head[:2] == b"MZ", "Installer lacks MZ header")
    pe_offset = struct.unpack_from("<I", head, 0x3C)[0]
    require(64 <= pe_offset <= min(size - 26, 1024 * 1024), "Invalid PE header offset")
    file.seek(pe_offset)
    coff = file.read(24)
    require(len(coff) == 24 and coff[:4] == b"PE\0\0", "Installer lacks PE signature")
    machine, sections = struct.unpack_from("<HH", coff, 4)
    optional_size, flags = struct.unpack_from("<HH", coff, 20)
    optional = file.read(2)
    require(machine in (0x14C, 0x8664) and 0 < sections <= 96 and flags & 0x2
            and not flags & 0x2000 and len(optional) == 2,
            "Installer is not an executable x86/x64 PE")
    magic = struct.unpack("<H", optional)[0]
    require((machine, magic) in ((0x14C, 0x10B), (0x8664, 0x20B))
            and optional_size >= (96 if machine == 0x14C else 112)
            and pe_offset + 24 + optional_size + sections * 40 <= size,
            "Inconsistent PE executable header")
    return "x86-bootstrap" if machine == 0x14C else "x64-bootstrap"


def inspect_exe(path):
    file, before = open_regular(path, MAX_ASSET)
    with file:
        machine = pe_machine(file, before.st_size)
        file.seek(0)
        h = hashlib.sha256()
        total = 0
        while chunk := file.read(1024 * 1024):
            total += len(chunk)
            require(total <= before.st_size, "Installer grew during hashing")
            h.update(chunk)
        require(total == before.st_size, "Installer size mismatch")
        unchanged(file, before)
    return before.st_size, h.hexdigest(), machine


@dataclass(frozen=True)
class Package:
    directory: Path
    source_sha: str
    version: str
    assets: dict[str, tuple[int, str]]
    machine: str


def verify_package(directory, source_sha, version):
    matches(SHA, source_sha, "expected source SHA")
    matches(SEMVER, version, "expected version")
    directory = Path(directory).resolve(strict=True)
    require(directory.is_dir(), "Artifact directory missing")
    require({entry.name for entry in directory.iterdir()} == set(ARTIFACTS),
            "Unexpected entries in public artifact directory")
    count, digest, machine = inspect_exe(directory / EXE)
    checksum = read_small(directory / CHECKSUM, 256)
    require(re.fullmatch(rb"[0-9a-f]{64}  RepoTopo-Unreal\.exe\r?\n", checksum) is not None
            and checksum[:64].decode("ascii") == digest, "Installer checksum mismatch")
    provenance = read_small(directory / PROVENANCE, 65536)
    p = exact(decode_json(provenance), ("schema", "source_sha", "version", "engine",
        "runtime", "smoke", "installed_bridge", "installer"), "provenance")
    require(p["schema"] == SCHEMA and p["source_sha"] == source_sha
            and p["version"] == version, "Provenance source/version mismatch")
    engine = exact(p["engine"], ("major", "minor", "patch", "changelist"), "engine")
    require(type(engine["major"]) is int and type(engine["minor"]) is int
            and (engine["major"], engine["minor"]) == (5, 9), "Unreal Engine 5.9 required")
    integer(engine["patch"], "engine patch")
    integer(engine["changelist"], "engine changelist")
    runtime = exact(p["runtime"], ("files", "bytes", "manifest_sha256"), "runtime")
    integer(runtime["files"], "runtime file count", low=1)
    integer(runtime["bytes"], "runtime size", low=1)
    matches(DIGEST, runtime["manifest_sha256"], "runtime manifest digest")
    smoke = exact(p["smoke"], ("packaged", "installed"), "smoke")
    records = []
    for name in ("packaged", "installed"):
        receipt = exact(smoke[name], ("revision", "nodes", "edges", "issues", "log_sha256", "marker"), "smoke receipt")
        require(receipt["marker"] == MARKER, "Missing physical smoke marker")
        revision = matches(SHA, receipt["revision"], "smoke revision")
        require(revision == source_sha, "Smoke revision differs from source SHA")
        nodes = integer(receipt["nodes"], "smoke nodes", low=1, high=10000)
        edges = integer(receipt["edges"], "smoke edges", low=1, high=100000)
        issues = integer(receipt["issues"], "smoke issues", high=50000)
        matches(DIGEST, receipt["log_sha256"], "smoke log digest")
        records.append((revision, nodes, edges, issues))
    require(records[0] == records[1], "Packaged and installed smoke receipts differ")
    require(p["installed_bridge"] is True, "Installed classic-to-Studio bridge was not qualified")
    installer = exact(p["installer"], ("name", "sha256", "bytes"), "installer")
    require(installer["name"] == EXE and installer["sha256"] == digest
            and integer(installer["bytes"], "installer bytes", low=1, high=MAX_ASSET) == count,
            "Installer provenance digest/size mismatch")
    assets = {EXE: (count, digest), CHECKSUM: (len(checksum), hashlib.sha256(checksum).hexdigest()),
              PROVENANCE: (len(provenance), hashlib.sha256(provenance).hexdigest())}
    return Package(directory, source_sha, version, assets, machine)


def run_text(args):
    # Never echo credentials or external command output into public build logs.
    try:
        proc = subprocess.run(args, check=True, stdout=subprocess.PIPE,
                              stderr=subprocess.PIPE, text=True, timeout=1800)
        return proc.stdout.strip()
    except (OSError, subprocess.SubprocessError) as err:
        raise Refusal(f"External command failed: {args[0]}") from err


def api(run, route):
    value = decode_json(run(["gh", "api", route]))
    require(isinstance(value, dict), "Unexpected GitHub API response")
    return value


def latest_snapshot(run):
    result = api(run, f"repos/{REPO}/releases/latest")
    tag = result.get("tag_name")
    require(isinstance(tag, str) and tag.startswith("v") and SEMVER.fullmatch(tag[1:])
            and result.get("draft") is False and result.get("prerelease") is False,
            "Classic Latest is not a stable version")
    rows = result.get("assets")
    require(type(rows) is list and all(type(a) is dict for a in rows), "Invalid Classic Latest assets")
    require(len(rows) == 2 and {a.get("name") for a in rows}
            == {"RepoTopo-Setup.exe", "RepoTopo-Setup.exe.sha256"}, "Classic Latest installer contract differs")
    assets = []
    for asset in rows:
        digest = asset.get("digest")
        require(asset.get("state") == "uploaded" and type(digest) is str and digest.startswith("sha256:"),
                "Classic Latest asset is not verified")
        matches(DIGEST, digest[7:], "classic asset digest")
        assets.append((asset["name"], integer(asset.get("size"), "classic asset size", low=1), digest))
    return integer(result.get("id"), "classic release ID", low=1), tag, tuple(sorted(assets))


def remote_tag_commit(run, tag):
    ref = f"refs/tags/{tag}"
    raw = run(["git", "ls-remote", f"https://github.com/{REPO}.git", ref, ref+"^{}"])
    refs = {}
    for line in raw.splitlines():
        bits = line.split()
        require(len(bits) == 2 and bits[1] in (ref, ref+"^{}")
                and bits[1] not in refs, "Unexpected tag reference response")
        refs[bits[1]] = matches(SHA, bits[0], "tag commit")
    require(ref+"^{}" not in refs or ref in refs, "Tag is missing direct reference")
    return refs.get(ref+"^{}", refs.get(ref))


def verify_remote_release(run, package, tag):
    require(remote_tag_commit(run, tag) == package.source_sha, "Unreal tag points to another revision")
    result = api(run, f"repos/{REPO}/releases/tags/{tag}")
    require(result.get("tag_name") == tag and result.get("draft") is False
            and result.get("prerelease") is True, "Unreal release is not an immutable prerelease")
    rows = result.get("assets")
    require(type(rows) is list and len(rows) == len(package.assets), "Release asset roster mismatch")
    actual = {}
    for asset in rows:
        require(type(asset) is dict and asset.get("state") == "uploaded"
                and asset.get("name") in package.assets and asset["name"] not in actual,
                "Release has unknown or duplicate assets")
        value = asset.get("digest")
        require(type(value) is str and value.startswith("sha256:"), "Release asset digest missing")
        actual[asset["name"]] = (integer(asset.get("size"), "release asset size", low=1),
                                 matches(DIGEST, value[7:], "release asset digest"))
    require(actual == package.assets, "Published release asset digest/size mismatch")


def assert_source_version(run, package):
    require(run(["git", "rev-parse", "HEAD"]) == package.source_sha, "Wrong source checkout")
    try:
        tree = ast.parse(run(["git", "show", "HEAD:repotopo/__init__.py"]))
        values = [ast.literal_eval(node.value) for node in tree.body if isinstance(node, ast.Assign)
                  and any(isinstance(target, ast.Name) and target.id == "__version__" for target in node.targets)]
    except (SyntaxError, ValueError, TypeError) as err:
        raise Refusal("Cannot verify source version") from err
    require(values == [package.version], "Build/source version mismatch")


def assert_main(run, package):
    result = api(run, f"repos/{REPO}/git/ref/heads/main")
    obj = result.get("object")
    require(isinstance(obj, dict) and obj.get("sha") == package.source_sha, "Main advanced; release current source instead")


def publish(package, repo, approval, run=run_text):
    require(repo == REPO and approval == APPROVAL, "Explicit Unreal release approval required")
    assert_source_version(run, package)
    tag = "unreal-v" + package.version
    latest = latest_snapshot(run)
    target = remote_tag_commit(run, tag)
    if target is not None:
        # Exact already published package is idempotent. Do not repair, re-point,
        # or replace incomplete or differing existing releases automatically.
        require(target == package.source_sha, "Unreal release version already belongs to another commit")
        verify_remote_release(run, package, tag)
        require(latest_snapshot(run) == latest, "Classic Latest changed during verification")
        return "already-verified"
    # A draft release can exist before a corresponding git tag does.
    # Refuse reuse of that version instead of modifying a draft.
    existing = run(["gh", "api", "--paginate", f"repos/{REPO}/releases?per_page=100",
                    "--jq", f'.[] | select(.tag_name == "{tag}") | .id'])
    require(not existing, "Unreal release version is reserved by an existing release")
    assert_main(run, package)
    require(latest_snapshot(run) == latest, "Classic Latest changed before publishing")
    require(remote_tag_commit(run, tag) is None, "Unreal tag appeared before publishing")
    assert_main(run, package)
    # Create an immutable exact tag using the API's fail-if-already-exists
    # semantics. Without this guard, gh release create --target can silently
    # ignore --target when another actor creates a colliding tag concurrently.
    # An interrupted publication may leave this exact tag; refuse automatic
    # reuse if there is no complete identical prerelease.
    created = decode_json(run(["gh", "api", "--method", "POST", f"repos/{REPO}/git/refs",
                               "-f", f"ref=refs/tags/{tag}", "-f", f"sha={package.source_sha}"]))
    require(isinstance(created, dict) and created.get("ref") == f"refs/tags/{tag}"
            and isinstance(created.get("object"), dict)
            and created["object"].get("sha") == package.source_sha,
            "Unexpected created tag receipt; inspect before retrying")
    require(remote_tag_commit(run, tag) == package.source_sha, "New tag revision mismatch")
    require(latest_snapshot(run) == latest, "Classic Latest changed after tag creation")
    assert_main(run, package)
    # No --clobber, editing, tag deletion, or asset upload to an existing
    # release. Require the exact tag just created: never infer a target.
    run(["gh", "release", "create", tag, *[str(package.directory / name) for name in ARTIFACTS],
         "--repo", REPO, "--target", package.source_sha, "--title", f"RepoTopo Unreal {package.version}",
         "--verify-tag", "--prerelease", "--latest=false", "--notes",
         f"Optional Unreal Engine 5.9 Windows variant. Source revision: {package.source_sha}. "
         "Physical packaged/installed smoke records and SHA-256 are in the provenance assets. "
         "For the ordinary RepoTopo installer, use the repository's Latest release."])
    verify_remote_release(run, package, tag)
    require(latest_snapshot(run) == latest, "Classic Latest changed during publication; inspect both releases")
    return "published"


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--dist", type=Path, required=True)
    parser.add_argument("--source-sha", required=True)
    parser.add_argument("--version", required=True)
    parser.add_argument("--publish", action="store_true")
    parser.add_argument("--repo")
    parser.add_argument("--approval")
    args = parser.parse_args(argv)
    try:
        package = verify_package(args.dist, args.source_sha, args.version)
        if args.publish:
            result = publish(package, args.repo, args.approval)
            print(f"REPOTOPO_UNREAL_RELEASE_VERIFIED unreal-v{package.version} {package.source_sha} {result}")
        else:
            require(args.repo is None and args.approval is None, "Publication arguments need --publish")
            print(f"REPOTOPO_UNREAL_PACKAGE_VERIFIED unreal-v{package.version} {package.source_sha} {package.machine}")
        return 0
    except (Refusal, OSError) as err:
        # No local paths from input, package contents, or raw gh output.
        print("REPOTOPO_UNREAL_REFUSED " + (str(err) if isinstance(err, Refusal) else "I/O failure"),
              file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
