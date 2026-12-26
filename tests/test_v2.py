"""repotopo V2 tests: Rust name resolution, evidence axes and receipts,
provenance and cache, paths, typed MCP tools, bounded job queue."""

import json
import os
import stat
import subprocess
import sys
import tempfile
import threading
import unittest
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from repotopo import analyze, engine, evidence, extract, fetch, issues, mcp, paths, rust, rust_resolve, server, store, subsystem  # noqa: E402
from test_repotopo import git, write  # noqa: E402

WS = {
    "Cargo.toml": '[workspace]\nmembers = ["crates/*"]\n',
    "crates/libx/Cargo.toml": '[package]\nname = "libx"\nversion = "0.1.0"\n[features]\ngpu = []\n',
    "crates/libx/src/lib.rs": (
        "pub mod inner;\npub mod deep;\npub mod traits;\npub mod macros;\nmod island;\nmod quiet;\nmod mixed;\n"
        "#[cfg(feature = \"gpu\")]\npub mod gpu;\n"
        "pub use inner::Thing;\npub fn root_fn() {}\n"),
    "crates/libx/src/inner.rs": "pub struct Thing;\n",
    "crates/libx/src/deep.rs": "pub fn f() {}\n",
    "crates/libx/src/traits.rs": "pub trait Shape { fn area(&self) -> u32; }\n",
    "crates/libx/src/macros.rs": "#[macro_export]\nmacro_rules! mk { () => { 1 } }\n",
    "crates/libx/src/gpu.rs": "pub fn kernel() {}\n",
    # No consumer, but its own unit tests run in CI (one ignored).
    "crates/libx/src/island.rs": (
        "pub fn alone() -> u32 { 2 }\n\n#[cfg(test)]\nmod tests {\n    use super::*;\n"
        "    #[test]\n    fn works() { assert_eq!(alone(), 2); }\n"
        "    #[test]\n    #[ignore]\n    fn slow() {}\n}\n"),
    # Neither consumer nor test.
    "crates/libx/src/quiet.rs": "pub fn nothing() {}\n",
    # A test-only `use` in the middle of the file must not be a product edge.
    "crates/libx/src/mixed.rs": (
        "#[cfg(test)]\nuse crate::quiet::nothing;\n"
        "pub struct Sq;\nimpl crate::traits::Shape for Sq { fn area(&self) -> u32 { 4 } }\n"
        "pub fn after() {}\n"),
    "crates/liby/Cargo.toml": ('[package]\nname = "liby"\nversion = "0.1.0"\n[dependencies]\n'
                               'libx = { path = "../libx" }\nrenamed = { package = "libx", path = "../libx" }\n'),
    "crates/liby/src/lib.rs": "pub mod user;\npub use libx::deep as again;\n",
    "crates/liby/src/user.rs": ("use libx as lx;\npub fn go() { let _t = libx::Thing; lx::deep::f(); renamed::traits::Shape::area; "
                                "let _ = libx::mk!(); libx::not_there(); }\n"),
    "crates/app/Cargo.toml": '[package]\nname = "app"\nversion = "0.1.0"\n[dependencies]\nliby = { path = "../liby" }\n',
    "crates/app/src/main.rs": "fn main() { liby::user::go(); let _ = liby::again::f; }\n",
    ".github/workflows/ci.yml": ("on: [pull_request]\njobs:\n  t:\n    steps:\n"
                                "      - run: cargo build --workspace\n"
                                "      - run: cargo test --workspace\n"
                                "      - run: cargo run -p app --bin app\n"),
}


class RustResolution(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory()
        write(cls.tmp.name, WS)
        cls.raw = extract.extract(cls.tmp.name)
        cls.data = analyze.analyze(cls.raw, {}, {"product_entries": ["bin:app:app"], "application": True})
        cls.nodes = {n["id"]: n for n in cls.data["nodes"]}
        cls.edges = {(a, b) for a, b, _ in cls.data["edges"]}

    @classmethod
    def tearDownClass(cls):
        cls.tmp.cleanup()

    def test_inline_unit_tests_are_counted_and_run_by_ci(self):
        n = self.nodes["libx::island"]
        self.assertEqual((n["unit_tests"], n["ignored_tests"]), (1, 1))
        self.assertEqual(n["unit_wf"], ["ci.yml"])
        self.assertEqual(n["status"], "test_ci")
        self.assertEqual((n["consumer"], n["tested"]), ("none", "ci"))

    def test_no_consumer_and_no_test_stays_orphan(self):
        self.assertEqual(self.nodes["libx::quiet"]["status"], "orphelin")
        self.assertNotIn(("libx::mixed", "libx::quiet"), self.edges)

    def test_island_issue_says_tested_not_untested(self):
        found = issues.build(self.data, {"recent": {}, "days": 30, "last": {}, "cochange": {}, "since": "2026-01-01"}, {"layers": []}, {}, {"issues": []}, self.tmp.name)
        isl = next(i for i in found if i["key"] == "ilot:libx::island")
        from repotopo import i18n
        text = i18n.render(isl["detail"])
        self.assertIn("1 unit test", text)
        self.assertIn("ci.yml", text)
        self.assertEqual(isl["cat"], "unwired_island")
        self.assertNotIn("orphelin:libx::island", {i["key"] for i in found})

    def test_reexports_aliases_renames_macros_and_traits(self):
        info = self.data["edge_info"]
        self.assertIn(("liby::user", "libx::inner"), self.edges)  # libx::Thing -> pub use inner::Thing
        self.assertEqual(info["liby::user>libx::inner"][2], "reexport")
        self.assertIn(("liby::user", "libx::deep"), self.edges)  # use libx as lx; lx::deep
        self.assertIn(("liby::user", "libx::traits"), self.edges)  # Cargo rename `renamed`
        self.assertIn(("liby::user", "libx::macros"), self.edges)  # libx::mk!
        self.assertIn(("libx::mixed", "libx::traits"), self.edges)  # impl crate::traits::Shape
        app = next(t for t in self.data["targets"] if t["id"] == "bin:app:app")
        self.assertIn("libx::deep", app["uses"])  # liby::again -> pub use libx::deep as again
        self.assertEqual(self.data["edge_info"]["bin:app:app>libx::deep"][2], "reexport")

    def test_unresolved_reference_is_reported_not_linked(self):
        unres = self.nodes["liby::user"]["unresolved"]
        self.assertEqual([u["ref"] for u in unres], ["libx::not_there"])
        self.assertEqual(unres[0]["line"], 2)

    def test_cfg_feature_module_is_recorded_and_compiled_axis_partial(self):
        self.assertEqual(self.nodes["libx::gpu"]["cfg"], ['feature = "gpu"'])
        axes = evidence.compute(self.data, [], "0" * 40)
        self.assertEqual(axes["nodes"]["libx::gpu"]["compiled"]["s"], "partial")
        self.assertEqual(axes["nodes"]["libx::deep"]["compiled"]["s"], "proven")

    def test_edge_location_points_to_the_exact_line(self):
        path, line, how = self.data["edge_info"]["liby::user>libx::deep"]
        self.assertEqual((path, line, how), ("crates/liby/src/user.rs", 2, "path"))


class CargoCommands(unittest.TestCase):
    def test_bin_only_test_run_does_not_run_library_tests(self):
        run = rust.parse_cargo("cargo test --locked -p my-core --bin my-bin")
        self.assertEqual((run["packages"], run["lib"], run["targets"]), (["my-core"], False, ["bin:my-bin"]))
        run = rust.parse_cargo("cargo test --locked --workspace")
        self.assertTrue(run["lib"] and run["workspace"])
        self.assertTrue(rust.parse_cargo("cargo test -p a -- --ignored")["ignored_only"])
        self.assertTrue(rust.parse_cargo("cargo test -p a --no-run")["no_run"])
        self.assertEqual(rust.parse_cargo("cargo test -p a anf_sparse -- --nocapture")["filter"], "anf_sparse")
        self.assertEqual(rust.parse_cargo("cargo build --features gpu,simd -p a")["features"], ["gpu", "simd"])

    def test_split_tests_keeps_lines(self):
        text = "fn a() {}\n#[cfg(test)]\nmod t {\n  fn b() {}\n}\nfn c() {}\n"
        prod, test = rust_resolve.split_tests(text)
        self.assertEqual(len(prod), len(text))
        self.assertIn("fn c()", prod)
        self.assertNotIn("fn b()", prod)
        self.assertIn("fn b()", test)
        self.assertNotIn("#[cfg(all(not(test)))]", "")
        self.assertFalse(rust_resolve.is_test_cfg("not(test)"))
        self.assertFalse(rust_resolve.is_test_cfg("any(test, feature = \"x\")"))
        self.assertTrue(rust_resolve.is_test_cfg("all(test, feature = \"x\")"))


def _receipt(d, name, **kw):
    rec = {"schema": evidence.SCHEMA, "repo": "acme/demo", "kind": "trace", "sha": "a" * 40}
    rec.update(kw)
    with open(os.path.join(d, name), "w") as handle:
        json.dump(rec, handle)


class Receipts(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        write(self.tmp.name, WS)
        self.data = analyze.analyze(extract.extract(self.tmp.name), {}, {"product_entries": ["bin:app:app"]})
        self.rdir = os.path.join(self.tmp.name, "receipts")
        os.makedirs(self.rdir)

    def tearDown(self):
        self.tmp.cleanup()

    def test_axes_need_receipts_for_this_sha(self):
        _receipt(self.rdir, "cur.json", entry="bin:app:app", source={"url": "https://example.invalid/run/1"},
                 counters={"libx::deep": 12, "liby::user>libx::deep": 5, "libx::inner": 0},
                 decision={"libx::deep": {"share": 0.25, "metric": "answers"}},
                 ablation=[{"target": "libx::deep", "metric": "bpb", "with": 3.5, "without": 3.6, "better": "lower",
                            "n": 3, "significant": True},
                           {"target": "libx::inner", "metric": "bpb", "with": 3.6, "without": 3.5, "better": "lower", "n": 3}])
        _receipt(self.rdir, "old.json", sha="b" * 40, counters={"libx::traits": 3})
        _receipt(self.rdir, "other.json", repo_id=999, counters={"libx::macros": 1})
        with open(os.path.join(self.rdir, "broken.json"), "w") as handle:
            handle.write("{")
        recs, rejected = evidence.load_receipts([self.rdir], "acme/demo", 123, "a" * 40)
        self.assertEqual(sorted(r["why"] for r in rejected), ["json", "repo_id"])
        ax = evidence.compute(self.data, recs, "a" * 40)
        deep = ax["nodes"]["libx::deep"]
        self.assertEqual((deep["observed"]["s"], deep["decision"]["s"], deep["efficacy"]["s"]), ("proven", "proven", "proven"))
        self.assertEqual(deep["observed"]["ref"]["source"]["url"], "https://example.invalid/run/1")
        self.assertEqual(ax["edges"]["liby::user>libx::deep"]["observed"]["s"], "proven")
        self.assertEqual(ax["nodes"]["libx::inner"]["observed"]["s"], "absent")
        self.assertEqual(ax["nodes"]["libx::inner"]["efficacy"]["s"], "failed")
        self.assertEqual(ax["nodes"]["libx::traits"]["observed"]["s"], "stale")

    def test_green_ci_alone_never_proves_efficacy(self):
        ax = evidence.compute(self.data, [], "a" * 40)
        n = ax["nodes"]["libx::island"]
        self.assertEqual(n["tested"]["s"], "proven")
        self.assertNotIn("efficacy", n)  # unknown (default, filled in by readers)
        self.assertEqual(mcp.full_axes(n)["efficacy"]["s"], "unknown")

    def test_freshness_follows_the_computed_revision(self):
        _receipt(self.rdir, "head.json", counters={"libx::deep": 4})
        recs, _ = evidence.load_receipts([self.rdir], "acme/demo", None, "a" * 40)
        self.assertTrue(recs[0]["current"])
        base = evidence.compute(self.data, recs, "b" * 40)  # same list, base revision
        head = evidence.compute(self.data, recs, "a" * 40)
        self.assertEqual(base["nodes"]["libx::deep"]["observed"]["s"], "stale")
        self.assertFalse(base["receipts"][0]["current"])
        self.assertEqual(head["nodes"]["libx::deep"]["observed"]["s"], "proven")
        ch = [c for c in evidence.changes(base, head) if c["id"] == "libx::deep" and c["axis"] == "observed"]
        self.assertEqual((ch[0]["from"], ch[0]["to"]), ("stale", "proven"))

    def test_changes_include_implicit_unknown(self):
        base = {"nodes": {"m": {"declared": {"s": "proven"}}}, "edges": {}}
        head = {"nodes": {"m": {"declared": {"s": "proven"}, "observed": {"s": "proven"}}}, "edges": {}}
        self.assertEqual(evidence.changes(base, head),
                         [{"id": "m", "kind": "node", "axis": "observed", "from": "unknown", "to": "proven"}])
        self.assertEqual(evidence.changes(head, base)[0]["to"], "unknown")

    def test_cargo_log_receipt(self):
        log = ("2026-12-26T10:34:33.0429240Z \x1b[1m\x1b[32m     Running\x1b[0m unittests src/lib.rs "
               "(target/debug/deps/libx-0123abcd4567ef89)\n"
               "2026-12-26T10:34:34.1Z test island::tests::works ... ok\ntest island::tests::slow ... ignored\n"
               "     Running unittests src/lib.rs (target/debug/deps/libx-0123abcd4567ef89)\n"
               "test island::tests::works ... ok\n"
               "     Running tests/it.rs (target/debug/deps/it-0011223344556677)\ntest it_works ... FAILED\n")
        rec = evidence.receipt_from_cargo_log(log, "acme/demo", "a" * 40, idents={"libx": "libx"})
        self.assertEqual([(t["crate"], t["name"], t["status"]) for t in rec["tests"]][:2],
                         [("libx", "island::tests::works", "passed"), ("libx", "island::tests::slow", "ignored")])
        ax = evidence.compute(self.data, [dict(rec, id="r1", file="x", current=True)], "a" * 40)
        self.assertEqual(ax["nodes"]["libx::island"]["tested"]["s"], "proven")
        self.assertEqual(ax["nodes"]["libx::island"]["tested"]["why"], {"k": "ev.tested.receipt", "p": {"n": 1}})
        with self.assertRaises(ValueError):
            evidence.receipt_from_cargo_log(log, "acme/demo", "abc")


class Provenance(unittest.TestCase):
    def setUp(self):
        self.home = tempfile.TemporaryDirectory()
        self.env = mock.patch.dict(os.environ, {"REPOTOPO_HOME": self.home.name})
        self.env.start()

    def tearDown(self):
        self.env.stop()
        self.home.cleanup()

    def test_cache_key_covers_tool_profile_and_repo_id(self):
        tool = store.tool_identity()
        a = store.cache_key(1, "a" * 40, tool, "p1", {"weeks": 0})
        self.assertNotEqual(a, store.cache_key(2, "a" * 40, tool, "p1", {"weeks": 0}))
        self.assertNotEqual(a, store.cache_key(1, "a" * 40, tool, "p2", {"weeks": 0}))
        self.assertNotEqual(a, store.cache_key(1, "a" * 40, dict(tool, digest="x"), "p1", {"weeks": 0}))

    def test_recreated_repository_never_gets_its_predecessor_report(self):
        sha = "c" * 40
        params = {"weeks": 0, "base": None}
        old = {"id": 111}
        key = store.cache_key(111, sha, store.tool_identity(), None, params)
        out = engine.report_dir("acme/demo", sha, key, 111)
        report = {"provenance": {"key": key, "repo_id": 111, "sha": sha}, "prompt": "p", "repo": "acme/demo",
                  "head": {"sha": sha, "short": "ccccccc", "date": "2026-12-26", "subject": "s"}}
        with mock.patch.object(engine.render, "markdown", return_value="md"), \
                mock.patch.object(engine.render, "html", return_value="<html>"):
            engine.write_outputs(report, out)
        self.assertEqual(engine.cached("acme/demo", old, sha, None, params)[0], out)
        self.assertIsNone(engine.cached("acme/demo", {"id": 222}, sha, None, params)[0])  # same name, new repo
        self.assertIsNone(engine.cached("acme/demo", None, sha, None, params)[0])  # id unknown: no reuse
        mode = stat.S_IMODE(os.stat(os.path.join(out, "report.json")).st_mode)
        self.assertEqual(mode, 0o600)
        self.assertEqual(stat.S_IMODE(os.stat(out).st_mode), 0o700)
        self.assertFalse([f for f in os.listdir(os.path.dirname(out)) if f.startswith(".tmp-")])

    def test_atomic_write_and_lock(self):
        path = os.path.join(self.home.name, "x", "f.json")
        store.write_atomic(path, "{}")
        with open(path) as handle:
            self.assertEqual(handle.read(), "{}")
        hits = []

        def worker(i):
            with store.file_lock(os.path.join(self.home.name, "x", ".l")):
                hits.append(("in", i))
                hits.append(("out", i))
        threads = [threading.Thread(target=worker, args=(i,)) for i in range(4)]
        for t in threads:
            t.start()
        for t in threads:
            t.join()
        self.assertEqual([h[0] for h in hits], ["in", "out"] * 4)

    def test_report_provenance_has_full_shas_and_digests(self):
        with tempfile.TemporaryDirectory() as root:
            git(root, "init", "-q")
            write(root, WS)
            git(root, "add", "-A")
            git(root, "commit", "-qm", "one")
            with mock.patch.dict(os.environ, {"REPOTOPO_PROFILES": os.path.join(root, "none")}):
                report = engine.analyze_gitdir(root, "acme/demo", "HEAD", weeks=0, identity={"id": 42, "node_id": "R_x"})
        prov = report["provenance"]
        self.assertEqual(len(prov["sha"]), 40)
        self.assertEqual((prov["repo_id"], prov["graph_version"]), (42, store.GRAPH_VERSION))
        self.assertEqual(len(prov["tool"]["digest"]), 64)
        self.assertEqual(len(prov["key"]), 64)
        self.assertIn("axes", report)


class PathsAndMcp(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.home = tempfile.TemporaryDirectory()
        cls.env = mock.patch.dict(os.environ, {"REPOTOPO_HOME": cls.home.name})
        cls.env.start()
        cls.root = tempfile.TemporaryDirectory()
        root = cls.root.name
        git(root, "init", "-q")
        write(root, WS)
        git(root, "add", "-A")
        git(root, "commit", "-qm", "base")
        write(root, {"crates/libx/src/quiet.rs": "pub fn nothing() { crate::deep::f(); }\n"})
        git(root, "add", "-A")
        git(root, "commit", "-qm", "head")
        with mock.patch.dict(os.environ, {"REPOTOPO_PROFILES": os.path.join(root, "none")}):
            cls.report = engine.analyze_gitdir(root, "acme/demo", "HEAD", weeks=0, identity={"id": 7})
        prov = cls.report["provenance"]
        out = engine.report_dir("acme/demo", cls.report["head"]["sha"], prov["key"], 7)
        engine.write_outputs(cls.report, out)
        cls.rid = engine.record(cls.report, out)["id"]

    @classmethod
    def tearDownClass(cls):
        cls.env.stop()
        cls.home.cleanup()
        cls.root.cleanup()

    def test_paths_with_hops_and_breaks(self):
        res = paths.find(self.report, "bin:app:app", "libx::deep", axis="compiled")
        self.assertEqual(res["paths"][0]["nodes"], ["bin:app:app", "libx::deep"])  # via liby::again re-export
        res = paths.find(self.report, "bin:app:app", "libx::traits", axis="observed")
        p = res["paths"][0]
        self.assertEqual(p["nodes"], ["bin:app:app", "liby::user", "libx::traits"])
        self.assertEqual(p["break"], 0)  # no receipt: observed is unknown from the first hop
        self.assertEqual(p["hops"][1]["path"], "crates/liby/src/user.rs")

    def test_diff_has_added_edge(self):
        self.assertIn(["libx::quiet", "libx::deep"], self.report["diff"]["edges_added"])

    def test_typed_tools(self):
        tools = {t["name"]: t for t in mcp.TOOLS}
        for name in ("get_paths", "list_anomalies", "diff_revisions", "get_subsystem_prompt", "get_evidence"):
            self.assertIn("outputSchema", tools[name])
        _, st = mcp.call("get_paths", {"report": self.rid, "from": "app", "to": "libx::traits", "axis": "tested"})
        self.assertEqual(st["paths"][0]["nodes"][-1], "libx::traits")
        _, st = mcp.call("list_anomalies", {"report": self.rid, "subsystem": "libx"})
        self.assertTrue(st["anomalies"] and all("impact" in a and "axes" in a for a in st["anomalies"]))
        self.assertEqual(st["sha"], self.report["head"]["sha"])
        _, st = mcp.call("diff_revisions", {"report": self.rid})
        self.assertIn(["libx::quiet", "libx::deep"], st["edges_added"])
        text, st = mcp.call("get_subsystem_prompt", {"report": self.rid, "subsystem": "libx", "lang": "ja"})
        self.assertIn("libx", text)
        _, st = mcp.call("get_evidence", {"report": self.rid, "id": "island"})
        self.assertEqual(st["axes"]["tested"]["s"], "proven")
        self.assertEqual(set(st["axes"]), set(evidence.AXES))

    def test_cache_lookup_matches_the_stored_key_with_an_automatic_base(self):
        prov = self.report["provenance"]
        self.assertIsNone(prov["params"]["base"])
        self.assertEqual(len(prov["base_sha"]), 40)  # the parent commit was compared
        out, _ = engine.cached("acme/demo", {"id": 7}, self.report["head"]["sha"], engine.profile_dir("acme/demo"),
                               {"weeks": 0, "base": None})
        self.assertIsNotNone(out)

    def test_diff_revisions_with_explicit_revisions_needs_no_report(self):
        with mock.patch.object(engine, "compare", return_value=(self.report, "/x")) as cmp, \
                mock.patch.object(mcp, "_latest", side_effect=AssertionError("not used")):
            _, st = mcp.call("diff_revisions", {"base": "acme/demo@a", "head": "acme/demo@b"})
        cmp.assert_called_once()
        self.assertIn(["libx::quiet", "libx::deep"], st["edges_added"])

    def test_reports_are_found_by_id_not_name(self):
        with mock.patch.object(fetch, "repo_identity", return_value={"id": 8}):
            with self.assertRaises(LookupError):
                mcp._latest("acme/demo")  # same name, other repository id
        with mock.patch.object(fetch, "repo_identity", return_value={"id": 7}):
            self.assertEqual(mcp._latest("acme/demo")["provenance"]["repo_id"], 7)
        with mock.patch.object(fetch, "repo_identity", return_value=None):
            with self.assertRaises(LookupError):
                mcp._latest("acme/demo")

    def test_impact_ranks_defects_above_size_advice(self):
        found = self.report["issues"]
        self.assertTrue(all("impact" in i and i["impact_why"][0][0] == "severity" for i in found))
        imp = [i["impact"] for i in found if not i.get("accepted")]
        self.assertEqual(imp, sorted(imp, reverse=True))
        self.assertTrue(subsystem.members(self.report, "libx"))


class JobQueue(unittest.TestCase):
    def test_queue_is_bounded_deduplicated_and_cancellable(self):
        started = threading.Event()
        release = threading.Event()

        def slow(spec, weeks=8, progress=None, reuse=True):
            started.set()
            release.wait(5)
            progress("step")
            return {}, {"id": "x"}
        with mock.patch.object(server, "MAX_PENDING", 2), mock.patch.object(engine, "analyze_repo", side_effect=slow), \
                mock.patch.dict(server.JOBS, clear=True):
            a = server._job("analyze", {"repo": "a/b", "weeks": 0, "force": False})
            self.assertIs(server._job("analyze", {"repo": "a/b", "weeks": 0, "force": False}), a)
            server._job("analyze", {"repo": "a/c", "weeks": 0, "force": False})
            with self.assertRaises(server.QueueFull):
                server._job("analyze", {"repo": "a/d", "weeks": 0, "force": False})
            started.wait(5)
            self.assertTrue(server.cancel(a["id"]))
            release.set()
            for _ in range(100):
                if a["state"] == "cancelled":
                    break
                threading.Event().wait(0.05)
            self.assertEqual(a["state"], "cancelled")


class ServeTwice(unittest.TestCase):
    def test_second_start_reuses_the_running_window_or_picks_a_free_port(self):
        import http.server as hs
        import socket
        first = hs.ThreadingHTTPServer(("127.0.0.1", 0), server.Handler)
        port = first.server_address[1]
        t = threading.Thread(target=first.serve_forever, daemon=True)
        t.start()
        try:
            with mock.patch("webbrowser.open") as wb:
                server.serve(port, open_browser=True)  # returns at once: already running
            wb.assert_called_once_with(f"http://127.0.0.1:{port}/")
        finally:
            first.shutdown()
            first.server_close()
        busy = socket.socket()
        busy.bind(("127.0.0.1", 0))
        busy.listen()
        try:
            started = {}
            real = hs.ThreadingHTTPServer.serve_forever

            def stop_now(self, *a, **kw):
                started["port"] = self.server_address[1]
                raise KeyboardInterrupt
            with mock.patch.object(hs.ThreadingHTTPServer, "serve_forever", stop_now):
                server.serve(busy.getsockname()[1])
            self.assertNotEqual(started["port"], busy.getsockname()[1])
            self.assertIs(hs.ThreadingHTTPServer.serve_forever, real)
        finally:
            busy.close()


class Packaging(unittest.TestCase):
    ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))

    def test_package_data_covers_every_runtime_file(self):
        import fnmatch
        import tomllib
        with open(os.path.join(self.ROOT, "pyproject.toml"), "rb") as handle:
            meta = tomllib.load(handle)
        patterns = meta["tool"]["setuptools"]["package-data"]["repotopo"]
        pkg = os.path.join(self.ROOT, "repotopo")
        for root, dirs, files in os.walk(pkg):
            dirs[:] = [d for d in dirs if d != "__pycache__"]
            for fname in files:
                rel = os.path.relpath(os.path.join(root, fname), pkg).replace(os.sep, "/")
                if not fname.endswith((".py", ".pyc")):
                    self.assertTrue(any(fnmatch.fnmatch(rel, p) for p in patterns), rel)
        self.assertEqual(meta["project"]["scripts"]["repotopo"], "repotopo.cli:main")
        self.assertEqual(meta["project"]["dependencies"], [])

    def test_tool_commit_with_spaces_in_path_and_foreign_repo(self):
        root = os.path.join(tempfile.gettempdir(), "repo space")
        sha = "d" * 40
        cases = [(root, sha), (os.path.join(tempfile.gettempdir(), "other"), None)]
        for top, expect in cases:
            def run(cmd, **kw):
                out = f"{top}\n{sha}\n" if "rev-parse" in cmd else ""
                return subprocess.CompletedProcess(cmd, 0, stdout=out, stderr="")
            with mock.patch.object(store, "PKG", os.path.join(root, "repotopo")), \
                    mock.patch.object(store, "_TOOL", None), mock.patch.object(store, "_digest_tree", return_value="x"), \
                    mock.patch.object(store.subprocess, "run", side_effect=run):
                self.assertEqual(store.tool_identity()["git"], expect)

    def test_version_flag(self):
        from repotopo import __version__, cli
        with mock.patch("sys.stdout") as out, self.assertRaises(SystemExit) as ex:
            cli.main(["--version"])
        self.assertEqual(ex.exception.code, 0)
        self.assertIn(__version__, "".join(c.args[0] for c in out.write.call_args_list))


if __name__ == "__main__":
    unittest.main()
