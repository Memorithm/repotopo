"""Large repository admission and malformed archive regression tests."""
import io
import os
import queue
import subprocess
import sys
import tarfile
import tempfile
import threading
import time
import unittest
from unittest import mock

from repotopo import engine, extract, history, walk


def archive(*entries):
    out = io.BytesIO()
    with tarfile.open(fileobj=out, mode="w") as tar:
        for name, contents in entries:
            info = tarfile.TarInfo(name)
            info.size = len(contents)
            tar.addfile(info, io.BytesIO(contents))
    return out.getvalue()


class LargeRepository(unittest.TestCase):
    def test_exact_git_revision_beyond_both_old_limits(self):
        # Create a real Git tree, without executing any repository content or
        # materializing a second 80k-file working tree.
        with tempfile.TemporaryDirectory() as root:
            def git(*args, data=None):
                return subprocess.check_output(["git", *args], cwd=root, input=data)
            git("init", "-q")
            empty = git("hash-object", "-w", "--stdin", data=b"").strip()
            source = git("hash-object", "-w", "--stdin", data=b"def useful():\n    return 42\n").strip()
            entries = bytearray()
            for i in range(80_001):
                entries.extend(b"100644 " + empty + b"\t" + f"data/{i // 1000:03d}/f{i:06d}.txt\n".encode())
            entries.extend(b"100644 " + empty + b"\t__init__.py\n")
            entries.extend(b"100644 " + source + b"\tmodule.py\n")
            git("update-index", "--index-info", data=bytes(entries))
            tree = git("write-tree").decode().strip()
            sha = git("-c", "user.name=Large test", "-c", "user.email=large@example.invalid",
                      "commit-tree", tree, "-m", "large synthetic tree").decode().strip()
            tmp = history.checkout(root, sha, owner_dir=root)
            try:
                raw = extract.extract(tmp)
                self.assertEqual(raw["file_count"], 80_003)
                self.assertTrue(os.path.isfile(os.path.join(tmp, "data", "080", "f080000.txt")))
                self.assertEqual(raw["languages"]["python"], 1)
                with walk.FileInventory(tmp) as files:
                    self.assertEqual(len(files), 80_003)
                    self.assertIn("data/080/f080000.txt", files)
                    self.assertNotIn("nonexistent.txt", files)
                # Full analysis, including preview and graph construction.
                result = engine.pipeline(tmp, {}, engine.DEFAULT_CONFIG, [])
                self.assertEqual(result["raw"]["file_count"], 80_003)
                self.assertIsNotNone(result["preview"])
            finally:
                history.cleanup(tmp)
            self.assertFalse(os.path.exists(tmp))


class ArchiveSafety(unittest.TestCase):
    def refused(self, data, **kwargs):
        with tempfile.TemporaryDirectory() as dest:
            with self.assertRaises(history.UnsafeArchive):
                history.safe_extract(io.BytesIO(data), dest, **kwargs)

    def test_duplicate_path_and_alias_refused(self):
        self.refused(archive(("a", b"first"), ("a", b"second")))
        self.refused(archive(("a", b"first"), ("./a", b"second")))
        self.refused(archive(("a", b"first"), ("a/b", b"second")))

    def test_windows_and_posix_path_traversal_refused(self):
        for name in ("../escape", "/absolute", "C:/escape", "C:escape",
                     "\\\\host\\share", "bad/../../escape", "foo\\..\\escape"):
            with self.subTest(name=name):
                self.refused(archive((name, b"bad")))

    def test_header_corruption_truncation_and_trailing_data(self):
        data = archive(("a", b"x"), ("b", b"y"))
        corrupt = bytearray(data)
        corrupt[1024] = ord("z")
        for bad in (bytes(corrupt), data[:1025], data[:2048], data[:2560],
                    data[:3072] + b"nonzero"):
            self.refused(bad)

    def test_optional_admission_budgets_are_preserved(self):
        self.refused(archive(("a", b"123")), max_bytes=2)
        self.refused(archive(("a", b"1"), ("b", b"2")), max_members=1)
        self.refused(archive(("a", b"1")), deadline=time.monotonic() - 1)
        with tempfile.TemporaryDirectory() as dest:
            with mock.patch.object(history, "_check_space", side_effect=history.UnsafeArchive("disk full")):
                with self.assertRaisesRegex(history.UnsafeArchive, "disk full"):
                    history.safe_extract(io.BytesIO(archive(("a", b"1"))), dest)

    def test_symbolic_link_is_not_used_as_ancestor(self):
        with tempfile.TemporaryDirectory() as outside, tempfile.TemporaryDirectory() as dest:
            try:
                os.symlink(outside, os.path.join(dest, "link"), target_is_directory=True)
            except OSError:
                self.skipTest("symlink not available")
            with self.assertRaises(history.UnsafeArchive):
                history.safe_extract(io.BytesIO(archive(("link/escape", b"no"))), dest)
            self.assertFalse(os.path.exists(os.path.join(outside, "escape")))

    def test_tarinfo_cache_is_not_retained(self):
        data = archive(*((f"p{i}", b"") for i in range(50)))
        original = tarfile.TarFile.next
        lengths = []
        def observed(tar):
            lengths.append(len(tar.members))
            return original(tar)
        with tempfile.TemporaryDirectory() as dest, mock.patch.object(tarfile.TarFile, "next", observed):
            self.assertEqual(history.safe_extract(io.BytesIO(data), dest), 50)
        self.assertLessEqual(max(lengths), 1)


class SnapshotLeases(unittest.TestCase):
    def test_long_running_checkout_survives_other_process_sweep_and_cleanup(self):
        with tempfile.TemporaryDirectory() as root:
            subprocess.check_call(["git", "init", "-q", root])
            with open(os.path.join(root, "fixture.txt"), "w", encoding="utf-8") as file:
                file.write("lease fixture\n")
            subprocess.check_call(["git", "-C", root, "add", "fixture.txt"])
            subprocess.check_call(["git", "-C", root, "-c", "user.name=Lease test",
                                   "-c", "user.email=lease@example.invalid",
                                   "commit", "-qm", "snapshot"])
            child = subprocess.Popen(
                [sys.executable, "-c",
                 "import os,sys,time; from repotopo import history; "
                 "p=history.checkout(sys.argv[1], 'HEAD', owner_dir=sys.argv[1]); "
                 "open(os.path.join(p, 'witness'), 'w').close(); "
                 "old=time.time()-7200; os.utime(p,(old,old)); "
                 "print(p,flush=True); sys.stdin.read()",
                 root], stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True)
            try:
                ready = queue.Queue()
                reader = threading.Thread(target=lambda: ready.put(child.stdout.readline().strip()), daemon=True)
                reader.start()
                path = ready.get(timeout=20)
                self.assertTrue(path)
                self.assertTrue(os.path.isfile(os.path.join(path, "witness")))
                # The child has its own _active map and the snapshot is old.
                # Neither the janitor nor an accidental cleanup may remove it.
                history.sweep(root)
                history.cleanup(path)
                self.assertTrue(os.path.isfile(os.path.join(path, "witness")))
                self.assertTrue(os.path.isfile(history._lease_path(path)))
            finally:
                child.kill()  # OS releases the lease on abrupt process death.
                child.wait(timeout=10)
                child.stdin.close()
                child.stdout.close()
            history.sweep(root)
            self.assertFalse(os.path.exists(path))
            self.assertFalse(os.path.exists(history._lease_path(path)))

    def test_own_old_snapshot_and_lease_are_cleaned_explicitly(self):
        with tempfile.TemporaryDirectory() as root:
            path = history._new_snapshot(root)
            try:
                old = time.time() - 7200
                os.utime(path, (old, old))
                history.sweep(root)
                self.assertTrue(os.path.isdir(path))
                self.assertFalse(os.path.exists(os.path.join(path, ".lease")))
            finally:
                history.cleanup(path)
            self.assertFalse(os.path.exists(path))
            self.assertFalse(os.path.exists(history._lease_path(path)))

    def test_invalid_or_missing_lease_fails_closed(self):
        with tempfile.TemporaryDirectory() as root:
            paths = [os.path.join(root, "repotopo-rev-" + kind) for kind in ("legacy", "bad")]
            for path in paths:
                os.mkdir(path)
                old = time.time() - 7200
                os.utime(path, (old, old))
            with open(history._lease_path(paths[1]), "wb") as lease:
                lease.write(b"not a valid lease")
            history.sweep(root)
            for path in paths:
                history.cleanup(path)
                self.assertTrue(os.path.isdir(path))


if __name__ == "__main__":
    unittest.main()
