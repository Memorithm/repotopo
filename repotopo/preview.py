"""Bounded documentation and product-output inventory from an exact checkout.

Never executes source, follows symlinks, fetches URLs or claims that a declared
or documented result was produced. Referenced raster screenshots are inline
local data, not a live preview of an untrusted repository.
"""
import base64
import os
import re
from pathlib import PurePosixPath
import tomllib
import json

from .walk import FileInventory, read_text

MAX_DOC_BYTES = 256_000
MAX_IMAGE_BYTES = 512_000
MAX_IMAGES = 4
MAX_BLOCKS = 12
MAX_BLOCK_CHARS = 2400
IMAGE = re.compile(r"!\[([^\]\n]{0,300})\]\(([^\s)]+)\)")
FENCE = re.compile(r"^\s*(`{3,}|~{3,})\s*([\w+-]*)\s*$")
UPLOAD = re.compile(r"^\s*(?:-\s*)?uses:\s*actions/upload-artifact@[^\s#]+")
FIELDS = re.compile(r"^\s*(name|path):\s*(.*?)\s*$")
SCRIPTS = {"bash", "sh", "shell", "powershell", "pwsh", "cmd", "zsh", "fish", "bat"}
OUTPUTS = {"text", "output", "console", "json", "yaml", "yml", "csv", "tsv", "plaintext", ""}


def _kind(data):
    if data.startswith(b"\x89PNG\r\n\x1a\n"):
        return "image/png"
    if data.startswith(b"\xff\xd8\xff"):
        return "image/jpeg"
    if data.startswith((b"GIF87a", b"GIF89a")):
        return "image/gif"
    if data.startswith(b"RIFF") and data[8:12] == b"WEBP":
        return "image/webp"
    return None


def _image(root, doc, alt, ref, files):
    if len(ref) > 400 or any(c in ref for c in ("\\", ":", "?", "#", "%")):
        return None
    target = PurePosixPath(PurePosixPath(doc).parent, ref)
    if target.is_absolute() or ".." in target.parts:
        return None
    rel = target.as_posix()
    if rel not in files:
        return None
    path = os.path.join(root, *target.parts)
    try:
        # The file inventory excludes symlinks, including directory symlinks.
        if os.path.islink(path) or os.path.getsize(path) > MAX_IMAGE_BYTES:
            return None
        with open(path, "rb") as handle:
            data = handle.read(MAX_IMAGE_BYTES + 1)
    except OSError:
        return None
    mime = _kind(data)
    if not mime or len(data) > MAX_IMAGE_BYTES:
        return None
    return {"path": rel, "doc": doc, "alt": alt, "mime": mime,
            "base64": base64.b64encode(data).decode("ascii")}


def _doc(path, text):
    lines = text.splitlines()
    blocks, paragraph = [], []
    fence = None
    start = 0
    payload = []
    for no, line in enumerate(lines, 1):
        m = FENCE.match(line)
        if fence:
            if m and m[1][0] == fence[0][0] and len(m[1]) >= len(fence[0]) and not m[2]:
                lang = fence[1].lower()
                if lang in SCRIPTS | OUTPUTS and payload and len(blocks) < MAX_BLOCKS:
                    snippet = "\n".join(payload)
                    blocks.append({"path": path, "line": start, "language": lang,
                                   "kind": "command" if lang in SCRIPTS else "example",
                                   "text": snippet[:MAX_BLOCK_CHARS],
                                   "truncated": len(snippet) > MAX_BLOCK_CHARS})
                fence, payload = None, []
            else:
                payload.append(line)
        elif m:
            fence, start = (m[1], m[2]), no + 1
        elif line.strip() and not line.startswith(("<!--", "[!", "![", "[![", "```", "~~~")) and len(paragraph) < 14:
            paragraph.append(line)
    return {"path": path, "text": "\n".join(paragraph)[:1800]}, blocks


def _artifacts(root, files):
    rows = []
    for path in sorted(f for f in files if f.startswith(".github/workflows/") and f.endswith((".yml", ".yaml"))):
        lines = read_text(os.path.join(root, path), limit=MAX_DOC_BYTES).splitlines()
        for idx, line in enumerate(lines):
            if not UPLOAD.match(line):
                continue
            indent = line.index("uses:")
            fields = {}
            block_indent = None
            for next_line in lines[idx + 1:idx + 60]:
                if not next_line.strip() or next_line.lstrip().startswith("#"):
                    continue
                lead = len(next_line) - len(next_line.lstrip())
                if lead < indent:
                    break
                m = FIELDS.match(next_line)
                if m:
                    if block_indent is not None and lead > block_indent and "path" in fields:
                        fields["path"] += "\n" + next_line.strip()
                        continue
                    fields[m[1]] = m[2]
                    block_indent = lead if m[1] == "path" and m[2] in ("|", ">", "|-", ">-") else None
                elif block_indent is not None and lead > block_indent:
                    fields["path"] += "\n" + next_line.strip()
                else:
                    block_indent = None
            rows.append({"path": path, "line": idx + 1, "name": fields.get("name", "")[:400],
                         "output": fields.get("path", "")[:1600]})
            if len(rows) >= 100:
                return rows
    return rows


def collect(root):
    with FileInventory(root) as files:
        return _collect(root, files)


def _collect(root, files):
    result = {"schema": "repotopo.product-preview/v1", "documents": [], "examples": [],
              "images": [], "descriptions": [], "artifacts": _artifacts(root, files)}
    seen = set()
    docs = sorted(f for f in files if "/" not in f and re.fullmatch(r"readme(?:\.[a-z0-9_-]+)?\.(?:md|markdown|txt)", f, re.I))[:4]
    # Also support a README with no extension.
    docs += [f for f in sorted(f for f in files if f.lower() == "readme") if f not in docs][:1]
    for f in docs:
        text = read_text(os.path.join(root, f), limit=MAX_DOC_BYTES)
        if not text:
            continue
        d, blocks = _doc(f, text)
        result["documents"].append(d)
        result["examples"].extend(blocks[:max(0, MAX_BLOCKS - len(result["examples"]))])
        for alt, ref in IMAGE.findall(text):
            if len(result["images"]) >= MAX_IMAGES:
                break
            im = _image(root, f, alt, ref, files)
            if im and im["path"] not in seen:
                seen.add(im["path"])
                result["images"].append(im)
    for f in ("Cargo.toml", "pyproject.toml", "package.json"):
        if f not in files:
            continue
        text = read_text(os.path.join(root, f), limit=MAX_DOC_BYTES)
        try:
            data = json.loads(text) if f.endswith(".json") else tomllib.loads(text)
            package = data if f.endswith(".json") else data.get("package" if f == "Cargo.toml" else "project", {})
            desc = package.get("description")
            if isinstance(desc, str) and desc:
                result["descriptions"].append({"path": f, "text": desc[:1600]})
        except (ValueError, AttributeError):
            pass
    return result
