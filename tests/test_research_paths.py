"""Workflow literals and Git paths share a portable spelling."""

import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from repotopo import analyze, rust


class ResearchPaths(unittest.TestCase):
    def test_windows_checkout_matches_workflow_without_hiding_missing_files(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            workflow = root / ".github/workflows/check.yml"
            workflow.parent.mkdir(parents=True)
            workflow.write_text(
                "steps:\n"
                "  - run: rustc research/demo/checked.rs\n"
                "  - run: rustc research/demo/missing.rs\n",
                encoding="utf-8",
            )
            folder = root / "research/demo"
            folder.mkdir(parents=True)
            for name in ("checked.rs", "unused.rs"):
                (folder / name).write_text("fn main() {}\n", encoding="utf-8")

            # Emulate only the checkout separator, even on a Unix CI runner.
            relpath = os.path.relpath

            def windows_path(path, start):
                return relpath(path, start).replace("/", "\\")

            with patch.object(os.path, "relpath", windows_path), patch.object(os, "sep", "\\"):
                raw = rust.extract(tmp, {"packages": []})
            research = analyze.analyze(raw, {}, {"product_entries": []})["research"]
            self.assertEqual(research["missing"], ["research/demo/missing.rs"])
            self.assertEqual(research["unreferenced"], ["research/demo/unused.rs"])
            self.assertEqual(research["files"], 2)
