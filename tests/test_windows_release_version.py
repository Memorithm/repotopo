"""Read-only Windows release version preflight, without GitHub writes."""
import importlib.util
import pathlib
import tempfile
import unittest
from unittest import mock
import subprocess

SCRIPT = pathlib.Path(__file__).resolve().parents[1] / "packaging/windows/check-release-version.py"
SPEC = importlib.util.spec_from_file_location("check_release_version", SCRIPT)
V = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(V)


def refs(*names):
    return "".join(f"{'a' * 40}\trefs/tags/{name}\n" for name in names)


class VersionPreflight(unittest.TestCase):
    def test_published_version_is_refused_and_next_unused_accepted(self):
        listing = refs("v0.3.0", "v0.3.1", "unreal-v8.0.0", "v0.3.2-rc1")
        with self.assertRaisesRegex(V.VersionError, "already tagged"):
            V.check_release_version("0.3.1", listing)
        self.assertEqual(V.check_release_version("0.3.2", listing), (0, 3, 1))

    def test_reserved_and_downgrade_and_semantic_order(self):
        listing = refs("v0.3.1", "v0.3.10")
        for stale in ("0.3.10", "0.3.2"):
            with self.assertRaises(V.VersionError):
                V.check_release_version(stale, listing)
        self.assertEqual(V.check_release_version("0.3.11", listing), (0, 3, 10))

    def test_unpublished_main_version_cannot_be_reused(self):
        listing = refs("v0.3.1")
        with self.assertRaisesRegex(V.VersionError, "must exceed current main"):
            V.check_release_version("0.3.2", listing, "0.3.2")
        self.assertEqual(V.check_release_version("0.3.3", listing, "0.3.2"), (0, 3, 1))

    def test_unknown_inventory_or_invalid_source_fails_closed(self):
        for listing in ("", refs("unreal-v0.3.1"), "not a valid git ref"):
            with self.assertRaises(V.VersionError):
                V.check_release_version("0.3.2", listing)
        for version in ("0.03.2", "0.3", "0.3.2-rc", "00.3.2"):
            with self.assertRaises(V.VersionError):
                V.check_release_version(version, refs("v0.3.1"))

    def test_static_source_version_only(self):
        with tempfile.TemporaryDirectory() as root:
            path = pathlib.Path(root) / "__init__.py"
            path.write_text('__version__ = "0.3.2"\n', encoding="utf-8")
            self.assertEqual(V.read_source_version(path), "0.3.2")
            for bad in ('__version__ = make_version()\n',
                        '__version__ = "0.3.2"\n__version__ = "0.3.3"\n', ""):
                path.write_text(bad, encoding="utf-8")
                with self.assertRaises(V.VersionError):
                    V.read_source_version(path)

    def test_network_failure_does_not_allow_build(self):
        with mock.patch.object(V.subprocess, "check_output",
                               side_effect=subprocess.CalledProcessError(1, ["git"])):
            self.assertEqual(V.main(), 1)
