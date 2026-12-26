"""Local gallery actions: refresh parameters, exact deletion and HTTP guards."""
import http.client
import json
from pathlib import Path
import tempfile
import threading
import unittest
from unittest import mock

from repotopo import engine, server


class ReportActions(unittest.TestCase):
    def setUp(self):
        self.home = tempfile.TemporaryDirectory()
        self.addCleanup(self.home.cleanup)
        self.root = Path(self.home.name)
        self.reports = self.root / "reports"
        self.id = "gh123/" + "a" * 12 + "-" + "b" * 12
        self.other = "gh123/" + "c" * 12 + "-" + "d" * 12
        self.entries = [
            {"id": self.id, "repo": "example/demo", "repo_id": 123, "sha": "a" * 40, "ref": "feature/x"},
            {"id": self.other, "repo": "example/demo", "repo_id": 123, "sha": "c" * 40, "ref": "main"},
        ]
        for entry in self.entries:
            folder = self.reports / entry["id"]
            folder.mkdir(parents=True)
            data = {"repo": entry["repo"], "head": {"sha": entry["sha"], "short": entry["sha"][:7]},
                    "provenance": {"repo_id": entry["repo_id"], "graph_version": 2, "params": {"weeks": 12, "base": None}},
                    "issues": []}
            (folder / "report.json").write_text(json.dumps(data))
            (folder / "index.html").write_text("old")
        (self.reports / "index.json").write_text(json.dumps(self.entries))
        for d in ("repos", "profiles"):
            (self.root / d).mkdir()
            (self.root / d / "sentinel").write_text("do not remove")
        p = mock.patch.object(engine.fetch, "home", return_value=self.home.name)
        p.start()
        self.addCleanup(p.stop)

    def test_refresh_preserves_ref_history_and_known_identity(self):
        args = engine.refresh_args(self.id)
        self.assertEqual(args, {"repo": "example/demo@feature/x", "weeks": 12, "force": True,
                                "expected_repo_id": 123, "base": None})
        with mock.patch.object(engine.fetch, "repo_identity", return_value={"id": 456}), \
             mock.patch.object(engine.fetch, "fetch", side_effect=AssertionError("must not fetch replaced repo")):
            with self.assertRaisesRegex(ValueError, "identity changed"):
                engine.analyze_repo(args["repo"], expected_repo_id=args["expected_repo_id"])

    def test_delete_is_exact_and_preserves_every_other_revision_and_cache(self):
        self.assertTrue(engine.delete_report(self.id))
        self.assertFalse((self.reports / self.id).exists())
        self.assertTrue((self.reports / self.other / "report.json").is_file())
        self.assertEqual([x["id"] for x in engine.list_reports()], [self.other])
        for d in ("repos", "profiles"):
            self.assertEqual((self.root / d / "sentinel").read_text(), "do not remove")
        with self.assertRaises(KeyError):
            engine.delete_report(self.id)

    def test_delete_rolls_back_if_index_commit_fails(self):
        before = (self.reports / self.id / "report.json").read_bytes()
        with mock.patch.object(engine.store, "write_atomic", side_effect=OSError("disk")):
            with self.assertRaises(OSError):
                engine.delete_report(self.id)
        self.assertEqual((self.reports / self.id / "report.json").read_bytes(), before)
        self.assertEqual(engine.list_reports(), self.entries)

    def test_invalid_path_and_symlink_refused(self):
        for bad in ("../" + "a"*12 + "-" + "b"*12, "gh123/../../repos", "gh123/unknown"):
            with self.assertRaises(KeyError):
                engine.delete_report(bad)
        path = self.reports / self.id
        import shutil
        shutil.rmtree(path)
        try:
            path.symlink_to(self.root / "repos", target_is_directory=True)
        except (OSError, NotImplementedError):
            self.skipTest("directory symlinks not available")
        with self.assertRaises(KeyError):
            engine.delete_report(self.id)
        self.assertEqual((self.root / "repos" / "sentinel").read_text(), "do not remove")

    def test_local_http_actions_require_confirmation_and_same_origin(self):
        httpd = server.http.server.ThreadingHTTPServer(("127.0.0.1", 0), server.Handler)
        t = threading.Thread(target=httpd.serve_forever, daemon=True)
        t.start()
        conn = http.client.HTTPConnection(*httpd.server_address)
        hdr = {"X-Repotopo": "1", "Content-Type": "application/json"}
        def post(path, obj, headers=hdr):
            conn.request("POST", path, json.dumps(obj), headers=headers)
            r = conn.getresponse()
            return r.status, json.loads(r.read())
        try:
            with mock.patch.object(server, "_job", return_value={"id": "job"}) as job:
                self.assertEqual(post("/api/reports/"+self.id+"/refresh", {})[0], 202)
                job.assert_called_once_with("analyze", engine.refresh_args(self.id))
            path = "/api/reports/"+self.id+"/delete"
            self.assertEqual(post(path, {"confirm": self.id}, {})[0], 403)
            self.assertEqual(post(path, {"confirm": self.id}, {**hdr, "Origin": "https://evil.example"})[0], 403)
            self.assertEqual(post(path, {})[0], 400)
            self.assertEqual(post(path, {"confirm": self.other})[0], 400)
            with mock.patch.object(server, "JOBS", {"job": {"state": "starting", "args": {"repo": "example/demo@main"}}}):
                self.assertEqual(post(path, {"confirm": self.id})[0], 409)
            self.assertTrue((self.reports / self.id).exists())
            self.assertEqual(post(path, {"confirm": self.id}), (200, {"deleted": self.id}))
            self.assertEqual(post(path, {"confirm": self.id})[0], 404)
        finally:
            conn.close()
            httpd.shutdown()
            httpd.server_close()
            t.join(timeout=3)
