"""Static operation inventory: exact local paths, no execution or remote loads."""
import base64
import tempfile
from pathlib import Path
import unittest

from repotopo import preview, render, server

# One valid tiny PNG to exercise extraction without an external asset.
PNG = base64.b64decode("iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mP8/x8AAwMCAO+a0h8AAAAASUVORK5CYII=")


class Preview(unittest.TestCase):
    def test_collect_documented_example_screenshot_and_artifact_safe_only(self):
        with tempfile.TemporaryDirectory() as d:
            root = Path(d)
            (root / "images").mkdir()
            (root / "images" / "demo.png").write_bytes(PNG)
            (root / "images" / "fake.svg").write_text("<svg><script>alert(1)</script></svg>")
            (root / "images" / "big.png").write_bytes(PNG + b"x"*preview.MAX_IMAGE_BYTES)
            (root / "README.md").write_text(
                "# Example\nProduces a report.\n![demo](images/demo.png)\n"
                "![remote](https://example.invalid/never.png)\n![svg](images/fake.svg)\n"
                "![big](images/big.png)\n![traversal](../secret.png)\n"
                "```bash\npython -m example --out x\n```\n```json\n{\"status\":\"ok\"}\n```\n"
                "```bash\nunclosed command\n"
            )
            (root / "pyproject.toml").write_text('[project]\nname="example"\ndescription="Offline report producer"\n')
            w = root / ".github" / "workflows"
            w.mkdir(parents=True)
            (w / "build.yml").write_text(
                "jobs:\n  build:\n    steps:\n      - name: Save\n        uses: actions/upload-artifact@v4\n"
                "        with:\n          name: report\n          path: |\n            out/index.html\n            out/report.json\n"
                "      - name: Other\n        run: echo nope\n"
            )
            p = preview.collect(d)
            self.assertEqual(p["schema"], "repotopo.product-preview/v1")
            self.assertEqual(p["descriptions"], [{"path":"pyproject.toml","text":"Offline report producer"}])
            self.assertIn("Produces a report.", p["documents"][0]["text"])
            self.assertEqual([b["kind"] for b in p["examples"]], ["command","example"])
            self.assertEqual(p["examples"][0]["text"],"python -m example --out x")
            self.assertEqual([i["path"] for i in p["images"]],["images/demo.png"])
            self.assertEqual(base64.b64decode(p["images"][0]["base64"]),PNG)
            self.assertEqual(p["artifacts"][0]["name"],"report")
            self.assertIn("out/report.json",p["artifacts"][0]["output"])
            self.assertNotIn("echo nope",p["artifacts"][0]["output"])

    def test_no_remote_or_symlink_images_even_when_documented(self):
        with tempfile.TemporaryDirectory() as d, tempfile.TemporaryDirectory() as external:
            root=Path(d);outside=Path(external)/"outside.png";outside.write_bytes(PNG)
            (root/"README.md").write_text("![outside](link.png)\n![remote](https://example.invalid/test.png)")
            try:
                (root/"link.png").symlink_to(outside)
            except (OSError, NotImplementedError):
                self.skipTest("symlinks unavailable")
            self.assertEqual(preview.collect(d)["images"],[])

    def test_operation_tab_and_script_embedded(self):
        report={"repo":"example/demo","head":{"short":"aaaaaaa"},"issues":[]}
        page=render.html(report, server.PKG)
        self.assertIn('data-v="operation"',page)
        self.assertIn("window.initOperation",page)
        self.assertIn('id="opReceipts"',page)
