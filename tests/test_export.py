"""The existing local report route exposes export controls without changing the saved analysis."""
import http.client
import json
from pathlib import Path
import tempfile
import threading
import unittest
from unittest import mock

from repotopo import render, server, store


class ReportExport(unittest.TestCase):
    def test_render_embeds_both_local_export_controls(self):
        report = {"repo": "example/demo", "head": {"sha": "a" * 40, "short": "a" * 7},
                  "issues": [{"key": "issue"}]}
        page = render.html(report, server.PKG)
        self.assertIn('id="exportHtml"', page)
        self.assertIn('id="exportJson"', page)
        self.assertIn("window.TOPO_EXPORT.bind(T,window.I18N)", page)
        self.assertIn("window.TOPO_EXPORT={metadata,json,html,filename,download,bind}", page)

    def test_reopen_v2_legacy_report_without_reanalysis_or_writes(self):
        report_id = "nm-example__demo/" + "a" * 12 + "-" + "b" * 12
        with tempfile.TemporaryDirectory() as home:
            folder = Path(home) / "reports" / report_id
            folder.mkdir(parents=True)
            index = folder / "index.html"
            legacy = b"<html>old report view</html>"
            index.write_bytes(legacy)
            saved = folder / "report.json"
            report = {"repo": "example/demo", "head": {"sha": "a" * 40, "short": "a" * 7},
                      "provenance": {"graph_version": store.GRAPH_VERSION},
                      "issues": [{"key": "active"}, {"key": "accepted", "accepted": "intentional"}]}
            original = json.dumps(report).encode()
            saved.write_bytes(original)
            with mock.patch.object(server.fetch, "home", return_value=home), \
                 mock.patch.object(server.engine, "analyze_repo", side_effect=AssertionError("must not analyze")):
                httpd = server.http.server.ThreadingHTTPServer(("127.0.0.1", 0), server.Handler)
                thread = threading.Thread(target=httpd.serve_forever, daemon=True)
                thread.start()
                try:
                    conn = http.client.HTTPConnection(*httpd.server_address)
                    def get(name):
                        conn.request("GET", f"/r/{report_id}/{name}")
                        response = conn.getresponse()
                        self.assertEqual(response.status, 200)
                        return response.read()
                    page = get("index.html")
                    self.assertIn(b'id="exportHtml"', page)
                    self.assertIn(b'id="exportJson"', page)
                    self.assertIn(b'"key":"accepted"', page)
                    self.assertEqual(get("report.json"), original)
                    self.assertEqual(index.read_bytes(), legacy)
                    self.assertEqual(saved.read_bytes(), original)
                    # Incompatible/malformed analysis stays unchanged.
                    saved.write_text(json.dumps({"provenance": {"graph_version": 1}, "issues": []}))
                    self.assertEqual(get("index.html"), legacy)
                    saved.write_text("invalid json")
                    self.assertEqual(get("index.html"), legacy)
                    conn.close()
                finally:
                    httpd.shutdown()
                    httpd.server_close()
                    thread.join(timeout=3)
