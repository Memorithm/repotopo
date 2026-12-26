"""Fenêtre web locale : saisir un dépôt GitHub, suivre l'analyse, rouvrir les
analyses passées, comparer deux révisions.

Écoute seulement sur 127.0.0.1. Les requêtes qui modifient (POST) exigent
l'en-tête `X-Repotopo` et une origine locale, pour qu'une page web tierce
ne puisse pas déclencher d'analyse depuis le navigateur."""

import http.server
import json
import os
import re
import secrets
import threading
import time
import traceback
import urllib.parse

from . import engine, fetch

PKG = os.path.dirname(os.path.abspath(__file__))
MAX_JOBS = 2
JOBS = {}
_jobs_lock = threading.Lock()
_slots = threading.BoundedSemaphore(MAX_JOBS)


def _job(kind, args):
    jid = secrets.token_hex(6)
    job = {"id": jid, "kind": kind, "args": args, "state": "en attente", "log": [], "started": time.time(),
           "result": None, "error": None}
    with _jobs_lock:
        JOBS[jid] = job
        for old in sorted(JOBS.values(), key=lambda j: j["started"])[:-50]:
            JOBS.pop(old["id"], None)

    def say(msg):
        job["log"].append(msg)
        job["state"] = msg

    def run():
        with _slots:
            job["state"] = "démarrage"
            try:
                if kind == "analyze":
                    report, entry = engine.analyze_repo(args["repo"], weeks=args.get("weeks", 8), progress=say,
                                                        reuse=not args.get("force"))
                    job["result"] = entry
                else:
                    report, out = engine.compare(args["base"], args["head"], progress=say)
                    rid = os.path.relpath(out, os.path.join(fetch.home(), "reports"))
                    job["result"] = {"id": rid, "repo": report["repo"], "score": report["score"]}
                job["state"] = "terminé"
            except (fetch.FetchError, ValueError, KeyError) as err:
                job["error"] = str(err)
                job["state"] = "échec"
            except Exception as err:  # noqa: BLE001 - l'erreur est montrée dans la fenêtre
                job["error"] = f"{type(err).__name__}: {err}"
                job["log"].append(traceback.format_exc(limit=3))
                job["state"] = "échec"
    threading.Thread(target=run, daemon=True).start()
    return job


class Handler(http.server.BaseHTTPRequestHandler):
    server_version = "repotopo"

    def log_message(self, fmt, *args):  # noqa: D401 - journal discret
        pass

    def _send(self, code, body, ctype="application/json; charset=utf-8"):
        data = body if isinstance(body, bytes) else (json.dumps(body, ensure_ascii=False) if not isinstance(body, str) else body).encode()
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(data)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Referrer-Policy", "no-referrer")
        self.end_headers()
        self.wfile.write(data)

    def _local_host(self):
        host = (self.headers.get("Host") or "").split(":")[0]
        return host in ("127.0.0.1", "localhost")

    def do_GET(self):  # noqa: N802
        if not self._local_host():
            return self._send(403, {"error": "hôte refusé"})
        path = urllib.parse.urlparse(self.path).path
        if path in ("/", "/index.html"):
            with open(os.path.join(PKG, "site", "shell.html"), encoding="utf-8") as handle:
                return self._send(200, handle.read(), "text/html; charset=utf-8")
        if path == "/api/reports":
            return self._send(200, engine.list_reports())
        m = re.fullmatch(r"/api/jobs/([0-9a-f]{12})", path)
        if m:
            job = JOBS.get(m.group(1))
            return self._send(200, {k: job[k] for k in ("id", "state", "log", "result", "error")}) if job else self._send(404, {"error": "inconnu"})
        if path == "/api/jobs":
            return self._send(200, [{k: j[k] for k in ("id", "kind", "args", "state", "error")} for j in JOBS.values()])
        m = re.fullmatch(r"/r/([a-z0-9._-]+__[a-z0-9._-]+/[0-9a-f]{12}(?:-vs-[0-9a-f]{7})?)/(index\.html|report\.json|prompt\.md|report\.md)", path)
        if m:
            fpath = os.path.join(fetch.home(), "reports", m.group(1), m.group(2))
            if os.path.isfile(fpath):
                ctype = {"html": "text/html", "json": "application/json", "md": "text/markdown"}[m.group(2).rsplit(".", 1)[1]]
                with open(fpath, "rb") as handle:
                    return self._send(200, handle.read(), ctype + "; charset=utf-8")
        return self._send(404, {"error": "introuvable"})

    def do_POST(self):  # noqa: N802
        if not self._local_host() or self.headers.get("X-Repotopo") != "1":
            return self._send(403, {"error": "requête refusée"})
        origin = self.headers.get("Origin")
        if origin and urllib.parse.urlparse(origin).hostname not in ("127.0.0.1", "localhost"):
            return self._send(403, {"error": "origine refusée"})
        try:
            length = min(int(self.headers.get("Content-Length") or 0), 10_000)
            body = json.loads(self.rfile.read(length) or b"{}")
        except (ValueError, json.JSONDecodeError):
            return self._send(400, {"error": "JSON invalide"})
        path = urllib.parse.urlparse(self.path).path
        try:
            if path == "/api/analyze":
                fetch.parse_spec(body.get("repo"))
                weeks = max(0, min(26, int(body.get("weeks", 8))))
                job = _job("analyze", {"repo": body["repo"], "weeks": weeks, "force": bool(body.get("force"))})
                return self._send(202, {"job": job["id"]})
            if path == "/api/compare":
                fetch.parse_spec(body.get("base"))
                fetch.parse_spec(body.get("head"))
                job = _job("compare", {"base": body["base"], "head": body["head"]})
                return self._send(202, {"job": job["id"]})
        except (fetch.FetchError, ValueError, TypeError) as err:
            return self._send(400, {"error": str(err)})
        return self._send(404, {"error": "introuvable"})


def serve(port=8765):
    httpd = http.server.ThreadingHTTPServer(("127.0.0.1", port), Handler)
    print(f"repotopo : http://127.0.0.1:{port}/  (Ctrl+C pour arrêter)", flush=True)
    try:
        httpd.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        httpd.server_close()
