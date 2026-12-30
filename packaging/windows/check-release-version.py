"""Read-only preflight: installer-changing PRs must reserve a fresh version.

The actual publication script separately rechecks main, the immutable tag,
the installer digest and release assets. This check cannot publish or reserve
a tag and does not replace those checks.
"""
import ast
from pathlib import Path
import re
import subprocess
import sys

REPO = "https://github.com/Memorithm/repotopo.git"
SEMVER = re.compile(r"(0|[1-9][0-9]*)\.(0|[1-9][0-9]*)\.(0|[1-9][0-9]*)")
REF = re.compile(r"[0-9a-f]{40}\trefs/tags/(.+)")
SOURCE = Path(__file__).resolve().parents[2] / "repotopo/__init__.py"


class VersionError(ValueError):
    pass


def parse_version(text):
    match = SEMVER.fullmatch(text) if isinstance(text, str) else None
    if not match:
        raise VersionError("Invalid source release version")
    return tuple(map(int, match.groups()))


def parse_source_version(source_text):
    assignments = []
    for node in ast.parse(source_text).body:
        if isinstance(node, ast.Assign) and any(isinstance(target, ast.Name) and target.id == "__version__"
                                                for target in node.targets):
            if not isinstance(node.value, ast.Constant) or not isinstance(node.value.value, str):
                raise VersionError("Source version must be a static string")
            assignments.append(node.value.value)
    if len(assignments) != 1:
        raise VersionError("Expected one static source version")
    parse_version(assignments[0])
    return assignments[0]


def read_source_version(source=SOURCE):
    return parse_source_version(source.read_text(encoding="utf-8"))


def check_release_version(candidate, listing, main_version=None):
    current = parse_version(candidate)
    versions = set()
    for line in listing.splitlines():
        if not line:
            continue
        match = REF.fullmatch(line)
        if not match:
            raise VersionError("Malformed remote tag listing")
        tag = match.group(1)
        if tag.startswith("v") and SEMVER.fullmatch(tag[1:]):
            versions.add(parse_version(tag[1:]))
    if not versions:
        raise VersionError("No existing stable release tags found; cannot establish a version floor")
    if current in versions:
        raise VersionError(f"Version {candidate} is already tagged; increment __version__")
    latest = max(versions)
    if current <= latest:
        raise VersionError(f"Version {candidate} is older than existing stable tag v{'.'.join(map(str, latest))}")
    if main_version is not None and current <= parse_version(main_version):
        raise VersionError(f"Version {candidate} must exceed current main version {main_version}")
    return latest


def main():
    try:
        version = read_source_version()
        # --refs excludes peeled annotated-tag pseudo-refs. No GH token is
        # needed for this public, read-only tag inventory.
        listing = subprocess.check_output(
            ["git", "ls-remote", "--tags", "--refs", REPO, "refs/tags/v*"],
            text=True, timeout=30)
        # Main can already contain an unpublished version. Read its exact
        # current source without checking it out or executing any of its code.
        subprocess.check_call(["git", "fetch", "--no-tags", "--depth=1", REPO, "refs/heads/main"], timeout=30)
        main_source = subprocess.check_output(["git", "show", "FETCH_HEAD:repotopo/__init__.py"],
                                              text=True, timeout=30)
        main_version = parse_source_version(main_source)
        latest = check_release_version(version, listing, main_version)
    except (OSError, SyntaxError, subprocess.SubprocessError, VersionError) as err:
        print(f"Release version preflight refused: {err}", file=sys.stderr)
        return 1
    print(f"REPOTOPO_RELEASE_VERSION_AVAILABLE v{version} (highest existing v{'.'.join(map(str, latest))}; main v{main_version})")
    return 0


if __name__ == "__main__":
    sys.exit(main())
