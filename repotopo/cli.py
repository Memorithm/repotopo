"""Command line.

    python3 -m repotopo analyze owner/repo[@ref] [--weeks 8] [--base REV]
    python3 -m repotopo local PATH --repo owner/repo [--rev HEAD] [--out DIR]
    python3 -m repotopo compare owner/repo@main owner/repo@my-branch
    python3 -m repotopo serve [--port 8765]
    python3 -m repotopo mcp
    python3 -m repotopo receipt cargo-log LOG --repo owner/repo --sha SHA [--source URL] [--entry ID]
"""

import argparse
import json
import os
import sys

from . import __version__, engine, evidence, fetch


def _say(msg):
    print(msg, file=sys.stderr, flush=True)


def main(argv=None):
    ap = argparse.ArgumentParser(prog="repotopo", description="Topology analysis of GitHub repositories")
    ap.add_argument("--version", action="version", version=f"repotopo {__version__}")
    sub = ap.add_subparsers(dest="cmd", required=True)
    a = sub.add_parser("analyze", help="fetch and analyze a GitHub repository")
    a.add_argument("repo")
    a.add_argument("--weeks", type=int, default=8)
    a.add_argument("--base")
    a.add_argument("--force", action="store_true", help="recompute even if the report exists")
    a.add_argument("--receipts", action="append", default=[], help="folder of repotopo.receipt/v1 JSON files")
    loc = sub.add_parser("local", help="analyze a local git clone (exact revision)")
    loc.add_argument("path")
    loc.add_argument("--repo", required=True, help="owner/repo (selects the profile)")
    loc.add_argument("--rev", default="HEAD")
    loc.add_argument("--base")
    loc.add_argument("--weeks", type=int, default=8)
    loc.add_argument("--out")
    loc.add_argument("--receipts", action="append", default=[], help="folder of repotopo.receipt/v1 JSON files")
    loc.add_argument("--repo-id", type=int, help="immutable GitHub id of the repository (else read from the API)")
    loc.add_argument("--offline", action="store_true", help="do not query the GitHub API for the repository id")
    c = sub.add_parser("compare", help="compare two revisions of a repository")
    c.add_argument("base")
    c.add_argument("head")
    s = sub.add_parser("serve", help="local web window (127.0.0.1)")
    s.add_argument("--port", type=int, default=8765)
    s.add_argument("--open", action="store_true", help="open the window in the default browser")
    sub.add_parser("mcp", help="MCP server on stdio")
    sub.add_parser("studio-status", help="check the configured optional Studio executable")
    st = sub.add_parser("studio", help="open a saved report in explicitly configured standalone Studio (optional)")
    st.add_argument("report", help="local report.json")
    se = sub.add_parser("studio-export", help="export bounded Studio graph metadata from a local saved report")
    se.add_argument("report", help="local report.json")
    se.add_argument("--out", required=True, help="new local manifest JSON file")
    rc = sub.add_parser("receipt", help="build an execution receipt")
    rcs = rc.add_subparsers(dest="rcmd", required=True)
    cl = rcs.add_parser("cargo-log", help="from `cargo test` output (which tests ran and passed)")
    cl.add_argument("log")
    cl.add_argument("--repo", required=True)
    cl.add_argument("--sha", required=True, help="full 40-hex commit SHA the log was produced on")
    cl.add_argument("--source", help="URL of the CI run or job")
    cl.add_argument("--entry", help="entry point, e.g. workflow:ci.yml")
    cl.add_argument("--repo-id", type=int)
    cl.add_argument("--out")
    args = ap.parse_args(argv)

    if args.cmd == "analyze":
        report, entry = engine.analyze_repo(args.repo, base=args.base, weeks=args.weeks, progress=_say, reuse=not args.force,
                                            receipts_dirs=args.receipts)
        print(os.path.join(entry["dir"], "index.html"))
    elif args.cmd == "local":
        identity = {"id": args.repo_id} if args.repo_id else None
        if identity is None and not args.offline:
            owner, name, _ = fetch.parse_spec(args.repo)
            identity = fetch.repo_identity(owner, name)
        bundle = {}
        report = engine.analyze_gitdir(os.path.abspath(args.path), args.repo, args.rev, base=args.base,
                                       weeks=args.weeks, progress=_say, identity=identity, receipts_dirs=args.receipts,
                                       receipt_bundle=bundle)
        prov = report["provenance"]
        out = args.out or engine.report_dir(args.repo, report["head"]["sha"], prov["key"], prov["repo_id"])
        engine.write_outputs(report, out, receipt_bundle=bundle)
        if not args.out:
            engine.record(report, out)
        print(os.path.join(out, "index.html"))
    elif args.cmd == "compare":
        report, out = engine.compare(args.base, args.head, progress=_say)
        print(os.path.join(out, "index.html"))
    elif args.cmd == "serve":
        from . import server
        server.serve(args.port, open_browser=args.open)
    elif args.cmd == "studio-status":
        from . import studio
        available = studio.available()
        print(json.dumps({"available": available}))
        return 0 if available else 1
    elif args.cmd in ("studio", "studio-export"):
        from . import studio
        try:
            if args.cmd == "studio-export":
                digest = studio.export_manifest(args.report, args.out)
                print(digest + "  " + args.out)
            else:
                proc = studio.launch(studio.read_report(args.report), wait=True)
                return proc.returncode
        except (studio.StudioError, OSError) as err:
            _say(str(err))
            return 1
    elif args.cmd == "mcp":
        from . import mcp
        mcp.main()
    elif args.cmd == "receipt":
        with open(args.log, encoding="utf-8", errors="replace") as handle:
            rec = evidence.receipt_from_cargo_log(handle.read(), args.repo, args.sha, repo_id=args.repo_id,
                                                  source={"url": args.source} if args.source else {}, entry=args.entry)
        text = json.dumps(rec, ensure_ascii=False, indent=1)
        if args.out:
            with open(args.out, "w", encoding="utf-8") as handle:
                handle.write(text + "\n")
        else:
            print(text)
        _say(f"{len(rec['tests'])} tests in the receipt")
    return 0
