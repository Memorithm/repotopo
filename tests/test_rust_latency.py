"""Equivalence contracts for faster static Rust reference scanning."""
import random
import re
import unittest

from repotopo import rust_resolve as rr


class RustScanEquivalence(unittest.TestCase):
    def compare_refs(self, text):
        names = ("crate", "super", "other_crate", "alias", "é")
        for shown in names:
            positions = [m.start(1) for m in rr.PRESENT.finditer(text) if m.group(1) == shown]
            prefix = (r"(?<![\w:])\$?crate" if shown == "crate" else
                      r"(?<![\w:])super" if shown == "super" else r"(?<![\w:$])" + shown)
            self.assertEqual(rr.refs_at(text, prefix, positions), rr.refs_at(text, prefix), (shown, text))

    def test_prefix_positions_keep_exact_offset_order_and_nonoverlap(self):
        for text in (
            "crate::one; crate::{two, three::{x, y}, four}; crate::last;",
            "$crate::one; x$crate::two; ::$crate::three; $$crate::{a, b};",
            "crate:: crate::nested; crate:: {crate::x, crate::{z}}",
            "other_crate :: alias::m; other_crate:: {a, b::{c}}; $other_crate::x",
            "super ::x; ::super::y; xsuper::z; super:: {a, b}",
            "é::x; é:: {a, b}; a_é::z; é:: é::x",
            "crate:: {unclosed, other_crate::x; crate:: {nested",
        ):
            self.compare_refs(text)
        rng = random.Random(20261227)
        tokens = ["crate", "$crate", "$", "super", "alias", "other_crate", "é", "x", "::", ":", " ", "\t",
                  "\n", "{", "}", ",", ";", "a", "_"]
        for _ in range(250):
            self.compare_refs("".join(rng.choices(tokens, k=rng.randrange(1, 150))))

    def test_whole_crate_glob_filter(self):
        texts = ["use a::*; pub use b::{a, c::*}; use d::z; use e::{*};",
                 "use a::b::*; use a::{self, *}; pub(crate) use c::*;",
                 "use a as b; let x = 4*3; use foo:: { bar };",
                 "use a::{a::{*}, *}; pub use a::*;",
                 "use something:: {nested, invalid:: { x, * }; use another::*;"]
        for text in texts:
            expected = [segs[0] for segs, _, glob, _, _ in rr.uses_of(text) if glob and len(segs) == 1]
            self.assertEqual(list(rr.glob_uses_of(text)), expected)

    def test_blank_and_line_lookup_preserve_non_ascii_and_all_offsets(self):
        for text in ("", "a\n\n β\r\n\U0001f600", "  \t\r", "\nend\n", "foo\x00bar"):
            self.assertEqual(rr._blank(text), re.sub(r"[^\n]", " ", text))
            lines = rr.Lines(text)
            for i in range(len(text)+1):
                self.assertEqual(lines(i), text[:i].count("\n") + 1)
