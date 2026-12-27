"""Contract tests only: synthetic PE headers/receipts and mocked GitHub publication.
They do not build Unreal, run an installer, or contact GitHub.
"""
import copy
import hashlib
import importlib.util
import json
from pathlib import Path
import struct
import subprocess
import sys
import tempfile
import unittest

SCRIPT = Path(__file__).resolve().parents[1] / "packaging/windows/verify-unreal-package.py"
SPEC = importlib.util.spec_from_file_location("verify_unreal_package", SCRIPT)
V = importlib.util.module_from_spec(SPEC)
sys.modules[SPEC.name] = V
SPEC.loader.exec_module(V)
SOURCE = "1" * 40
VERSION = "0.3.1"
TAG = "unreal-v" + VERSION
D = "a" * 64


def synthetic_pe(machine=0x14C):
    magic = 0x10B if machine == 0x14C else 0x20B
    size = 224 if machine == 0x14C else 240
    blob = bytearray(1024)
    blob[:2] = b"MZ"
    struct.pack_into("<I", blob, 0x3C, 128)
    blob[128:132] = b"PE\0\0"
    struct.pack_into("<HH", blob, 132, machine, 1)
    struct.pack_into("<HH", blob, 148, size, 0x2)
    struct.pack_into("<H", blob, 152, magic)
    return bytes(blob)


def fixture(path, machine=0x14C):
    blob = synthetic_pe(machine)
    digest = hashlib.sha256(blob).hexdigest()
    (path / V.EXE).write_bytes(blob)
    (path / V.CHECKSUM).write_bytes(f"{digest}  {V.EXE}\r\n".encode("ascii"))
    smoke = {"revision": SOURCE, "nodes": 12, "edges": 22, "issues": 2,
             "log_sha256": D, "marker": V.MARKER}
    prov = {"schema": V.SCHEMA, "source_sha": SOURCE, "version": VERSION,
            "engine": {"major": 5, "minor": 9, "patch": 0, "changelist": 1},
            "runtime": {"files": 100, "bytes": 10000000, "manifest_sha256": D},
            "smoke": {"packaged": smoke, "installed": {**smoke, "log_sha256": "b" * 64}},
            "installed_bridge": True, "installer": {"name": V.EXE, "sha256": digest, "bytes": len(blob)}}
    (path / V.PROVENANCE).write_text(json.dumps(prov), encoding="utf-8")
    return prov


class FakeGitHub:
    def __init__(self, package):
        self.package = package
        self.calls = []
        self.tag = None
        self.main = SOURCE
        self.checked_out = SOURCE
        self.version = VERSION
        self.reserved = False
        self.created = False
        self.tag_created = False
        self.bad_digest = False
        self.bad_release = False
        self.change_latest = False
        self.classic = {"id": 99, "tag_name": "v0.3.1", "draft": False, "prerelease": False,
                        "assets": [{"name": n, "size": 20, "state": "uploaded", "digest": "sha256:" + D}
                                   for n in ("RepoTopo-Setup.exe", "RepoTopo-Setup.exe.sha256")]}

    def __call__(self, args):
        self.calls.append(args)
        if args == ["git", "rev-parse", "HEAD"]:
            return self.checked_out
        if args == ["git", "show", "HEAD:repotopo/__init__.py"]:
            return f'__version__ = "{self.version}"'
        if args[:2] == ["git", "ls-remote"]:
            return "" if self.tag is None else self.tag + "\trefs/tags/" + TAG
        if args[:3] == ["gh", "api", "--paginate"]:
            return "999" if self.reserved else ""
        if args[:4] == ["gh", "api", "--method", "POST"]:
            assert not self.tag
            assert args[4:] == [f"repos/{V.REPO}/git/refs", "-f", f"ref=refs/tags/{TAG}", "-f", f"sha={SOURCE}"]
            self.tag_created = True
            self.tag = SOURCE
            return json.dumps({"ref": "refs/tags/" + TAG, "object": {"sha": SOURCE}})
        if args[:3] == ["gh", "release", "create"]:
            assert self.tag == SOURCE
            assert "--prerelease" in args and "--latest=false" in args and "--verify-tag" in args
            assert "--clobber" not in args
            self.created = True
            return "mocked release"
        if args[:2] == ["gh", "api"]:
            route = args[2]
            if route.endswith("/releases/latest"):
                result = copy.deepcopy(self.classic)
                if self.created and self.change_latest:
                    result["id"] += 1
                return json.dumps(result)
            if route.endswith("/git/ref/heads/main"):
                return json.dumps({"object": {"sha": self.main}})
            if route.endswith("/releases/tags/" + TAG):
                records = [{"name": n, "size": value[0], "state": "uploaded", "digest": "sha256:" + value[1]}
                           for n, value in self.package.assets.items()]
                if self.bad_digest:
                    records[0]["digest"] = "sha256:" + "f" * 64
                return json.dumps({"tag_name": TAG, "draft": False, "prerelease": not self.bad_release,
                                   "assets": records})
        raise AssertionError(f"Unexpected mocked command: {args}")


class Contract(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.path = Path(self.tmp.name)
        self.prov = fixture(self.path)

    def verify(self):
        return V.verify_package(self.path, SOURCE, VERSION)

    def rewrite(self, prov):
        (self.path / V.PROVENANCE).write_text(json.dumps(prov), encoding="utf-8")

    def test_both_realistic_pe_bootstrap_headers(self):
        self.assertEqual(self.verify().machine, "x86-bootstrap")
        fixture(self.path, 0x8664)
        self.assertEqual(self.verify().machine, "x64-bootstrap")

    def test_cli_check_only(self):
        result = subprocess.run([sys.executable, "-B", str(SCRIPT), "--dist", str(self.path),
                                 "--source-sha", SOURCE, "--version", VERSION],
                                capture_output=True, text=True, check=True)
        self.assertIn(f"REPOTOPO_UNREAL_PACKAGE_VERIFIED {TAG} {SOURCE}", result.stdout)

    def test_unexpected_files_and_bad_checksum(self):
        (self.path / "private.log").write_text("private", encoding="utf-8")
        with self.assertRaises(V.Refusal):
            self.verify()
        (self.path / "private.log").unlink()
        (self.path / V.CHECKSUM).write_text("bad", encoding="ascii")
        with self.assertRaises(V.Refusal):
            self.verify()

    def test_false_header_even_when_hash_matches(self):
        blob = bytearray(synthetic_pe())
        blob[128:132] = b"FAIL"
        digest = hashlib.sha256(blob).hexdigest()
        self.prov["installer"]["sha256"] = digest
        (self.path / V.EXE).write_bytes(blob)
        (self.path / V.CHECKSUM).write_text(f"{digest}  {V.EXE}\n", encoding="ascii")
        self.rewrite(self.prov)
        with self.assertRaisesRegex(V.Refusal, "signature"):
            self.verify()

    def test_provenance_exact_schema_and_smoke_refusals(self):
        mutations = (
            lambda p: p.update(extra="/home/private/source"),
            lambda p: p.update(source_sha="2" * 40),
            lambda p: p.update(version="0.3.2"),
            lambda p: p["engine"].update(minor=8),
            lambda p: p["engine"].update(changelist=-1),
            lambda p: p["runtime"].update(files=0),
            lambda p: p["runtime"].update(manifest_sha256="bogus"),
            lambda p: p["smoke"]["packaged"].update(marker="fake"),
            lambda p: p["smoke"]["packaged"].update(revision="2" * 40),
            lambda p: p["smoke"]["installed"].update(nodes=13),
            lambda p: p["smoke"]["installed"].update(edges=0),
            lambda p: p["smoke"]["installed"].update(issues=-1),
            lambda p: p["smoke"]["installed"].update(log_sha256="bogus"),
            lambda p: p.update(installed_bridge=1),
            lambda p: p["installer"].update(bytes=1025),
            lambda p: p["installer"].update(sha256="c" * 64),
        )
        for mutate in mutations:
            p = copy.deepcopy(self.prov)
            mutate(p)
            self.rewrite(p)
            with self.subTest(p=p), self.assertRaises(V.Refusal):
                self.verify()

    def test_duplicate_json_and_symlink(self):
        provenance = self.path / V.PROVENANCE
        text = provenance.read_text(encoding="utf-8")
        provenance.write_text('{"schema":"fake",' + text[1:], encoding="utf-8")
        with self.assertRaises(V.Refusal):
            self.verify()
        fixture(self.path)
        with tempfile.TemporaryDirectory() as external:
            outside = Path(external) / "p.json"
            provenance.replace(outside)
            try:
                provenance.symlink_to(outside)
            except (OSError, NotImplementedError):
                self.skipTest("symlinks unavailable")
            with self.assertRaises(V.Refusal):
                self.verify()

    def fake(self):
        package = self.verify()
        return package, FakeGitHub(package)

    def publish(self, package, runner, approval=V.APPROVAL):
        return V.publish(package, V.REPO, approval, runner)

    def test_publish_explicit_approval_creates_tag_and_prerelease_not_latest(self):
        package, runner = self.fake()
        self.assertEqual(self.publish(package, runner), "published")
        self.assertTrue(runner.tag_created)
        self.assertTrue(runner.created)
        command = next(c for c in runner.calls if c[:3] == ["gh", "release", "create"])
        self.assertEqual(command[3], TAG)
        self.assertEqual(set(command[4:7]), {str(self.path.resolve() / name) for name in V.ARTIFACTS})

    def test_wrong_approval_no_calls(self):
        package, runner = self.fake()
        with self.assertRaises(V.Refusal):
            self.publish(package, runner, "wrong")
        self.assertFalse(runner.calls)

    def test_collision_advanced_main_reserved_version_and_source_mismatch(self):
        for attr, value in (("tag", "2" * 40), ("main", "2" * 40), ("reserved", True),
                            ("checked_out", "2" * 40), ("version", "0.3.2")):
            package, runner = self.fake()
            setattr(runner, attr, value)
            with self.subTest(attr=attr), self.assertRaises(V.Refusal):
                self.publish(package, runner)
            self.assertFalse(runner.tag_created or runner.created)

    def test_existing_identical_release_is_idempotent_even_after_main_advances(self):
        package, runner = self.fake()
        runner.tag = SOURCE
        runner.main = "2" * 40
        self.assertEqual(self.publish(package, runner), "already-verified")
        self.assertFalse(runner.created or runner.tag_created)

    def test_existing_release_digest_or_type_mismatch_never_overwrites(self):
        for attr in ("bad_digest", "bad_release"):
            package, runner = self.fake()
            runner.tag = SOURCE
            setattr(runner, attr, True)
            with self.subTest(attr=attr), self.assertRaises(V.Refusal):
                self.publish(package, runner)
            self.assertFalse(runner.created or runner.tag_created)

    def test_classic_latest_changed_after_publication_is_detected(self):
        package, runner = self.fake()
        runner.change_latest = True
        with self.assertRaisesRegex(V.Refusal, "Classic Latest changed"):
            self.publish(package, runner)
        self.assertTrue(runner.created)

    def test_remote_asset_digest_mismatch_after_creation_is_detected(self):
        package, runner = self.fake()
        runner.bad_digest = True
        with self.assertRaisesRegex(V.Refusal, "digest/size mismatch"):
            self.publish(package, runner)
        self.assertTrue(runner.created)


if __name__ == "__main__":
    unittest.main()
