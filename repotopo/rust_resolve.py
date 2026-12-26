"""Static name resolution for Rust, beyond `crate::module` paths.

Everything here reads source text that `rust.strip_comments` has already
cleaned (no comments, string literals emptied, line breaks kept), so offsets
still map to the original lines. Nothing is compiled or executed.

What is resolved:

- `#[cfg(test)]` items (inline test modules, test-only `use`, helpers) are
  split from the production text: a test does not make a product consumer.
- unit tests (`#[test]`, `#[tokio::test]`, `#[rstest]`, `#[test_case]`,
  `#[quickcheck]`, `proptest!`), with their line and `#[ignore]`;
- `pub use` re-exports at the crate root, including globs and modules
  re-exported from another crate, so `my_core::Item` points to the module
  that defines `Item`;
- crate aliases (`use x as y;`, `extern crate x as y;`, Cargo `package =`
  renames, `[lib] name`);
- `macro_rules!` macros (exported or local) and their call sites;
- trait implementations (`impl path::Trait for T`).

What is not resolved is reported as such (`unresolved`), never guessed:
method calls through type inference, dynamic dispatch, macros that build
paths, `#[path]` tricks beyond the declared one.
"""

import bisect
import re

CFG_ATTR = re.compile(r"#\[\s*cfg\s*\((.*?)\)\s*\]", re.S)
INNER_TEST = re.compile(r"#!\[\s*cfg\s*\(\s*test\s*\)\s*\]")
NOT_CALL = re.compile(r"not\s*\([^()]*\)")


def is_test_cfg(inner):
    """`test`, `all(test, …)`: test-only. `any(test, …)` and `not(test)` are not."""
    inner = inner.strip()
    if inner == "test":
        return True
    if inner.startswith("all"):
        return bool(re.search(r"\btest\b", NOT_CALL.sub("", inner)))
    return False


def item_end(text, i):
    """End offset of the item that starts at `i` (after its attribute): the
    first `;` or matched `{…}` block at bracket depth 0."""
    depth, n = 0, len(text)
    while i < n:
        c = text[i]
        if c in "([":
            depth += 1
        elif c in ")]":
            depth -= 1
        elif depth <= 0 and c == ";":
            return i + 1
        elif depth <= 0 and c == "{":
            d, i = 1, i + 1
            while i < n and d:
                ch = text[i]
                if ch == "{":
                    d += 1
                elif ch == "}":
                    d -= 1
                i += 1
            return i
        i += 1
    return n


def test_spans(text):
    if INNER_TEST.search(text[:2000]):
        return [(0, len(text))]
    spans, pos = [], 0
    for m in CFG_ATTR.finditer(text):
        if m.start() < pos or not is_test_cfg(m.group(1)):
            continue
        end = item_end(text, m.end())
        spans.append((m.start(), end))
        pos = end
    return spans


def _blank(segment):
    return "\n".join(" " * len(line) for line in segment.split("\n"))


def split_tests(text):
    """(production text, test text): same length and lines as `text`, the
    other part blanked."""
    spans = test_spans(text)
    if not spans:
        return text, _blank(text) if text.strip() else text
    prod, test, last = [], [], 0
    for a, b in spans:
        prod += [text[last:a], _blank(text[a:b])]
        test += [_blank(text[last:a]), text[a:b]]
        last = b
    prod.append(text[last:])
    test.append(_blank(text[last:]))
    return "".join(prod), "".join(test)


class Lines:
    """Offset -> line number (1-based)."""

    def __init__(self, text):
        self.nl = [m.start() for m in re.finditer("\n", text)]

    def __call__(self, offset):
        return bisect.bisect_right(self.nl, offset - 1) + 1


TEST_ATTRS = re.compile(
    r"^#\[\s*(?:(?:tokio|async_std|actix_rt|actix_web|sqlx|test_log)::)?"
    r"(?:test|rstest|quickcheck|test_case|wasm_bindgen_test)\b")
FN_WITH_ATTRS = re.compile(
    r"((?:#\[[^\]]*\]\s*)+)(?:pub(?:\s*\([^)]*\))?\s+)?(?:const\s+)?(?:async\s+)?(?:unsafe\s+)?(?:extern\s+\"\"\s+)?fn\s+(\w+)")
PROPTEST = re.compile(r"\bproptest!\s*\{")


def unit_tests(text):
    """[(name, offset, ignored)] of the test functions in `text`."""
    out, seen = [], set()
    for m in FN_WITH_ATTRS.finditer(text) if "#[" in text else ():
        attrs = re.findall(r"#\[[^\]]*\]", m.group(1))
        if not any(TEST_ATTRS.match(a) for a in attrs):
            continue
        ignored = any(re.match(r"#\[\s*ignore\b", a) for a in attrs)
        out.append((m.group(2), m.start(2), ignored))
        seen.add(m.start(2))
    for m in PROPTEST.finditer(text) if "proptest!" in text else ():
        end = item_end(text, m.end() - 1)
        for f in re.finditer(r"\bfn\s+(\w+)", text[m.end():end]):
            off = m.end() + f.start(1)
            if off not in seen:
                out.append((f.group(1), off, False))
    return out


def split_top(s):
    parts, depth, cur = [], 0, []
    for ch in s:
        if ch == "{":
            depth += 1
        elif ch == "}":
            depth -= 1
        if ch == "," and depth == 0:
            parts.append("".join(cur))
            cur = []
        else:
            cur.append(ch)
    parts.append("".join(cur))
    return parts


def expand_use(tree, prefix=()):
    """`a::{b, c::{d as e}, f::*}` -> [(('a','b'), None, False),
    (('a','c','d'), 'e', False), (('a','f'), None, True)]."""
    out = []
    for part in split_top(re.sub(r"\s+", " ", tree).strip()):
        part = part.strip()
        if not part:
            continue
        if "{" in part:
            head, _, rest = part.partition("{")
            inner = rest[: rest.rfind("}")]
            segs = tuple(x.strip() for x in head.strip().split("::") if x.strip())
            out += expand_use(inner, prefix + segs)
            continue
        alias = None
        m = re.match(r"(.*?)\s+as\s+(\w+)$", part)
        if m:
            part, alias = m.group(1), m.group(2)
        segs = tuple(x.strip() for x in part.split("::") if x.strip())
        glob = bool(segs) and segs[-1] == "*"
        if glob:
            segs = segs[:-1]
        if segs and segs[-1] == "self":
            segs = segs[:-1]
        out.append((prefix + segs, alias, glob))
    return out


USE_STMT = re.compile(r"(?<![\w$])(pub(?:\s*\([^)]*\))?\s+)?use\s+([^;]+);")
ALIAS_STMT = re.compile(r"(?<![\w])(?:extern\s+crate|use)\s+(\w+)\s+as\s+(\w+)\s*;")
TOP_ITEM = re.compile(
    r"^(?:pub(?:\s*\([^)]*\))?\s+)?(?:const\s+|async\s+|unsafe\s+|extern\s+\"\"\s+)*"
    r"(?:fn|struct|enum|trait|type|const|static|union|mod)\s+(\w+)", re.M)
PUB_ITEM = re.compile(
    r"^pub(?:\s*\([^)]*\))?\s+(?:const\s+|async\s+|unsafe\s+|extern\s+\"\"\s+)*"
    r"(?:fn|struct|enum|trait|type|const|static|union|mod)\s+(\w+)", re.M)
MACRO_DEF = re.compile(r"((?:#\[[^\]]*\]\s*)*)macro_rules!\s*(\w+)")
MACRO_USE = re.compile(r"(?<![\w$])(\w+)!\s*[\(\[\{]")
IMPL_FOR = re.compile(r"\bimpl\s*(?:<[^{;]*?>)?\s*!?\s*((?:\w+::)*\w+)\s*(?:<[^{;]*?>)?\s+for\s+")
PRESENT = re.compile(r"\b(\w+)\s*::")


def uses_of(text):
    """Use statements of a text: [(segs, alias, glob, is_pub, offset)]."""
    out = []
    for m in USE_STMT.finditer(text):
        for segs, alias, glob in expand_use(m.group(2)):
            out.append((segs, alias, glob, bool(m.group(1)), m.start()))
    return out


def glob_uses_of(text):
    """Only whole-crate globs matter to scan_refs; skip other use trees.

    Use the original USE_STMT regex and expand_use parser so malformed,
    aliased and nested trees have exactly the previous semantics.
    """
    if "*" not in text or "use" not in text:
        return
    for m in USE_STMT.finditer(text):
        tree = m.group(2)
        if "*" not in tree:
            continue
        for segs, _alias, glob in expand_use(tree):
            if glob and len(segs) == 1:
                yield segs[0]


def aliases(text, idents):
    """Local names of workspace crates in a text (`use x as y;`)."""
    return {b: a for a, b in ALIAS_STMT.findall(text) if a in idents} if "as" in text else {}


def pub_names(text):
    return set(PUB_ITEM.findall(text))


def top_names(text):
    return set(TOP_ITEM.findall(text))


def macro_defs(text):
    """[(name, exported)]."""
    return [(m.group(2), "macro_export" in m.group(1)) for m in MACRO_DEF.finditer(text)] if "macro_rules!" in text else []


def macro_calls(text):
    out = {}
    for m in MACRO_USE.finditer(text) if "!" in text else ():
        out.setdefault(m.group(1), m.start(1))
    return out


def impls(text):
    """[(trait path segments, offset)]."""
    return [(tuple(m.group(1).split("::")), m.start(1)) for m in IMPL_FOR.finditer(text)] if "impl" in text else []


def _indexed_matches(pattern, text, positions):
    """Match only known prefix offsets, preserving finditer's non-overlap rule.

    PRESENT records the word start; the `$crate` regex may also start one
    character earlier. Always try that earlier offset first, and then the
    word offset (a preceding dollar may itself be excluded by lookbehind).
    """
    end = 0
    for start in positions:
        starts = (start - 1, start) if start and text[start - 1] == "$" else (start,)
        for pos in starts:
            if pos < end:
                continue
            match = pattern.match(text, pos)
            if match:
                end = match.end()
                yield match
                break


def refs_at(text, prefix, positions=None):
    """(name, offset) reached by `prefix::name` or `prefix::{a, b::{..}}`.

    The optional sorted positions come from the single PRESENT scan. Keep
    direct matches before tree matches, exactly as with the independent
    regex scans, including first-reference order for diagnostics.
    """
    direct = re.compile(prefix + r"\s*::\s*(\w+)")
    trees = re.compile(prefix + r"\s*::\s*\{")
    direct_matches = direct.finditer(text) if positions is None else _indexed_matches(direct, text, positions)
    tree_matches = trees.finditer(text) if positions is None else _indexed_matches(trees, text, positions)
    out = [(m.group(1), m.start()) for m in direct_matches]
    for m in tree_matches:
        i, depth, cur, parts = m.end(), 1, "", []
        while i < len(text) and depth > 0:
            ch = text[i]
            if ch == "{":
                depth += 1
            elif ch == "}":
                depth -= 1
                if depth == 0:
                    break
            if depth == 1 and ch == ",":
                parts.append(cur)
                cur = ""
            else:
                cur += ch
            i += 1
        parts.append(cur)
        for part in parts:
            head = re.match(r"\s*(\w+)", part)
            if head:
                out.append((head.group(1), m.start()))
    return out


class Resolution:
    """Name tables of a workspace (modules, root re-exports, macros, traits)
    and the scan of one text against them."""

    def __init__(self, crates, lib_texts, texts, renames):
        self.crates = crates
        self.idents = {c["ident"]: n for n, c in crates.items()}
        self.renames = renames
        self.mods = {n: set(c["mods"]) for n, c in crates.items()}
        self.root_defined, self.root_items, self.reexported = {}, {}, {}
        self.macro_names, self.macros, self.exported_macros, self.traits = {}, {}, {}, {}
        for n, c in crates.items():
            for m, mod in c["mods"].items():
                nid = f"{n}::{m}"
                for t in mod.get("_traits", ()):
                    self.traits.setdefault(n, {}).setdefault(t, set()).add(nid)
                for _rel, _st, prod, _test, _lines in texts.get((n, m), []):
                    for name, exported in macro_defs(prod):
                        self.macro_names.setdefault((n, m), set()).add(name)
                        self.macros.setdefault(n, {}).setdefault(name, set()).add(nid)
                        if exported:
                            self.exported_macros.setdefault(n, {}).setdefault(name, set()).add(nid)
        pending = []
        for n, (_rel, _st, prod, _test, _lines) in lib_texts.items():
            self.root_defined[n] = top_names(prod) - self.mods[n]
            for name, exported in macro_defs(prod):
                if exported:
                    self.root_defined[n].add(name)
            local = self.local_idents(n, prod)
            pending += [(n, segs, alias, glob, local) for segs, alias, glob, is_pub, _ in uses_of(prod) if is_pub]
        for _ in range(2):  # re-exports of re-exports
            for args in pending:
                self._reexport(*args)

    def local_idents(self, n, text, target=False):
        """Names under which workspace crates are reachable from crate `n`."""
        out = {i: c for i, c in self.idents.items() if target or c != n}
        out.update(self.renames.get(n, {}))
        for alias, ident in aliases(text, self.idents).items():
            out[alias] = self.idents[ident]
        return out

    def _pub_of(self, c, m):
        return self.crates[c]["mods"][m].get("_pub", set()) if m in self.crates.get(c, {}).get("mods", {}) else set()

    def _reexport(self, n, segs, alias, glob, local):
        segs = list(segs)
        if segs and segs[0] in ("self", "crate"):
            segs = segs[1:]
        if not segs:
            return
        table = self.root_items.setdefault(n, {})
        if segs[0] in self.mods[n]:
            node, owner = f"{n}::{segs[0]}", n
            self.reexported.setdefault(n, set()).add(segs[0])
        elif segs[0] in local:
            owner = local[segs[0]]
            if len(segs) == 1:
                if glob:
                    for name, nid in self.root_items.get(owner, {}).items():
                        table.setdefault(name, nid)
                    for m in self.mods.get(owner, ()):
                        table.setdefault(m, f"{owner}::{m}")
                return
            node, _ = self.resolve(owner, segs[1])
            if node is None:
                return
        else:
            return
        if glob:
            c, m = node.split("::", 1)
            for name in self._pub_of(c, m):
                table.setdefault(name, node)
            return
        name = alias or segs[-1]
        if name not in self.mods[n]:
            table.setdefault(name, node)

    def resolve(self, c, name):
        """(module id or None, how): path, reexport, macro, root, unresolved."""
        if name in self.mods.get(c, ()):
            return f"{c}::{name}", "path"
        node = self.root_items.get(c, {}).get(name)
        if node:
            return node, "reexport"
        defs = self.exported_macros.get(c, {}).get(name)
        if defs and len(defs) == 1:
            return next(iter(defs)), "macro"
        if name in self.root_defined.get(c, ()) or name in ("self", "super", "crate"):
            return None, "root"
        return None, "unresolved"

    def scan_refs(self, n, own, ftexts, test=False, target=False):
        """Modules reached by the production (or test) part of `ftexts`.
        Returns ({module: [count, path, line, how]}, [unresolved refs])."""
        found, unresolved = {}, []
        own_id = f"{n}::{own}" if own else None
        single = bool(own) and len(ftexts) == 1

        def hit(nid, how, relp, line):
            if not nid or nid == own_id:
                return
            if nid in found:
                found[nid][0] += 1
            else:
                found[nid] = [1, relp, line, how]

        for relp, _st, prod, testt, lines in ftexts:
            text = testt if test else prod
            if not text.strip():
                continue
            local = self.local_idents(n, text, target=target)
            present = {}
            for match in PRESENT.finditer(text):
                name = match.group(1)
                if name in local or name in ("crate", "super"):
                    present.setdefault(name, []).append(match.start(1))
            prefixes = []
            if not target:
                prefixes.append((r"(?<![\w:])\$?crate", n, "crate"))
                if single and not test:
                    prefixes.append((r"(?<![\w:])super", n, "super"))
            for ident, c in local.items():
                if ident in present:
                    prefixes.append((r"(?<![\w:$])" + ident, c, ident))
            for rx, c, shown in prefixes:
                for name, off in refs_at(text, rx, present.get(shown, ())):
                    nid, how = self.resolve(c, name)
                    if nid:
                        hit(nid, how, relp, lines(off))
                    elif how == "unresolved" and len(unresolved) < 50:
                        unresolved.append({"ref": f"{shown}::{name}", "path": relp, "line": lines(off)})
            for crate_ident in glob_uses_of(text):
                if crate_ident in local:
                    c = local[crate_ident]
                    for name, nid in self.root_items.get(c, {}).items():
                        if len(name) >= 4 and name not in self.mods.get(c, ()):
                            m = re.search(r"(?<![\w:])" + re.escape(name) + r"\b", text)
                            if m:
                                hit(nid, "glob", relp, lines(m.start()))
            calls = macro_calls(text)
            if calls:
                cands = {} if target else dict(self.macros.get(n, {}))
                for c in set(local.values()):
                    for name, defs in self.exported_macros.get(c, {}).items():
                        cands.setdefault(name, defs)
                for name, off in calls.items():
                    defs = cands.get(name)
                    if defs and len(defs) == 1:
                        hit(next(iter(defs)), "macro", relp, lines(off))
            for segs, off in impls(text):
                if len(segs) > 1:
                    head = segs[0]
                    c = n if head in ("crate", "self") and not target else local.get(head)
                    if c:
                        nid, _ = self.resolve(c, segs[1])
                        hit(nid, "impl", relp, lines(off))
                elif not target:
                    defs = self.traits.get(n, {}).get(segs[0])
                    if defs and len(defs) == 1:
                        hit(next(iter(defs)), "impl", relp, lines(off))
        return found, unresolved

    def scan_module(self, n, m, ftexts):
        found, unresolved = self.scan_refs(n, m, ftexts)
        tfound, _ = self.scan_refs(n, m, ftexts, test=True)
        uses, xuses, at = {}, {}, {}
        for nid, (cnt, relp, line, how) in sorted(found.items()):
            c, mm = nid.split("::", 1)
            if c == n:
                uses[mm] = cnt
            else:
                xuses.setdefault(c, {})[mm] = cnt
            at[nid] = [relp, line, how]
        tuse = {nid: v[1:3] for nid, v in sorted(tfound.items()) if nid not in found}
        return uses, xuses, at, tuse, unresolved
