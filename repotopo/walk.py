"""Parcours borné d'une copie de dépôt : liens symboliques ignorés, dossiers
générés ignorés, taille et nombre de fichiers plafonnés."""

import os

SKIP_DIRS = {".git", "node_modules", "target", "vendor", "dist", "build", "out", ".venv", "venv", "env",
             "__pycache__", ".tox", ".mypy_cache", ".pytest_cache", ".next", ".cache", "third_party",
             "site-packages", "coverage", ".idea", ".vscode"}
MAX_FILES = 60_000
MAX_BYTES = 2_000_000


class TooLarge(Exception):
    pass


def iter_files(root, max_files=MAX_FILES):
    """Chemins relatifs (séparateur `/`) des fichiers ordinaires du dépôt."""
    out = []
    root = os.path.abspath(root)
    for base, dirs, files in os.walk(root, followlinks=False):
        dirs[:] = sorted(d for d in dirs if d not in SKIP_DIRS and not os.path.islink(os.path.join(base, d)))
        for name in sorted(files):
            path = os.path.join(base, name)
            if os.path.islink(path) or not os.path.isfile(path):
                continue
            out.append(os.path.relpath(path, root).replace(os.sep, "/"))
            if len(out) > max_files:
                raise TooLarge(f"plus de {max_files} fichiers")
    return out


def read_text(path, limit=MAX_BYTES):
    try:
        if os.path.islink(path) or os.path.getsize(path) > limit:
            return ""
        with open(path, encoding="utf-8", errors="replace") as handle:
            return handle.read()
    except OSError:
        return ""
