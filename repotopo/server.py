"""Local web window: enter a GitHub repository, follow the analysis, reopen
past analyses, compare two revisions.

Listens only on 127.0.0.1. Requests that modify state (POST) require
the `X-Repotopo` header and a local origin, so that a third-party web page
cannot trigger an analysis from the browser."""

import http.server
import json
import os
import re
import secrets
import threading
import time
import traceback
import urllib.parse

from . import i18n, engine, fetch, render, store, studio

PKG = os.path.dirname(os.path.abspath(__file__))
MAX_JOBS = 2
MAX_PENDING = 6  # queued + running: beyond this, new analyses are refused (HTTP 429)
JOBS = {}
_jobs_lock = threading.Lock()
_slots = threading.BoundedSemaphore(MAX_JOBS)


class QueueFull(Exception):
    pass


def _job(kind, args):
    with _jobs_lock:
        for j in JOBS.values():
            if j["kind"] == kind and j["args"] == args and j["state"] not in ("done", "failed", "cancelled"):
                return j  # same request already queued or running
        pending = sum(1 for j in JOBS.values() if j["state"] not in ("done", "failed", "cancelled"))
        if pending >= MAX_PENDING:
            raise QueueFull(f"{pending} analyses already pending")
        jid = secrets.token_hex(6)
        job = {"id": jid, "kind": kind, "args": args, "state": "queued", "log": [], "started": time.time(),
               "result": None, "error": None, "cancel": threading.Event()}
        JOBS[jid] = job
        for old in sorted(JOBS.values(), key=lambda j: j["started"])[:-50]:
            if old["state"] in ("done", "failed", "cancelled"):
                JOBS.pop(old["id"], None)

    def say(msg):
        if job["cancel"].is_set():
            raise engine.Cancelled()
        job["log"].append(msg)
        job["state"] = msg

    def run():
        with _slots:
            if job["cancel"].is_set():
                job["state"] = "cancelled"
                return
            job["state"] = "starting"
            try:
                if kind == "analyze":
                    options = {k: args[k] for k in ("base", "expected_repo_id", "receipt_report_id") if args.get(k) is not None}
                    report, entry = engine.analyze_repo(args["repo"], weeks=args.get("weeks", 8), progress=say,
                                                        reuse=not args.get("force"), **options)
                    job["result"] = entry
                else:
                    report, out = engine.compare(args["base"], args["head"], progress=say)
                    job["result"] = {"id": engine.report_id_of(out), "repo": report["repo"], "score": report["score"]}
                job["state"] = "done"
            except engine.Cancelled:
                job["state"] = "cancelled"
            except (fetch.FetchError, ValueError, KeyError) as err:
                job["error"] = str(err)
                job["state"] = "failed"
            except Exception as err:  # noqa: BLE001 - the error is shown in the window
                job["error"] = f"{type(err).__name__}: {err}"
                job["log"].append(traceback.format_exc(limit=3))
                job["state"] = "failed"
    threading.Thread(target=run, daemon=True).start()
    return job


def cancel(jid):
    job = JOBS.get(jid)
    if not job:
        return False
    job["cancel"].set()
    if job["state"] == "queued":
        job["state"] = "cancelled"
    return True


def shell_page():
    """The web window, with bundled artwork and language catalogs inlined."""
    site = os.path.join(PKG, "site")
    with open(os.path.join(site, "shell.html"), encoding="utf-8") as handle:
        page = handle.read()
    with open(os.path.join(site, "i18n.js"), encoding="utf-8") as handle:
        script = handle.read()
    with open(os.path.join(site, "hero.svg"), encoding="utf-8") as handle:
        artwork = handle.read()
    page = page.replace("<!--HERO_ART-->", artwork)
    cats = json.dumps(i18n.catalogs(), ensure_ascii=False, separators=(",", ":")).replace("</", "<\\/")
    return page.replace("<!--I18N-->", f"<script>window.TOPO_I18N={cats};</script>\n<script>\n{script}\n</script>")


class Handler(http.server.BaseHTTPRequestHandler):
    server_version = "repotopo"

    def log_message(self, fmt, *args):  # noqa: D401 - quiet request logging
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
            return self._send(403, {"error": "host refused"})
        path = urllib.parse.urlparse(self.path).path
        if path in ("/", "/index.html"):
            return self._send(200, shell_page(), "text/html; charset=utf-8")
        if path == "/api/studio/status":
            return self._send(200, {"available": studio.available()})
        if path == "/api/reports":
            return self._send(200, engine.list_reports())
        m = re.fullmatch(r"/api/jobs/([0-9a-f]{12})", path)
        if m:
            job = JOBS.get(m.group(1))
            return self._send(200, {k: job[k] for k in ("id", "state", "log", "result", "error")}) if job else self._send(404, {"error": "unknown"})
        if path == "/api/jobs":
            return self._send(200, [{k: j[k] for k in ("id", "kind", "args", "state", "error")} for j in JOBS.values()])
        m = re.fullmatch(r"/r/([a-z0-9._-]+/[0-9a-f]{12}-[0-9a-f]{12}(?:-vs-[0-9a-f]{7})?)/(index\.html|report\.json|prompt\.md|report\.md)", path)
        if m:
            try:
                fpath = os.path.join(engine.safe_report_dir(m.group(1)), m.group(2))
            except KeyError:
                return self._send(404, {"error": "unknown report"})
            if os.path.isfile(fpath) and not os.path.islink(fpath):
                ctype = {"html": "text/html", "json": "application/json", "md": "text/markdown"}[m.group(2).rsplit(".", 1)[1]]
                with open(fpath, "rb") as handle:
                    body = handle.read()
                # Reopen an existing V2 report with the new export controls.
                # Render from the stored analysis, never rerun it or overwrite
                # its original files/provenance. Older formats remain readable.
                if m.group(2) == "index.html" and (b'id="exportHtml"' not in body
                                                     or b'data-v="operation"' not in body
                                                     or (studio.available() and b'id="studioBtn"' not in body)):
                    try:
                        saved = engine.load_report(m.group(1))
                        if (isinstance(saved, dict) and isinstance(saved.get("provenance"), dict)
                                and saved["provenance"].get("graph_version") == store.GRAPH_VERSION
                                and isinstance(saved.get("issues"), list)):
                            body = render.html(saved, PKG).encode("utf-8")
                    except (OSError, ValueError, KeyError, TypeError):
                        pass
                return self._send(200, body, ctype + "; charset=utf-8")
        return self._send(404, {"error": "introuvable"})

    def do_POST(self):  # noqa: N802
        if not self._local_host() or self.headers.get("X-Repotopo") != "1":
            return self._send(403, {"error": "request refused"})
        origin = self.headers.get("Origin")
        if origin and urllib.parse.urlparse(origin).hostname not in ("127.0.0.1", "localhost"):
            return self._send(403, {"error": "origin refused"})
        try:
            length = min(int(self.headers.get("Content-Length") or 0), 10_000)
            body = json.loads(self.rfile.read(length) or b"{}")
        except (ValueError, json.JSONDecodeError):
            return self._send(400, {"error": "JSON invalide"})
        path = urllib.parse.urlparse(self.path).path
        m = re.fullmatch(r"/api/jobs/([0-9a-f]{12})/cancel", path)
        if m:
            return self._send(200, {"cancelled": True}) if cancel(m.group(1)) else self._send(404, {"error": "unknown"})
        try:
            m = re.fullmatch(r"/api/reports/(.+)/studio", path)
            if m:
                if origin != "http://" + (self.headers.get("Host") or ""):
                    return self._send(403, {"error": "same-origin Studio launch required"})
                if not engine.REPORT_ID.fullmatch(m.group(1)):
                    return self._send(404, {"error": "unknown report"})
                if not isinstance(body, dict) or set(body) != {"revision", "report_key"}:
                    return self._send(400, {"error": "exact report identity required"})
                report = studio.saved_report(m.group(1), body["revision"], body["report_key"])
                studio.launch(report)
                return self._send(202, {"opened": True})
            m = re.fullmatch(r"/api/reports/(.+)/(refresh|delete)", path)
            if m:
                report_id, action = m.groups()
                if not engine.REPORT_ID.fullmatch(report_id):
                    return self._send(404, {"error": "unknown report"})
                if action == "refresh":
                    args = engine.refresh_args(report_id)
                    job = _job("analyze", args)
                    return self._send(202, {"job": job["id"]})
                if not isinstance(body, dict) or body.get("confirm") != report_id:
                    return self._send(400, {"error": "report deletion confirmation required"})
                # The engine also serializes with analysis writes for this exact revision.
                entry = engine._entry(report_id)
                with _jobs_lock:
                    for job in JOBS.values():
                        if job["state"] in ("done", "failed", "cancelled"):
                            continue
                        spec = job["args"].get("repo") or job["args"].get("head")
                        if spec:
                            owner, name, _ = fetch.parse_spec(spec)
                            if f"{owner}/{name}".lower() == entry["repo"].lower():
                                return self._send(409, {"error": "analysis in progress"})
                engine.delete_report(report_id)
                return self._send(200, {"deleted": report_id})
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
        except studio.StudioBusy as err:
            return self._send(409, {"error": str(err)})
        except QueueFull as err:
            return self._send(429, {"error": str(err)})
        except KeyError:
            return self._send(404, {"error": "unknown report"})
        except OSError:
            return self._send(409, {"error": "report unavailable or in use"})
        except (fetch.FetchError, ValueError, TypeError) as err:
            return self._send(400, {"error": str(err)})
        return self._send(404, {"error": "introuvable"})


class _Server(http.server.ThreadingHTTPServer):
    # On Windows SO_REUSEADDR lets a second server take a port already in use.
    allow_reuse_address = os.name != "nt"


def _already_running(port):
    """True when a repotopo window already answers on this port."""
    import urllib.request
    try:
        with urllib.request.urlopen(f"http://127.0.0.1:{port}/", timeout=2) as resp:  # noqa: S310 - loopback only
            return b"repotopo" in resp.read(65536).lower()
    except OSError:
        return False


def serve(port=8765, open_browser=False):
    try:
        httpd = _Server(("127.0.0.1", port), Handler)
    except OSError:
        if _already_running(port):
            # Started twice (shortcut clicked again): show the running window.
            url = f"http://127.0.0.1:{port}/"
            print(f"repotopo: already running at {url}", flush=True)
            if open_browser:
                import webbrowser
                webbrowser.open(url)
            return
        httpd = _Server(("127.0.0.1", 0), Handler)  # port taken by something else
    url = f"http://127.0.0.1:{httpd.server_address[1]}/"
    print(f"repotopo: {url}  (Ctrl+C to stop)", flush=True)
    if open_browser:
        import webbrowser
        webbrowser.open(url)
    try:
        httpd.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        httpd.server_close()
