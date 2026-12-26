"""Ligne de commande.

    python3 -m repotopo analyze owner/repo[@ref] [--weeks 8] [--base REV]
    python3 -m repotopo local CHEMIN --repo owner/repo [--rev HEAD] [--out DOSSIER]
    python3 -m repotopo compare owner/repo@main owner/repo@ma-branche
    python3 -m repotopo serve [--port 8765]
    python3 -m repotopo mcp
"""

import argparse
import os
import sys

from . import engine


def _say(msg):
    print(msg, file=sys.stderr, flush=True)


def main(argv=None):
    ap = argparse.ArgumentParser(prog="repotopo", description="Analyse topologique de dépôts GitHub")
    sub = ap.add_subparsers(dest="cmd", required=True)
    a = sub.add_parser("analyze", help="récupérer et analyser un dépôt GitHub")
    a.add_argument("repo")
    a.add_argument("--weeks", type=int, default=8)
    a.add_argument("--base")
    a.add_argument("--force", action="store_true", help="recalculer même si le rapport existe")
    loc = sub.add_parser("local", help="analyser un clone git local (révision exacte)")
    loc.add_argument("path")
    loc.add_argument("--repo", required=True, help="owner/repo (choisit le profil)")
    loc.add_argument("--rev", default="HEAD")
    loc.add_argument("--base")
    loc.add_argument("--weeks", type=int, default=8)
    loc.add_argument("--out")
    c = sub.add_parser("compare", help="comparer deux révisions d'un dépôt")
    c.add_argument("base")
    c.add_argument("head")
    s = sub.add_parser("serve", help="fenêtre web locale (127.0.0.1)")
    s.add_argument("--port", type=int, default=8765)
    sub.add_parser("mcp", help="serveur MCP sur stdio")
    args = ap.parse_args(argv)

    if args.cmd == "analyze":
        report, entry = engine.analyze_repo(args.repo, base=args.base, weeks=args.weeks, progress=_say, reuse=not args.force)
        print(os.path.join(entry["dir"], "index.html"))
    elif args.cmd == "local":
        report = engine.analyze_gitdir(os.path.abspath(args.path), args.repo, args.rev, base=args.base,
                                       weeks=args.weeks, progress=_say)
        out = args.out or engine.report_dir(args.repo, report["head"]["sha"])
        engine.write_outputs(report, out)
        print(os.path.join(out, "index.html"))
    elif args.cmd == "compare":
        report, out = engine.compare(args.base, args.head, progress=_say)
        print(os.path.join(out, "index.html"))
    elif args.cmd == "serve":
        from . import server
        server.serve(args.port)
    elif args.cmd == "mcp":
        from . import mcp
        mcp.main()
    return 0
