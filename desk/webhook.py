"""tool webhook for hosted voice platforms.

vapi, retell, elevenlabs agents and anything else that speaks http can call this
instead of hosting the tools themselves. one endpoint, three payload shapes:

    POST /tool/<name>          {"handle": "..."}            generic
    POST /tool                vapi:   {"message": {"toolCallList": [...]}}
    POST /tool                elevenlabs: {"tool_name": "...", "parameters": {...}}
"""

from __future__ import annotations

import json
import os
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

from .tools import IntakeDesk

DESK = IntakeDesk()  # single-caller demo desk. one process per call in production.


class Handler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"

    def _send(self, payload: dict, status: int = 200) -> None:
        body = json.dumps(payload).encode()
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self) -> None:  # health
        if self.path.rstrip("/") in ("/health", ""):
            self._send({"desk": "online", "case": DESK.docket.subject if DESK.docket else None})
        else:
            self._send({"error": "not found"}, 404)

    def do_POST(self) -> None:
        length = int(self.headers.get("Content-Length") or 0)
        raw = self.rfile.read(length) if length else b"{}"
        try:
            body = json.loads(raw or b"{}")
        except json.JSONDecodeError:
            return self._send({"error": "bad json"}, 400)

        path = self.path.strip("/").split("/")
        name = path[1] if len(path) > 1 else None

        if name:  # generic single-tool call
            return self._send({"result": DESK.dispatch(name, body)})

        if "message" in body:  # vapi
            results = []
            for call in body["message"].get("toolCallList", []):
                fn = call.get("function", {})
                args = fn.get("arguments") or {}
                if isinstance(args, str):
                    try:
                        args = json.loads(args)
                    except json.JSONDecodeError:
                        args = {}
                results.append(
                    {"toolCallId": call.get("id"), "result": json.dumps(DESK.dispatch(fn.get("name", ""), args))}
                )
            return self._send({"results": results})

        if "tool_name" in body:  # elevenlabs agents
            args = body.get("parameters") or {}
            return self._send({"result": json.dumps(DESK.dispatch(body["tool_name"], args))})

        return self._send({"error": "unrecognised payload shape"}, 400)

    def log_message(self, fmt: str, *args) -> None:  # keep the desk quiet
        if os.environ.get("SLEUTH_VERBOSE"):
            super().log_message(fmt, *args)


def serve(host: str = "127.0.0.1", port: int = 8787) -> None:
    server = ThreadingHTTPServer((host, port), Handler)
    print(f"desk webhook listening on http://{host}:{port}  (POST /tool/<name>)")
    server.serve_forever()


if __name__ == "__main__":
    serve(port=int(os.environ.get("PORT", "8787")))
