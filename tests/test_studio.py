import base64
import copy
import hashlib
import json
import os
from pathlib import Path
import tempfile
import threading
import unittest
from unittest import mock
import urllib.error
import urllib.request

from repotopo import cli, engine, server, studio


SHA = "a" * 40
KEY = "b" * 64
RID = "c" * 12
RECEIPT_SHA = RID + "d" * 52


def fixture():
    receipt = {"id": RID, "sha256": RECEIPT_SHA, "sha": SHA, "current": True, "kind": "trace",
               "source": {"url": "https://example.invalid/private?token=DO_NOT_EXPORT"}}
    observed = {"s": "proven", "why": {"k": "ev.observed.yes", "p": {"n": 4}},
                "ref": {"receipt": RID, "sha": SHA, "kind": "trace", "source": receipt["source"]}}
    return {
        "repo": "Owner/Project", "head": {"sha": SHA},
        "provenance": {"repo": "Owner/Project", "sha": SHA, "key": KEY, "repo_id": 42,
                       "graph_version": 2, "receipts": [RID]},
        "graph": {"nodes": [
            {"id": "p::a", "name": "a", "crate": "p", "status": "api", "loc": 15, "path": "src/a.rs"},
            {"id": "p::b", "name": "b", "crate": "p", "status": "orphelin", "loc": 2, "path": "src/b.rs"}],
            "targets": [{"id": "bin:p:main", "name": "main", "crate": "p", "kind": "bin", "status": "workflow",
                         "loc": 8, "path": "src/main.rs", "uses": ["p::a"]}],
            "edges": [["p::a", "p::b", 2]], "sccs": []},
        "axes": {"nodes": {}, "edges": {"p::a>p::b": {"observed": observed}}, "receipts": [receipt]},
        "issues": [{"key": "orphan:b", "node": "p::b", "title": "B is orphaned", "severity": "élevé",
                    "path": "src/b.rs", "line": 2, "links": [{"host": "bin:p:main", "code": "DO_NOT_EXPORT"}]}],
        "prompt": "DO_NOT_EXPORT", "external": {"secret": "DO_NOT_EXPORT"},
    }


class StudioManifest(unittest.TestCase):
    def test_exact_projection_and_receipt_state(self):
        report = fixture()
        data = studio.encode_manifest(report)
        manifest = json.loads(data)
        self.assertEqual(studio.encode_manifest(report), data)
        self.assertEqual(manifest["counts"], {"modules": 2, "targets": 1, "static_edges": 2,
                                             "proposals": 1, "unbound_proposals": 0,
                                             "runtime_verified_edges": 1, "issues": 1})
        self.assertNotIn(b"DO_NOT_EXPORT", data)
        by_kind = {e["kind"]: e for e in manifest["edges"]}
        self.assertTrue(by_kind["import"]["runtime_verified"])
        self.assertEqual(by_kind["import"]["axes"]["observed"]["count"], 4)
        self.assertFalse(by_kind["entry"]["runtime_verified"])
        self.assertFalse(by_kind["proposal"]["runtime_verified"])
        self.assertEqual(by_kind["proposal"]["axes"]["observed"]["state"], "unknown")
        self.assertEqual(set(manifest["nodes"][0]["axes"]), set(studio.evidence.AXES))
        self.assertEqual(manifest["flow"], "illustrative_static_references")

    def test_false_observation_and_invalid_graph_fail_closed(self):
        mutations = [
            lambda r: r["head"].update(sha="x" * 40),
            lambda r: r["provenance"].update(sha="b" * 40),
            lambda r: r["graph"]["nodes"].append(r["graph"]["nodes"][0]),
            lambda r: r["graph"]["edges"].append(["p::a", "missing", 1]),
            lambda r: r["graph"]["nodes"][0].update(path="../escape"),
            lambda r: r["graph"]["edges"].append(r["graph"]["edges"][0]),
            lambda r: r["axes"]["edges"]["p::a>p::b"]["observed"].pop("ref"),
            lambda r: r["axes"]["edges"]["p::a>p::b"]["observed"]["ref"].update(sha="e" * 40),
            lambda r: r["axes"]["edges"]["p::a>p::b"]["observed"]["why"]["p"].update(n=0),
            lambda r: r["axes"]["edges"]["p::a>p::b"]["observed"]["why"]["p"].update(n=2**53),
            lambda r: r["provenance"].update(receipts=[]),
        ]
        for change in mutations:
            report = fixture()
            change(report)
            with self.subTest(change=change), self.assertRaises(studio.StudioError):
                studio.make_manifest(report)
        with mock.patch.object(studio, "MAX_NODES", 2), self.assertRaises(studio.StudioError):
            studio.make_manifest(fixture())

    def test_explicit_export_without_binary_and_no_overwrite(self):
        with tempfile.TemporaryDirectory() as d:
            src, dst = Path(d)/"report.json", Path(d)/"manifest.json"
            src.write_text(json.dumps(fixture()), encoding="utf-8")
            with mock.patch.dict(os.environ, {"REPOTOPO_STUDIO_BINARY": ""}):
                self.assertEqual(cli.main(["studio-export", str(src), "--out", str(dst)]), 0)
                data = dst.read_bytes()
                self.assertEqual(data, studio.encode_manifest(fixture()))
                self.assertEqual(cli.main(["studio-export", str(src), "--out", str(dst)]), 1)
                self.assertEqual(dst.read_bytes(), data)
                self.assertFalse(studio.available())
            src.write_text('{"repo":"a","repo":"b"}', encoding="utf-8")
            with self.assertRaises(studio.StudioError):
                studio.read_report(src)

    def test_launch_uses_only_configured_executable_and_local_manifest(self):
        with tempfile.TemporaryDirectory() as d:
            root = Path(d)
            binary = root / ("RepoTopoStudio.exe" if os.name == "nt" else "RepoTopoStudio")
            binary.write_bytes(b"test double only")
            binary.chmod(0o700)
            process = mock.Mock(returncode=0)
            process.wait.return_value = 0

            def launch_stub(argv, **kwargs):
                self.assertEqual(argv[0], str(binary.resolve()))
                self.assertEqual(argv[2], "-RepoTopoRevision=" + SHA)
                manifest_path = Path(base64.b64decode(argv[1].split("=", 1)[1]).decode("utf-8"))
                self.assertEqual(manifest_path.read_bytes(), studio.encode_manifest(fixture()))
                self.assertFalse(kwargs["shell"])
                self.assertNotIn("GITHUB_TOKEN", kwargs["env"])
                self.assertNotIn("REPOTOPO_GITHUB_TOKEN", kwargs["env"])
                self.assertNotIn("LD_PRELOAD", kwargs["env"])
                process.manifest = manifest_path
                return process

            with mock.patch.dict(os.environ, {"REPOTOPO_HOME": str(root / "cache"),
                                                "REPOTOPO_STUDIO_BINARY": str(binary),
                                                "GITHUB_TOKEN": "secret", "REPOTOPO_GITHUB_TOKEN": "secret",
                                                "LD_PRELOAD": "secret"}), mock.patch.object(studio.subprocess, "Popen", side_effect=launch_stub):
                self.assertTrue(studio.available())
                self.assertIs(studio.launch(fixture(), wait=True), process)
                self.assertFalse(process.manifest.exists())
            running = mock.Mock()
            running.poll.return_value = None
            with mock.patch.dict(os.environ, {"REPOTOPO_STUDIO_BINARY": str(binary)}), mock.patch.object(studio, "_process", running):
                with self.assertRaises(studio.StudioBusy):
                    studio.launch(fixture())
            with mock.patch.dict(os.environ, {"REPOTOPO_STUDIO_BINARY": str(root / "UnrealEditor.exe")}):
                self.assertFalse(studio.available())

    def test_stored_route_requires_exact_identity_and_same_origin(self):
        report = fixture()
        with tempfile.TemporaryDirectory() as d, mock.patch.dict(os.environ, {"REPOTOPO_HOME": d,
                                                                            "REPOTOPO_STUDIO_BINARY": ""}):
            path = Path(engine.report_dir(report["repo"], SHA, KEY, 42))
            path.mkdir(parents=True)
            (path / "report.json").write_text(json.dumps(report), encoding="utf-8")
            report_id = engine.report_id_of(str(path))
            self.assertEqual(studio.saved_report(report_id, SHA, KEY), report)
            with self.assertRaises(studio.StudioError):
                studio.saved_report(report_id, "e" * 40, KEY)
            httpd = server._Server(("127.0.0.1", 0), server.Handler)
            thread = threading.Thread(target=httpd.serve_forever, daemon=True)
            thread.start()
            base = f"http://127.0.0.1:{httpd.server_address[1]}"
            try:
                with urllib.request.urlopen(base+"/api/studio/status", timeout=5) as response:
                    self.assertEqual(json.load(response), {"available": False})
                endpoint = base + "/api/reports/" + report_id + "/studio"

                def post(origin, revision=SHA):
                    req = urllib.request.Request(endpoint, data=json.dumps({"revision": revision, "report_key": KEY}).encode(),
                                                 headers={"Origin": origin, "X-Repotopo": "1", "Content-Type": "application/json"})
                    try:
                        with urllib.request.urlopen(req, timeout=5) as response:
                            return response.status
                    except urllib.error.HTTPError as error:
                        return error.code

                with mock.patch.object(studio, "launch") as launch:
                    self.assertEqual(post("http://localhost:9999"), 403)
                    self.assertEqual(post(base, "e" * 40), 400)
                    launch.assert_not_called()
                    self.assertEqual(post(base), 202)
                    launch.assert_called_once_with(report)
            finally:
                httpd.shutdown()
                httpd.server_close()
                thread.join()
