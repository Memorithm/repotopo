"""Repository inventory: ignore links/generated directories and bound source reads."""

import os
import sqlite3
import tempfile

SKIP_DIRS = {".git", "node_modules", "target", "vendor", "dist", "build", "out", ".venv", "venv", "env",
             "__pycache__", ".tox", ".mypy_cache", ".pytest_cache", ".next", ".cache", "third_party",
             "site-packages", "coverage", ".idea", ".vscode"}
MAX_BYTES = 2_000_000


class TooLarge(Exception):
    pass


def _raise_walk_error(err):
    raise err


def iter_file_paths(root, max_files=None):
    """Deterministic relative regular file paths; optional explicit count budget."""
    root = os.path.abspath(root)
    count = 0
    for base, dirs, files in os.walk(root, followlinks=False, onerror=_raise_walk_error):
        dirs[:] = sorted(d for d in dirs if d not in SKIP_DIRS and
                         not os.path.islink(os.path.join(base, d)) and not
                         (hasattr(os.path, "isjunction") and os.path.isjunction(os.path.join(base, d))))
        for name in sorted(files):
            path = os.path.join(base, name)
            if os.path.islink(path) or not os.path.isfile(path):
                continue
            count += 1
            if max_files is not None and count > max_files:
                raise TooLarge(f"more than {max_files} files")
            yield os.path.relpath(path, root).replace(os.sep, "/")


def iter_files(root, max_files=None):
    """Compatibility list API. Analysis uses the disk-backed inventory."""
    return list(iter_file_paths(root, max_files))


class FileInventory:
    """Reusable ordered, indexed path inventory with a bounded SQLite cache."""

    def __init__(self, root, max_files=None):
        self.root, self.max_files = root, max_files

    def __enter__(self):
        self.work = tempfile.TemporaryDirectory(prefix="repotopo-inventory-")
        self.db = None
        try:
            self.db = sqlite3.connect(os.path.join(self.work.name, "files.db"))
            self.db.execute("PRAGMA cache_size=-512")
            self.db.execute("CREATE TABLE files (seq INTEGER PRIMARY KEY, path BLOB UNIQUE NOT NULL)")
            self.count = 0
            for path in iter_file_paths(self.root, self.max_files):
                self.db.execute("INSERT INTO files(path) VALUES (?)", (os.fsencode(path),))
                self.count += 1
                if self.count % 1024 == 0:
                    self.db.commit()
            self.db.commit()
            return self
        except BaseException:
            self.__exit__(None, None, None)
            raise

    def __exit__(self, *_):
        try:
            if self.db is not None:
                self.db.close()
        finally:
            self.work.cleanup()

    def __iter__(self):
        for (path,) in self.db.execute("SELECT path FROM files ORDER BY seq"):
            yield os.fsdecode(path)

    def __len__(self):
        return self.count

    def __contains__(self, path):
        return self.db.execute("SELECT 1 FROM files WHERE path=?", (os.fsencode(path),)).fetchone() is not None


def read_text(path, limit=MAX_BYTES):
    try:
        if os.path.islink(path) or os.path.getsize(path) > limit:
            return ""
        with open(path, encoding="utf-8", errors="replace") as handle:
            return handle.read()
    except OSError:
        return ""
