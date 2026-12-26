"""Optional local POSIX benchmark; run with PYTHONPATH set to the checkout under test."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import resource
import sys
import threading
import time
import urllib.request
from http.server import ThreadingHTTPServer

from repotopo import analyze, cli, engine, extract, fetch, history, render, rust, server


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("source", type=Path)
    parser.add_argument("scratch_home", type=Path, help="dedicated scratch directory, not the normal report cache")
    parser.add_argument("--repo", required=True)
    parser.add_argument("--rev", default="HEAD")
    args = parser.parse_args()
    root = args.source.resolve(strict=True)
    home = args.scratch_home.resolve()
    if home == Path(fetch.home()).resolve() or home == root or home in root.parents or root in home.parents:
        parser.error("use a separate scratch home outside the source checkout and report cache")
    os.environ["REPOTOPO_HOME"] = str(home)
    os.environ["REPOTOPO_PROFILES"] = str(home / "no-profiles")
    sha = history.resolve(str(root), args.rev)
    report_id = f"benchmark/{sha[:12]}-000000000000"
    out = home / "reports" / report_id

    stages = {}

    def time_call(module, name):
        old = getattr(module, name)
        key = module.__name__.split(".")[-1] + "." + name

        def wrapped(*a, **kw):
            start = time.perf_counter()
            try:
                return old(*a, **kw)
            finally:
                stages[key] = stages.get(key, 0) + time.perf_counter() - start

        setattr(module, name, wrapped)

    for mod, name in [(history, "checkout"), (extract, "extract"), (rust, "extract"),
                      (analyze, "analyze"), (engine, "pipeline"), (engine, "analyze_gitdir"),
                      (engine, "write_outputs"), (render, "html")]:
        time_call(mod, name)

    start = time.perf_counter()
    cli.main(["local", str(root), "--repo", args.repo, "--rev", sha, "--weeks", "0", "--offline", "--out", str(out)])
    wall = time.perf_counter() - start
    usage = resource.getrusage(resource.RUSAGE_SELF)
    children = resource.getrusage(resource.RUSAGE_CHILDREN)
    cpu = usage.ru_utime + usage.ru_stime + children.ru_utime + children.ru_stime
    rss_kib = usage.ru_maxrss / 1024 if sys.platform == "darwin" else usage.ru_maxrss
    analysis_stages = dict(stages)

    report = engine.load_report(report_id)
    # The generation timestamp and tool identity must legitimately change.
    report.pop("generated_at", None)
    report["provenance"].pop("tool", None)
    report["provenance"].pop("key", None)
    digest = hashlib.sha256(json.dumps(report, ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode()).hexdigest()
    html_digest = hashlib.sha256(render.html(report, engine.PKG).encode()).hexdigest()

    loads = []
    for _ in range(7):
        start = time.perf_counter()
        engine.load_report(report_id)
        loads.append(time.perf_counter() - start)

    # Serve only on loopback, with the application's actual request handler.
    service = ThreadingHTTPServer(("127.0.0.1", 0), server.Handler)
    thread = threading.Thread(target=service.serve_forever, daemon=True)
    thread.start()
    gets = []
    try:
        for _ in range(7):
            start = time.perf_counter()
            with urllib.request.urlopen(f"http://127.0.0.1:{service.server_port}/r/{report_id}/index.html", timeout=10) as response:
                html_bytes = len(response.read())
            gets.append(time.perf_counter() - start)
    finally:
        service.shutdown()
        service.server_close()
        thread.join()

    print(json.dumps({"wall": wall, "cpu": cpu, "rss_kib": rss_kib, "stages": analysis_stages,
                      "digest": digest, "html_digest": html_digest, "report_json_loads": loads,
                      "http_html_gets": gets, "html_bytes": html_bytes, "source_sha": sha,
                      "modules": len(report["graph"]["nodes"]), "targets": len(report["graph"]["targets"]),
                      "edges": len(report["graph"]["edges"])}, sort_keys=True))


if __name__ == "__main__":
    main()
