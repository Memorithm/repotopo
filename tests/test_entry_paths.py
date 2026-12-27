"""Static entry points use repository paths independently of the analyzer host."""

import json
import ntpath
import os
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from repotopo import cargo_lite, polyglot


class EntryPaths(unittest.TestCase):
    def test_windows_node_bin_and_relative_imports_match_git_paths(self):
        files = {
            "plugin/package.json": json.dumps({"name": "plugin", "bin": {"inspect": "./bin/run.js"}}),
            "plugin/bin/run.js": "import '../src/entry.js'",
            "plugin/src/entry.ts": "import './render'",
            "plugin/src/render.ts": "export const render = 1",
            "plugin/src/unused.ts": "export const unused = 2",
        }
        with tempfile.TemporaryDirectory() as root:
            for name, text in files.items():
                target = Path(root, name)
                target.parent.mkdir(parents=True, exist_ok=True)
                target.write_text(text, encoding="utf-8")
            # Exercise the Windows normalization rule without changing how the
            # test opens local files on Unix.
            paths = SimpleNamespace(normpath=ntpath.normpath, join=os.path.join,
                                    dirname=ntpath.dirname, basename=ntpath.basename)
            with patch.object(polyglot, "os", SimpleNamespace(path=paths)):
                data = polyglot.javascript(root, sorted(files))
            self.assertEqual([t["name"] for t in data["targets"]], ["inspect"])
            self.assertEqual(data["targets"][0]["path"], "plugin/bin/run.js")
            mods = data["crates"]["plugin"]["mods"]
            self.assertEqual(mods["bin"]["uses"], {"entry": 1})
            self.assertEqual(mods["entry"]["uses"], {"render": 1})
            self.assertFalse(mods["unused"]["uses"])

    def test_python_module_and_console_script_do_not_share_target_id(self):
        files = {"demo/__init__.py": "", "demo/__main__.py": "from .cli import main\nmain()",
                 "demo/cli.py": "def main(): pass",
                 "pyproject.toml": '[project.scripts]\ndemo = "demo.cli:main"\n'}
        with tempfile.TemporaryDirectory() as root:
            for name, contents in files.items():
                path = Path(root, name)
                path.parent.mkdir(parents=True, exist_ok=True)
                path.write_text(contents, encoding="utf-8")
            targets = polyglot.python(root, sorted(files))["targets"]
            self.assertEqual({t["name"] for t in targets}, {"demo", "demo.__main__"})
            self.assertEqual({t["path"] for t in targets}, {"pyproject.toml", "demo/__main__.py"})
            self.assertEqual({tuple(t["launch"]) for t in targets}, {("demo",), ("demo/__main__.py", "python -m demo")})

    def test_explicit_cargo_path_owns_only_its_source(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "src/bin").mkdir(parents=True)
            for path in ["src/main.rs", "src/bin/helper.rs", "src/bin/extra.rs"]:
                (root / path).write_text("fn main() {}", encoding="utf-8")
            manifest = root / "Cargo.toml"
            package = '[package]\nname = "kernel"\nversion = "1.0.0"\nedition = "2021"\n'
            alias = '[[bin]]\nname = "tool"\npath = "src/bin/helper.rs"\n'

            def names(declarations):
                manifest.write_text(package + declarations, encoding="utf-8")
                return sorted(t["name"] for t in cargo_lite.metadata(tmp)["packages"][0]["targets"])

            self.assertEqual(names(alias), ["extra", "kernel", "tool"])
            self.assertEqual(names(alias + '[[bin]]\nname = "cli"\npath = "./src/main.rs"\n'),
                             ["cli", "extra", "tool"])
