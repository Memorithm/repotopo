"""repotopo tests (standard library only).

    python3 -m unittest discover -s tests -v
"""

import collections
import gzip
import hashlib
import io
import json
import os
import subprocess
import sys
import tarfile
import tempfile
import time
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from repotopo import analyze, cargo_lite, i18n, engine, extract, fetch, history, issues, mcp, overlays, rust, server  # noqa: E402


def write(root, files):
    for rel, text in files.items():
        path = os.path.join(root, rel)
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "w", encoding="utf-8") as handle:
            handle.write(text)


def git(root, *args):
    env = dict(os.environ, GIT_AUTHOR_NAME="t", GIT_AUTHOR_EMAIL="t@example.invalid", GIT_COMMITTER_NAME="t",
               GIT_COMMITTER_EMAIL="t@example.invalid")
    return subprocess.check_output(["git", *args], cwd=root, env=env, text=True, stderr=subprocess.DEVNULL)


RUST_WS = {
    "Cargo.toml": '[workspace]\nmembers = ["crates/*"]\n',
    "crates/app/Cargo.toml": '[package]\nname = "app"\nversion = "0.1.0"\n[dependencies]\nlibx = { path = "../libx" }\n',
    "crates/app/src/main.rs": "fn main() { libx::used::run(); }\n",
    "crates/libx/Cargo.toml": '[package]\nname = "libx"\nversion = "0.1.0"\n',
    "crates/libx/src/lib.rs": "pub mod used;\nmod hidden;\nmod lost;\nmod compat;\npub use compat::*;\n#[cfg(test)]\nmod tests;\n",
    "crates/libx/src/lost.rs": "pub fn gone() {}\n",
    "crates/libx/src/used.rs": "// crate::hidden::nothing est un commentaire\npub fn run() { let _s = \"crate::hidden::x\"; }\n",
    "crates/libx/src/hidden.rs": "pub fn dead() {}\n",
    "crates/libx/src/compat.rs": "pub use crate::used::run;\n",
    "crates/libx/src/tests.rs": "use crate::hidden::dead;\n",
    ".github/workflows/ci.yml": "on: [push]\njobs:\n  t:\n    steps:\n      - run: cargo run -p app --bin app\n      - run: cargo test -p libx nothing_matches_this\n",
}


class CargoLite(unittest.TestCase):
    def test_workspace_globs_auto_targets_and_renamed_deps(self):
        with tempfile.TemporaryDirectory() as root:
            write(root, RUST_WS)
            write(root, {"crates/app/Cargo.toml": RUST_WS["crates/app/Cargo.toml"] + 'aliased = { package = "libx", path = "../libx" }\n',
                         "crates/app/src/bin/tool.rs": "fn main() {}\n", "crates/app/tests/it.rs": "#[test] fn t() {}\n"})
            meta = cargo_lite.metadata(root)
            names = {p["name"]: p for p in meta["packages"]}
            self.assertEqual(set(names), {"app", "libx"})
            kinds = {(t["kind"][0], t["name"]) for t in names["app"]["targets"]}
            self.assertEqual(kinds, {("bin", "app"), ("bin", "tool"), ("test", "it")})
            self.assertEqual([d["name"] for d in names["app"]["dependencies"]].count("libx"), 2)


class RustStatic(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        write(self.tmp.name, RUST_WS)
        self.raw = extract.extract(self.tmp.name)
        self.data = analyze.analyze(self.raw, {}, {"product_entries": []})
        self.nodes = {n["id"]: n for n in self.data["nodes"]}

    def tearDown(self):
        self.tmp.cleanup()

    def test_cfg_test_module_is_not_library_code(self):
        self.assertNotIn("libx::tests", self.nodes)

    def test_comments_and_strings_do_not_create_edges(self):
        self.assertNotIn(["libx::used", "libx::hidden", 1], [list(e) for e in self.data["edges"]])
        self.assertEqual(self.nodes["libx::lost"]["status"], "orphelin")
        # Used only by the crate's `#[cfg(test)] mod tests`: tested, not orphan, no product consumer.
        self.assertEqual(self.nodes["libx::hidden"]["status"], "test_seul")
        self.assertEqual(self.nodes["libx::hidden"]["in_unit"], ["libx::(tests)"])
        self.assertEqual(self.nodes["libx::hidden"]["consumer"], "none")

    def test_reexported_module_is_public_api_and_facade(self):
        self.assertTrue(self.nodes["libx::compat"]["facade"])
        self.assertNotEqual(self.nodes["libx::compat"]["status"], "orphelin")

    def test_launched_bin_reaches_module(self):
        self.assertEqual(self.nodes["libx::used"]["status"], "workflow")

    def test_empty_test_filter_is_critical(self):
        self.assertEqual(self.data["empty_filters"][0]["filter"], "nothing_matches_this")

    def test_application_profile_turns_off_public_api_rule(self):
        write(self.tmp.name, {"crates/libx/src/extra.rs": "pub fn x() {}\n",
                              "crates/libx/src/lib.rs": RUST_WS["crates/libx/src/lib.rs"] + "pub mod extra;\n"})
        raw = extract.extract(self.tmp.name)
        lib = {n["id"]: n["status"] for n in analyze.analyze(raw, {}, {})["nodes"]}
        app = {n["id"]: n["status"] for n in analyze.analyze(raw, {}, {"application": True})["nodes"]}
        self.assertEqual(lib["libx::extra"], "api")
        self.assertEqual(app["libx::extra"], "orphelin")

    def test_facade_is_info_not_orphan(self):
        write(self.tmp.name, {"crates/libx/src/lib.rs": "pub mod used;\npub mod shim;\n",
                              "crates/libx/src/shim.rs": "pub use crate::used::run;\n"})
        raw = extract.extract(self.tmp.name)
        data = analyze.analyze(raw, {}, {"application": True})
        act = history.activity([], analyze.file_to_node(data), analyze.node_of)
        found = issues.build(data, act, {"layers": [], "families": []}, {}, {}, self.tmp.name)
        cats = {i["key"]: i["severity"] for i in found}
        self.assertEqual(cats.get("facade:libx::shim"), "info")
        self.assertNotIn("orphelin:libx::shim", cats)

    def test_binary_owns_only_its_declared_modules(self):
        with tempfile.TemporaryDirectory() as root:
            write(root, {
                "Cargo.toml": '[package]\nname = "demo"\nversion = "0.1.0"\n',
                "src/main.rs": "mod cli;\nfn main() { cli::go(); }\n",
                "src/cli.rs": "pub fn go() {}\n",
                "src/lib.rs": "pub mod a;\npub mod b;\n",
                "src/a.rs": "pub fn x() { crate::b::run(); }\n",
                "src/b.rs": "pub fn run() {}\n",
                "src/bin/other.rs": "fn main() { demo::a::x(); }\n",
            })
            raw = extract.extract(root)
            main = next(t for t in raw["targets"] if t["name"] == "demo")
            self.assertEqual(sorted(main["files"]), ["src/cli.rs", "src/main.rs"])
            self.assertEqual(main["uses"], {})
            st = {n["id"]: n["status"] for n in analyze.analyze(raw, {}, {"application": True})["nodes"]}
            self.assertEqual(st["demo::a"], "bin_hors_ci")

    def test_nested_use_trees(self):
        self.assertEqual(set(rust.refs("use crate::{a, b::{c, d}, e::f};\nuse crate::g::h;", r"crate")), {"a", "b", "e", "g"})


class Polyglot(unittest.TestCase):
    def test_python_relative_imports_main_and_tests(self):
        with tempfile.TemporaryDirectory() as root:
            write(root, {
                "pkg/__init__.py": "from .api import hello\n",
                "pkg/api.py": "from . import core\n\ndef hello():\n    return core.x()\n",
                "pkg/core.py": "def x():\n    return 1\n",
                "pkg/dead.py": "def unused():\n    pass\n",
                "pkg/__main__.py": "from pkg.api import hello\nif __name__ == '__main__':\n    hello()\n",
                "tests/test_api.py": "from pkg.core import x\n",
                ".github/workflows/ci.yml": "jobs:\n  t:\n    steps:\n      - run: python -m pkg\n      - run: pytest\n",
            })
            raw = extract.extract(root)
            data = analyze.analyze(raw, {}, {"application": True})
            st = {n["id"]: n["status"] for n in data["nodes"]}
            self.assertEqual(st["pkg::api"], "workflow")
            self.assertEqual(st["pkg::core"], "workflow")
            self.assertEqual(st["pkg::dead"], "orphelin")
            self.assertIn(["pkg::api", "pkg::core", 1], [list(e) for e in data["edges"]])
            self.assertTrue(any(n["id"] == "pkg::api" and n["reexp"] for n in data["nodes"]))

    def test_python_package_at_repository_root(self):
        with tempfile.TemporaryDirectory() as root:
            write(root, {"__init__.py": "from .a import f\n", "a.py": "from . import b\n\ndef f():\n    return b.g()\n",
                         "b.py": "def g():\n    return 1\n", "sub/__init__.py": "", "sub/c.py": "def h():\n    pass\n"})
            data = analyze.analyze(extract.extract(root), {}, {"application": True})
            ids = {n["id"] for n in data["nodes"]}
            self.assertEqual(ids, {"root::a", "root::b", "root::sub"})
            self.assertIn(["root::a", "root::b", 1], [list(e) for e in data["edges"]])

    def test_javascript_and_go(self):
        with tempfile.TemporaryDirectory() as root:
            write(root, {
                "package.json": json.dumps({"name": "web", "bin": {"webcli": "src/cli.js"}}),
                "src/cli.js": "import { a } from './util/a.js';\n",
                "src/util/a.js": "export function a() {}\n",
                "src/lonely.ts": "export const z = 1;\n",
                "go.mod": "module example.com/m\n",
                "cmd/tool/main.go": 'package main\nimport "example.com/m/internal/lib"\nfunc main() { lib.Do() }\n',
                "internal/lib/lib.go": "package lib\nfunc Do() {}\n",
                "unused/u.go": "package unused\nfunc U() {}\n",
            })
            raw = extract.extract(root)
            data = analyze.analyze(raw, {}, {"application": True})
            st = {n["id"]: n["status"] for n in data["nodes"]}
            self.assertEqual(st["web::util"], "bin_hors_ci")
            self.assertEqual(st["web::lonely"], "orphelin")
            self.assertEqual(st["example.com/m::internal/lib"], "bin_hors_ci")
            self.assertEqual(st["example.com/m::unused"], "orphelin")


class Archives(unittest.TestCase):
    def _tar(self, members):
        buf = io.BytesIO()
        with tarfile.open(fileobj=buf, mode="w") as tar:
            for name, data, kind in members:
                info = tarfile.TarInfo(name)
                if kind == "sym":
                    info.type, info.linkname = tarfile.SYMTYPE, "/etc/passwd"
                    tar.addfile(info)
                else:
                    info.size = len(data)
                    tar.addfile(info, io.BytesIO(data))
        buf.seek(0)
        return buf

    def test_refuses_traversal(self):
        with tempfile.TemporaryDirectory() as d:
            with self.assertRaises(history.UnsafeArchive):
                history.safe_extract(self._tar([("../evil", b"x", "f")]), d)
            with self.assertRaises(history.UnsafeArchive):
                history.safe_extract(self._tar([("/abs", b"x", "f")]), d)

    def test_skips_symlinks_and_bounds_size_and_count(self):
        with tempfile.TemporaryDirectory() as d:
            history.safe_extract(self._tar([("ok.txt", b"hi", "f"), ("link", b"", "sym")]), d)
            self.assertTrue(os.path.exists(os.path.join(d, "ok.txt")))
            self.assertFalse(os.path.lexists(os.path.join(d, "link")))
        with tempfile.TemporaryDirectory() as d:
            with self.assertRaises(history.UnsafeArchive):
                history.safe_extract(self._tar([("a", b"x" * 100, "f")]), d, max_bytes=10)
        with tempfile.TemporaryDirectory() as d:
            with self.assertRaises(history.UnsafeArchive):
                history.safe_extract(self._tar([(f"f{i}", b"", "f") for i in range(5)]), d, max_members=3)

    def test_checkout_cleans_up_and_rejects_option_revisions(self):
        with tempfile.TemporaryDirectory() as root:
            with self.assertRaises(ValueError):
                history.resolve(root, "--output=/tmp/x")


class TwoCommits(unittest.TestCase):
    def test_exact_revision_diff(self):
        with tempfile.TemporaryDirectory() as root:
            git(root, "init", "-q")
            write(root, RUST_WS)
            git(root, "add", "-A")
            git(root, "commit", "-qm", "base")
            base = git(root, "rev-parse", "HEAD").strip()
            write(root, {"crates/libx/src/lib.rs": RUST_WS["crates/libx/src/lib.rs"] + "mod newdead;\n",
                         "crates/libx/src/newdead.rs": "pub fn nd() {}\n"})
            git(root, "add", "-A")
            git(root, "commit", "-qm", "head (#7)")
            # A dirty working copy must not count: only the exact revision is read.
            write(root, {"crates/libx/src/uncommitted.rs": "pub fn u() {}\n"})
            os.environ["REPOTOPO_PROFILES"] = os.path.join(root, "no-profiles")
            report = engine.analyze_gitdir(root, "acme/demo", "HEAD", weeks=0)
            self.assertEqual(report["head"]["pr"], 7)
            self.assertEqual(report["diff"]["base"]["sha"], base)
            self.assertEqual([i["key"] for i in report["diff"]["new"]], ["orphelin:libx::newdead"])
            self.assertNotIn("libx::uncommitted", {n["id"] for n in report["graph"]["nodes"]})
            self.assertFalse([d for d in os.listdir(tempfile.gettempdir()) if d.startswith("repotopo-rev-")
                              and time.time() - os.path.getmtime(os.path.join(tempfile.gettempdir(), d)) < 5])


class StableIds(unittest.TestCase):
    def test_unnamed_js_and_root_go_main_keep_ids_across_revisions(self):
        with tempfile.TemporaryDirectory() as root:
            git(root, "init", "-q")
            write(root, {"package.json": "{}", "src/a.js": "export function a() {}\n",
                         "go.mod": "module example.com/m\n", "main.go": "package main\nfunc main() {}\n"})
            git(root, "add", "-A")
            git(root, "commit", "-qm", "base")
            write(root, {"README.md": "doc\n"})
            git(root, "add", "-A")
            git(root, "commit", "-qm", "doc seulement")
            os.environ["REPOTOPO_PROFILES"] = os.path.join(root, "no-profiles")
            report = engine.analyze_gitdir(root, "acme/demo", "HEAD", weeks=0)
            d = report["diff"]
            self.assertEqual((d["modules_added"], d["modules_removed"], d["targets_added"], d["targets_removed"], d["new"]),
                             ([], [], [], [], []))
            self.assertIn("js:root::a", {n["id"] for n in report["graph"]["nodes"]})


class GoRootMain(unittest.TestCase):
    def test_root_main_is_distinct_from_cmd_root(self):
        with tempfile.TemporaryDirectory() as root:
            write(root, {
                "go.mod": "module example.com/m\n",
                "main.go": 'package main\nimport "example.com/m/onlyroot"\nfunc main() { onlyroot.X() }\n',
                "onlyroot/o.go": "package onlyroot\nfunc X() {}\n",
                "cmd/root/main.go": "package main\nfunc main() {}\n",
                ".github/workflows/ci.yml": "jobs:\n  t:\n    steps:\n      - run: go run ./cmd/root\n",
            })
            data = analyze.analyze(extract.extract(root), {}, {"application": True})
            tg = {t["id"]: t["status"] for t in data["targets"]}
            self.assertEqual(tg["bin:example.com/m:root"], "workflow")
            self.assertEqual(tg["bin:example.com/m:(racine)"], "jamais_lance")
            st = {n["id"]: n["status"] for n in data["nodes"]}
            self.assertEqual(st["example.com/m::onlyroot"], "bin_hors_ci")


class Snapshots(unittest.TestCase):
    def test_stale_and_missing_sources_are_reported(self):
        with tempfile.TemporaryDirectory() as root, tempfile.TemporaryDirectory() as prof:
            write(root, {"src/a.py": "x = 1\n"})
            digest = hashlib.sha256(b"x = 0\n").hexdigest()
            os.makedirs(os.path.join(prof, "snapshots"))
            with gzip.open(os.path.join(prof, "snapshots", "s.json.gz"), "wt", encoding="utf-8") as handle:
                json.dump({"title": "t", "provenance": {"sources": {"src/a.py": digest, "src/gone.py": digest}}}, handle)
            ov = overlays.load(root, prof, {"nodes": [], "targets": []})
            self.assertEqual(sorted(ov["snapshots"][0]["changed_sources"]), ["src/a.py", "src/gone.py"])
            self.assertEqual(ov["issues"][0]["cat"], "stale_snapshot")


class Specs(unittest.TestCase):
    def test_parse_spec(self):
        self.assertEqual(fetch.parse_spec("acme/demo"), ("acme", "demo", None))
        self.assertEqual(fetch.parse_spec("https://github.com/acme/demo.git"), ("acme", "demo", None))
        self.assertEqual(fetch.parse_spec("https://github.com/acme/demo/tree/feat/x"), ("acme", "demo", "feat/x"))
        self.assertEqual(fetch.parse_spec("acme/demo@pull/12/head"), ("acme", "demo", "pull/12/head"))
        for bad in ("acme", "../x/y", "acme/demo@--upload-pack=x", "acme/demo@a..b", "https://evil.com/a/b", "a b/c"):
            with self.assertRaises(fetch.FetchError):
                fetch.parse_spec(bad)

    def test_token_is_not_in_argv_or_url(self):
        env = fetch._env("secret-token")
        self.assertNotIn("secret-token", json.dumps(env))
        self.assertIn("AUTHORIZATION: basic", json.dumps(env))


class Smoke(unittest.TestCase):
    def test_help_only_when_supported(self):
        t = {"crate": "c", "kind": "bin", "name": "probe", "path": "src/bin/probe.rs", "flags": ["--uniform", "--q4"]}
        self.assertNotIn("--help`", i18n.render(issues.smoke_command(t, {"lang": "rust", "ext": []})))
        self.assertIn("--help", issues.smoke_command(t, {"lang": "rust", "ext": ["clap"]}))

    def test_links_are_hypotheses(self):
        data = {"nodes": [{"id": "c::m", "name": "m", "crate": "c", "status": "orphelin", "path": "m.rs", "items": ["fn go"]}],
                "targets": [{"id": "bin:c:m_tool", "kind": "bin", "name": "m_tool", "crate": "c", "status": "workflow", "uses": [], "path": "b.rs"}],
                "edges": [], "crates": [{"id": "c", "lang": "rust"}]}
        act = {"cochange": collections.Counter({("bin:c:m_tool", "c::m"): 2})}
        links = issues.Linker(data, act).suggest("c::m")
        self.assertTrue(links and links[0]["hypothesis"])


class I18n(unittest.TestCase):
    TOKEN = __import__("re").compile(r"\{(\w+)")

    def test_catalogs_have_the_same_keys_and_placeholders(self):
        en = i18n.catalog("en")
        for lang in i18n.LANGS:
            cat = i18n.catalog(lang)
            self.assertEqual(set(cat), set(en), lang)
            for key, value in en.items():
                self.assertEqual(set(self.TOKEN.findall(cat[key])), set(self.TOKEN.findall(value)), (lang, key))
                self.assertEqual(cat[key].count("<code>"), value.count("<code>"), (lang, key))

    def test_render_plurals_and_nested_messages(self):
        msg = i18n.M("issue.doc.title", path="a.md", n=1)
        self.assertEqual(i18n.render(msg), "a.md cites 1 missing file")
        self.assertEqual(i18n.render(i18n.M("issue.doc.title", path="a.md", n=3), "fr"), "a.md cite 3 fichiers disparus")
        nested = i18n.M("issue.never_run.fix", cmd=i18n.M("smoke.nohelp", base="x"))
        self.assertIn("<valid arguments>", i18n.render(nested))
        self.assertIn("<arguments valides>", i18n.render(nested, "fr"))

    def test_issues_keep_messages_and_localize(self):
        issue = issues.make_issue("orphelin:c::m", "élevé", "orphan_module", i18n.M("issue.orphan.title", id="c::m"),
                                  i18n.M("issue.orphan.detail", loc=12), i18n.M("issue.orphan.fix", where="lib.rs", files=1, loc=12))
        self.assertEqual(issue["title"], "c::m has no consumer")
        self.assertEqual(issue["category"], "Orphan module")
        fr = i18n.localize_issue(issue, "fr")
        self.assertEqual(fr["title"], "c::m n'a aucun consommateur")
        self.assertEqual(fr["category"], "Module orphelin")
        self.assertEqual(issue["title"], "c::m has no consumer")
        for lang in ("ja", "ko"):
            self.assertIn("c::m", i18n.localize_issue(issue, lang)["title"])
        head = {"short": "abc1234", "date": "2026-12-26"}
        self.assertIn("You are working on", issues.global_prompt(head, [issue], None, {}, "o/r"))
        self.assertIn("Tu travailles sur", issues.global_prompt(head, [issue], None, {}, "o/r", lang="fr"))


class Interfaces(unittest.TestCase):
    def test_mcp_initialize_and_list(self):
        init = mcp.handle({"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {"protocolVersion": "2025-06-18"}})
        self.assertEqual(init["result"]["serverInfo"]["name"], "repotopo")
        tools = mcp.handle({"jsonrpc": "2.0", "id": 2, "method": "tools/list"})["result"]["tools"]
        self.assertIn("analyze_repo", {t["name"] for t in tools})
        self.assertIsNone(mcp.handle({"jsonrpc": "2.0", "method": "notifications/initialized"}))
        err = mcp.handle({"jsonrpc": "2.0", "id": 3, "method": "tools/call", "params": {"name": "get_prompt", "arguments": {"repo": "bad"}}})
        self.assertTrue(err["result"]["isError"])

    def test_server_binds_loopback_and_guards_posts(self):
        import http.client
        import threading
        httpd = server.http.server.ThreadingHTTPServer(("127.0.0.1", 0), server.Handler)
        threading.Thread(target=httpd.serve_forever, daemon=True).start()
        try:
            port = httpd.server_address[1]
            self.assertEqual(httpd.server_address[0], "127.0.0.1")
            conn = http.client.HTTPConnection("127.0.0.1", port)
            conn.request("POST", "/api/analyze", body=json.dumps({"repo": "a/b"}), headers={"Content-Type": "application/json"})
            self.assertEqual(conn.getresponse().status, 403)
            conn = http.client.HTTPConnection("127.0.0.1", port)
            conn.request("POST", "/api/analyze", body=json.dumps({"repo": "a/b"}),
                         headers={"X-Repotopo": "1", "Origin": "https://evil.example"})
            self.assertEqual(conn.getresponse().status, 403)
            conn = http.client.HTTPConnection("127.0.0.1", port)
            conn.request("POST", "/api/analyze", body=json.dumps({"repo": "not a repo"}), headers={"X-Repotopo": "1"})
            self.assertEqual(conn.getresponse().status, 400)
            conn = http.client.HTTPConnection("127.0.0.1", port)
            conn.request("GET", "/", headers={"Host": "attacker.example"})
            self.assertEqual(conn.getresponse().status, 403)
            conn = http.client.HTTPConnection("127.0.0.1", port)
            conn.request("GET", "/r/..%2f..%2fetc/index.html")
            self.assertEqual(conn.getresponse().status, 404)
        finally:
            httpd.shutdown()
            httpd.server_close()


if __name__ == "__main__":
    unittest.main()
