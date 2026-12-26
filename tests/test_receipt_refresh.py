"""A refresh cannot overwrite the exact evidence selection of another report."""
import hashlib
import json
from pathlib import Path
import tempfile
import unittest
from unittest import mock

from repotopo import engine, evidence, fetch, store
from test_repotopo import git, write


class ReceiptRefresh(unittest.TestCase):
    def setUp(self):
        self.home = tempfile.TemporaryDirectory()
        self.addCleanup(self.home.cleanup)
        self.root = Path(self.home.name)
        self.repo = self.root / "source"
        self.repo.mkdir()
        git(str(self.repo), "init", "-q")
        git(str(self.repo), "config", "user.email", "test@example.invalid")
        git(str(self.repo), "config", "user.name", "test")
        write(str(self.repo), {"Cargo.toml": '[package]\nname="demo"\nversion="0.1.0"\n', "src/main.rs": "fn main() {}\n"})
        git(str(self.repo), "add", ".")
        git(str(self.repo), "commit", "-qm", "base")
        self.sha = git(str(self.repo), "rev-parse", "HEAD").strip()
        self.ext = self.root / "external"
        self.ext.mkdir()
        self.home_dir = self.root / "home"
        self.home_dir.mkdir()
        self.identity = {"id": 123}
        for patch in (
            mock.patch.object(fetch, "home", return_value=str(self.home_dir)),
            mock.patch.object(engine, "profile_dir", return_value=None),
            mock.patch.object(fetch, "repo_identity", return_value=self.identity),
            mock.patch.object(fetch, "fetch", return_value=(str(self.repo), "example", "demo", self.sha, self.sha)),
        ):
            patch.start()
            self.addCleanup(patch.stop)

    def receipt(self, extra=None):
        data = {"schema": evidence.SCHEMA, "repo": "example/demo", "repo_id": 123, "sha": self.sha,
                "kind": "trace", "entry": "bin:demo:demo", "source": {"url": "https://example.invalid/run/1"},
                "counters": {"bin:demo:demo": 1},
                "outputs": [{"name": "report.json", "sha256": "a"*64, "bytes": 7, "kind": "test report"}]}
        if extra:
            data.update(extra)
        blob = json.dumps(data).encode()
        (self.ext / "trace.json").write_bytes(blob)
        return hashlib.sha256(blob).hexdigest()

    def test_external_selection_survives_refresh_and_plain_report_is_distinct(self):
        digest = self.receipt()
        plain, plain_index = engine.analyze_repo("example/demo", weeks=0, reuse=False)
        rich, rich_index = engine.analyze_repo("example/demo", weeks=0, reuse=False, receipts_dirs=(str(self.ext),))
        self.assertNotEqual(plain_index["id"], rich_index["id"])
        self.assertEqual(rich["provenance"]["external_receipts_sha256"], [digest])
        self.assertEqual(rich["axes"]["receipts"][0]["outputs"][0]["sha256"], "a"*64)
        bundle_file = Path(engine.safe_report_dir(rich_index["id"])) / ".receipts" / (digest+".json")
        self.assertTrue(bundle_file.is_file())
        self.assertEqual(hashlib.sha256(bundle_file.read_bytes()).hexdigest(), digest)
        # Original caller path disappears; refresh still uses exact managed bytes.
        (self.ext/"trace.json").unlink()
        args = engine.refresh_args(rich_index["id"])
        self.assertEqual(args["receipt_report_id"], rich_index["id"])
        reopened, index = engine.analyze_repo(args["repo"], weeks=args["weeks"], reuse=False,
                                             expected_repo_id=args["expected_repo_id"], receipt_report_id=args["receipt_report_id"])
        self.assertEqual(index["id"], rich_index["id"])
        self.assertEqual(reopened["provenance"]["external_receipts_sha256"], [digest])
        self.assertEqual(len(reopened["axes"]["receipts"]), 1)
        self.assertEqual(reopened["axes"]["nodes"]["bin:demo:demo"]["observed"]["s"], "proven")
        self.assertEqual(engine.load_report(plain_index["id"])["axes"]["receipts"], [])
        # A caller cannot overwrite the original view with another receipt set.
        self.receipt({"counters":{"bin:demo:demo":2}})
        _, other = engine.analyze_repo("example/demo", weeks=0, reuse=False, receipts_dirs=(str(self.ext),))
        self.assertNotEqual(other["id"], index["id"])
        self.assertEqual(engine.load_report(index["id"])["provenance"]["external_receipts_sha256"], [digest])

    def test_tampered_bundle_and_legacy_external_refused(self):
        digest = self.receipt()
        _, idx = engine.analyze_repo("example/demo", weeks=0, reuse=False, receipts_dirs=(str(self.ext),))
        report_dir = Path(engine.safe_report_dir(idx["id"]))
        managed = report_dir / ".receipts" / (digest+".json")
        managed.write_text("changed")
        with self.assertRaisesRegex(ValueError, "digest"):
            engine.refresh_args(idx["id"])
        saved = engine.load_report(idx["id"])
        saved["provenance"].pop("external_receipts_sha256")
        (report_dir/"report.json").write_text(json.dumps(saved))
        with self.assertRaisesRegex(ValueError, "legacy report"):
            engine.refresh_args(idx["id"])

    def test_duplicate_content_does_not_double_count_and_invalid_outputs_ignored(self):
        digest = self.receipt({"outputs":[{"name":"declared","sha256":"x","bytes":3},
                                       {"name":"verified metadata","sha256":"b"*64,"bytes":42}]})
        (self.ext/"copy.json").write_bytes((self.ext/"trace.json").read_bytes())
        acc, refs = evidence.load_receipts([str(self.ext)],"example/demo",123,self.sha)
        self.assertEqual(len(acc),1)
        self.assertEqual(acc[0]["sha256"],digest)
        self.assertEqual(evidence.receipt_outputs(acc[0]),[{"name":"verified metadata","sha256":"b"*64,"bytes":42,"kind":"","summary":""}])
