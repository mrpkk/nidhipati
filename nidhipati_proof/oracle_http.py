"""HTTP entry for Nidhipati Live Oracle (stdlib only).

GET  /health           -> {"status":"ok","service":"nidhipati-oracle"}
GET  /oracle           -> service card / request example
POST /oracle/evaluate  -> evaluate_request(payload), JSON in/out
"""
from __future__ import annotations

import argparse
import json
import sys
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any

from . import __version__
from .oracle import ORACLE_VERSION, compliance_summary, evaluate
from .sign import load_private_key

MAX_BODY = 1 << 20
CARD = {
    "status": "ok",
    "service": "nidhipati-oracle",
    "version": ORACLE_VERSION,
    "package_version": __version__,
    "endpoints": {"health": "GET /health", "evaluate": "POST /oracle/evaluate"},
    "input": "agent, action, mandate, asset, optional receipts/public_key/ledger_entries/revocations",
    "decisions": ["allow", "deny", "require_approval"],
}


class Handler(BaseHTTPRequestHandler):
    server_version = f"nidhipati-oracle/{__version__}"
    protocol_version = "HTTP/1.1"

    def _send(self, code: int, payload: dict[str, Any] | None) -> None:
        body = b"" if payload is None else json.dumps(payload, ensure_ascii=False).encode()
        self.send_response(code)
        if body:
            self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        if body:
            self.wfile.write(body)

    def log_message(self, fmt: str, *args: Any) -> None:
        sys.stderr.write("%s %s\n" % (self.address_string(), fmt % args))

    def do_GET(self) -> None:  # noqa: N802
        path = (self.path or "").split("?")[0].rstrip("/") or "/"
        if path == "/health":
            self._send(200, {"status": "ok", "service": "nidhipati-oracle",
                             "version": ORACLE_VERSION})
            return
        if path in ("/", "/oracle"):
            self._send(200, CARD)
            return
        self._send(404, {"error": "not found: GET /health | /oracle"})

    def do_POST(self) -> None:  # noqa: N802
        path = (self.path or "").split("?")[0].rstrip("/")
        if path != "/oracle/evaluate":
            self._send(404, {"error": "not found: POST /oracle/evaluate"})
            return
        length = int(self.headers.get("Content-Length") or 0)
        if length > MAX_BODY:
            self.rfile.read(min(length, MAX_BODY))
            self.close_connection = True
            self._send(413, {"error": f"body above {MAX_BODY} bytes"})
            return
        raw = self.rfile.read(length).decode("utf-8", "replace") if length else ""
        try:
            payload = json.loads(raw)
            if not isinstance(payload, dict):
                raise ValueError("body must be a JSON object")
        except Exception as exc:
            self._send(400, {"error": f"invalid JSON: {exc}"})
            return
        key_path = self.headers.get("X-Key-Path") or ""
        if key_path:
            try:
                p = Path(key_path).resolve()
                if not str(p).startswith(("/tmp/opencode", "/media/Sruti/iamthat")):
                    raise ValueError("key path not allowed")
                payload["_private_key"] = load_private_key(p)
            except Exception as exc:
                self._send(400, {"error": f"bad key: {exc}"})
                return
        if "/compliance" in self.headers.get("X-Mode", ""):
            self._send(200, compliance_summary(payload.get("events") or []))
            return
        self._send(200, evaluate(payload))


def serve(host: str = "127.0.0.1", port: int = 8292) -> ThreadingHTTPServer:
    httpd = ThreadingHTTPServer((host, port), Handler)
    httpd.daemon_threads = True
    return httpd


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="nidhipati-oracle")
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--port", type=int, default=8292)
    args = parser.parse_args(argv)
    httpd = serve(args.host, args.port)
    print(f"nidhipati live oracle on http://{args.host}:{args.port}/oracle/evaluate", flush=True)
    try:
        httpd.serve_forever()
    except KeyboardInterrupt:
        pass
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
