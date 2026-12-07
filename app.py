"""Run the single-user DocuRAG demo on a loopback interface."""

import argparse
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import logging
import os
from pathlib import Path
import threading

from crawler import CrawlError, SAMPLE_URL, canonical, crawl
from search import Index, MODES, answer_question, sample_passages

ROOT = Path(__file__).resolve().parent
ASSETS = {
    "/": ("index.html", "text/html; charset=utf-8"),
    "/styles.css": ("styles.css", "text/css; charset=utf-8"),
    "/app.js": ("app.js", "text/javascript; charset=utf-8"),
}
LOG = logging.getLogger("docurag")


def load_env():
    path = ROOT / ".env"
    if path.is_file():
        for line in path.read_text(encoding="utf-8-sig").splitlines():
            key, divider, value = line.strip().partition("=")
            if divider and key.startswith("DOCURAG_"):
                os.environ.setdefault(key.strip(), value.strip().strip("\"'"))


class Workspace:
    def __init__(self, path):
        self.index = Index(path)
        if self.index.info() is None:
            self.index.replace(sample_passages(), SAMPLE_URL, "sample")
        self.lock = threading.Lock()
        self.job = {"stage": "idle"}

    def status(self):
        with self.lock:
            return {"job": dict(self.job), "index": self.index.info(), "sample_url": SAMPLE_URL,
                    "model_enabled": bool(os.environ.get("DOCURAG_MODEL"))}

    def update(self, **changes):
        with self.lock:
            self.job.update(changes)

    def start(self, url, limit):
        seed = canonical(url)
        with self.lock:
            if self.job["stage"] in {"robots", "crawl", "index"}:
                raise RuntimeError("An indexing job is already running.")
            self.job = {"stage": "robots", "message": "Starting crawl", "url": seed, "limit": limit,
                        "attempted": 0, "pages": 0, "skipped": 0, "queued": 0}
            threading.Thread(target=self.build, args=(seed, limit), daemon=True).start()

    def build(self, url, limit):
        try:
            passages = crawl(url, limit, self.update)
            self.index.replace(passages, url, "live")
            self.update(stage="done", message="Index ready", current="")
        except CrawlError as exc:
            self.update(stage="error", message=str(exc), current="")
        except Exception:
            LOG.exception("Indexing failed")
            self.update(stage="error", message="Indexing failed. See the server log for details.", current="")

    def restore_sample(self):
        with self.lock:
            if self.job["stage"] in {"robots", "crawl", "index"}:
                raise RuntimeError("Wait for the current indexing job to finish.")
            self.index.replace(sample_passages(), SAMPLE_URL, "sample")
            self.job = {"stage": "idle"}


class Handler(BaseHTTPRequestHandler):
    server_version = "DocuRAG"
    workspace: Workspace

    def send_content(self, status, data, content_type):
        self.send_response(status)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(data)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Referrer-Policy", "no-referrer")
        self.send_header("Content-Security-Policy", "default-src 'self'; frame-ancestors 'none'; form-action 'self'")
        self.end_headers()
        self.wfile.write(data)

    def json_response(self, status, data):
        self.send_content(status, json.dumps(data).encode(), "application/json; charset=utf-8")

    def local_request(self):
        port = self.server.server_port
        host = self.headers.get("Host")
        origin = self.headers.get("Origin")
        if host not in {f"127.0.0.1:{port}", f"localhost:{port}"} or origin not in {None, f"http://{host}"}:
            self.json_response(403, {"error": "Requests must originate from the local DocuRAG app."})
            return False
        return True

    def do_GET(self):
        if not self.local_request():
            return
        if self.path == "/api/status":
            self.json_response(200, self.workspace.status())
        elif self.path in ASSETS:
            filename, content_type = ASSETS[self.path]
            self.send_content(200, (ROOT / "web" / filename).read_bytes(), content_type)
        else:
            self.json_response(404, {"error": "Page not found."})

    def do_POST(self):
        if not self.local_request():
            return
        try:
            size = int(self.headers.get("Content-Length", "0"))
            if self.headers.get_content_type() != "application/json" or not 1 <= size <= 8192:
                raise ValueError("Send a JSON request of up to 8 KB.")
            self.connection.settimeout(10)
            request = json.loads(self.rfile.read(size))
            if not isinstance(request, dict):
                raise ValueError("Send a JSON object.")
            if self.path == "/api/index":
                url, limit = request.get("url"), request.get("limit")
                if not isinstance(url, str) or type(limit) is not int or not 1 <= limit <= 40:
                    raise ValueError("Enter a documentation URL and a page limit between 1 and 40.")
                self.workspace.start(url.strip(), limit)
                self.json_response(202, self.workspace.status())
            elif self.path == "/api/sample":
                self.workspace.restore_sample()
                self.json_response(200, self.workspace.status())
            elif self.path == "/api/ask":
                question, mode = request.get("question"), request.get("mode", "hybrid")
                if not isinstance(question, str) or not 1 <= len(question.strip()) <= 500:
                    raise ValueError("Enter a question between 1 and 500 characters.")
                if not isinstance(mode, str) or mode not in MODES:
                    raise ValueError("Choose hybrid, vector, or keyword search.")
                self.json_response(200, answer_question(self.workspace.index, question.strip(), mode))
            else:
                self.json_response(404, {"error": "Endpoint not found."})
        except (json.JSONDecodeError, UnicodeError):
            self.json_response(400, {"error": "Send valid JSON."})
        except ValueError as exc:
            self.json_response(400, {"error": str(exc)})
        except RuntimeError as exc:
            self.json_response(409, {"error": str(exc)})

    def log_message(self, format, *args):
        LOG.debug(format, *args)


def make_server(path, port):
    class AppHandler(Handler):
        workspace = Workspace(path)

    return ThreadingHTTPServer(("127.0.0.1", port), AppHandler)


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO)
    load_env()
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--port", type=int, default=8000)
    parser.add_argument("--db", type=Path, default=ROOT / "data" / "index.sqlite3")
    options = parser.parse_args()
    with make_server(options.db, options.port) as server:
        print(f"DocuRAG is running at http://127.0.0.1:{server.server_port}", flush=True)
        try:
            server.serve_forever()
        except KeyboardInterrupt:
            pass
