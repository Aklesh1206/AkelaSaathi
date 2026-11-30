"""AkelaSaathi Python HTTP Server Entrypoint."""

from __future__ import annotations

import mimetypes
import sqlite3
import sys
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import urlparse

from app.api.router import ApiRouter
from app.api.routes import build_api_router
from app.config import AppConfig, get_config
from app.db.database import init_database
from app.services.scheduler_worker import ScheduledJobsWorker

WEB_DIST_DIR = Path(__file__).resolve().parent.parent / "frontend" / "dist"


def dispatch_request(
    db: sqlite3.Connection,
    config: AppConfig,
    method: str,
    raw_path: str,
    body_bytes: bytes = b"",
    router: ApiRouter | None = None,
    headers: dict[str, str] | None = None,
) -> tuple[int, str, bytes]:
    active_router = router or build_api_router(db, config)
    pathname = urlparse(raw_path).path

    if method.upper() == "GET" and not pathname.startswith("/api/") and pathname not in ("/webhooks/whatsapp", "/voice/incoming"):
        rel = "index.html" if pathname == "/" else pathname.lstrip("/")
        candidate = (WEB_DIST_DIR / rel).resolve()
        if candidate.is_file() and WEB_DIST_DIR.resolve() in candidate.parents:
            mime, _ = mimetypes.guess_type(str(candidate))
            return 200, f"{mime or 'application/octet-stream'}; charset=utf-8", candidate.read_bytes()

    resp = active_router.dispatch(method, raw_path, body_bytes, headers=headers)
    return resp.status, resp.content_type, resp.body


def create_http_server(db_path: str | None = None, config_override: AppConfig | None = None):
    config = config_override or get_config()
    db = init_database(db_path or config.db_path)
    db_lock = threading.Lock()
    jobs_worker = ScheduledJobsWorker(db, config, db_lock)
    router = build_api_router(db, config, jobs_worker=jobs_worker)

    class Handler(BaseHTTPRequestHandler):
        def do_GET(self) -> None:
            self._handle("GET")

        def do_POST(self) -> None:
            self._handle("POST")

        def do_PUT(self) -> None:
            self._handle("PUT")

        def do_PATCH(self) -> None:
            self._handle("PATCH")

        def do_DELETE(self) -> None:
            self._handle("DELETE")

        def do_OPTIONS(self) -> None:
            self._handle("OPTIONS")

        def _handle(self, method: str) -> None:
            length = int(self.headers.get("Content-Length", "0") or "0")
            body = self.rfile.read(length) if length > 0 else b""
            pathname = urlparse(self.path).path
            req_headers = {k: v for k, v in self.headers.items()}

            if method == "GET" and not pathname.startswith("/api/") and pathname not in ("/webhooks/whatsapp", "/voice/incoming"):
                status, content_type, payload = dispatch_request(
                    db, config, method, self.path, body, router=router, headers=req_headers
                )
                extra_headers = {}
            else:
                with db_lock:
                    resp = router.dispatch(method, self.path, body, headers=req_headers)
                status, content_type, payload = resp.status, resp.content_type, resp.body
                extra_headers = resp.headers or {}

            self.send_response(status)
            self.send_header("Content-Type", content_type)
            self.send_header("Content-Length", str(len(payload)))
            self.send_header("Cache-Control", "no-store")
            self.send_header("Access-Control-Allow-Origin", "*")
            self.send_header("Access-Control-Allow-Methods", "GET, POST, PUT, PATCH, DELETE, OPTIONS")
            self.send_header("Access-Control-Allow-Headers", "Content-Type, Authorization, X-API-Key")
            for k, v in extra_headers.items():
                self.send_header(k, v)
            self.end_headers()
            self.wfile.write(payload)

        def log_message(self, format: str, *args) -> None:
            return

    server = ThreadingHTTPServer((config.host, config.port), Handler)
    server.jobs_worker = jobs_worker  # type: ignore[attr-defined]
    return server, db, config


def main() -> None:
    server, db, config = create_http_server()
    jobs_worker: ScheduledJobsWorker = server.jobs_worker  # type: ignore[attr-defined]
    jobs_worker.start()
    in_venv = sys.prefix != getattr(sys, "base_prefix", sys.prefix)
    print(f"AkelaSaathi Python+ML API & UI running at http://{config.host}:{config.port} (venv={in_venv}, require_auth={config.require_auth})")
    print(f"API Explorer: http://localhost:{config.port}/api/docs")
    print(f"OpenAPI 3.1:  http://localhost:{config.port}/api/openapi.json")
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        jobs_worker.stop()
        server.server_close()
        db.close()


if __name__ == "__main__":
    main()
