"""Local web app: `edai serve` (stdlib only). Review decisions stay in memory for the session unless --persist.

    GET  /                 the single-page UI (web/index.html)
    GET  /api/state        catalog, definitions compared, data rows, sources, review state
    POST /api/ask          {"question": str, "interpreter": "rules" | "claude-code" | "ollama"}
    POST /api/review       {"action": "approve" | "revoke", "term": str, "metric": str, "reviewer": str, "note": str}
"""
from __future__ import annotations

import json
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

from . import ROOT
from .answer import Assistant
from .lookml import view as lookml_view
from .semantic import REVIEWS, ReviewError, ReviewState

WEB = ROOT / "web" / "index.html"


def state_payload(a: Assistant, mode: str) -> dict:
    m = a.model
    return {"mode": mode, "catalog": m.catalog(), "compare": a.compare(), "rows": a.wh.all_rows(),
            "fields": {k: v["description"] for k, v in m.dataset["fields"].items()},
            "sources": {d["source"]: (ROOT / d["source"]).read_text() for d in m.metrics()},
            "terms": {k: m.term(k) for k in m.glossary},
            "metrics": {d["name"]: d for d in m.metrics()},
            "reviews": {"approved": m.reviews.approved, "log": m.reviews.log},
            "engine": a.wh.label, "lookml": lookml_view(m)}


def make_handler(assistant: Assistant, persist: bool, interpreters: list[str]):
    lock = threading.Lock()

    class Handler(BaseHTTPRequestHandler):
        def log_message(self, fmt, *args):  # quieter console
            pass

        def _send(self, code: int, body: bytes, ctype: str = "application/json"):
            self.send_response(code)
            self.send_header("Content-Type", ctype)
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            self.wfile.write(body)

        def _json(self, code: int, obj):
            self._send(code, json.dumps(obj, default=str).encode())

        def do_GET(self):
            if self.path in ("/", "/index.html"):
                self._send(200, WEB.read_bytes(), "text/html; charset=utf-8")
            elif self.path == "/api/state":
                with lock:
                    payload = state_payload(assistant, "live")
                payload["interpreters"] = interpreters
                self._json(200, payload)
            else:
                self._json(404, {"error": "not found"})

        def do_POST(self):
            try:
                n = int(self.headers.get("Content-Length") or 0)
                if n > 10_000:
                    return self._json(413, {"error": "request too large"})
                body = json.loads(self.rfile.read(n) or b"{}")
            except (ValueError, json.JSONDecodeError):
                return self._json(400, {"error": "invalid JSON"})
            if self.path == "/api/ask":
                q = str(body.get("question", "")).strip()[:500]
                interp = body.get("interpreter", "rules")
                if not q:
                    return self._json(400, {"error": "empty question"})
                if interp not in interpreters:
                    return self._json(400, {"error": f"interpreter {interp!r} is not enabled"})
                with lock:
                    ans = assistant.ask(q, interp)
                return self._json(200, ans.to_dict())
            if self.path == "/api/review":
                try:
                    with lock:
                        m = assistant.model
                        if body.get("action") == "approve":
                            entry = m.approve(body.get("term", ""), body.get("metric", ""),
                                              str(body.get("reviewer", ""))[:80], str(body.get("note", ""))[:300])
                        elif body.get("action") == "revoke":
                            entry = m.revoke(body.get("term", ""), str(body.get("reviewer", ""))[:80],
                                             str(body.get("note", ""))[:300])
                        else:
                            return self._json(400, {"error": "action must be approve or revoke"})
                        if persist:
                            m.reviews.save(REVIEWS)
                        payload = state_payload(assistant, "live")
                    payload["interpreters"] = interpreters
                    payload["entry"] = entry
                    return self._json(200, payload)
                except ReviewError as e:
                    return self._json(400, {"error": str(e)})
            self._json(404, {"error": "not found"})

    return Handler


def serve(host: str = "127.0.0.1", port: int = 8765, persist: bool = False,
          interpreters: tuple[str, ...] = ("rules",), engine: str = "sqlite") -> None:
    reviews = ReviewState.load(REVIEWS) if persist else ReviewState()
    httpd = ThreadingHTTPServer((host, port), make_handler(Assistant(reviews, engine=engine), persist, list(interpreters)))
    print(f"Enterprise Data to AI demo on http://{host}:{port}  (engine: {engine}; interpreters: {', '.join(interpreters)}; "
          f"reviews {'saved to semantic/reviews.json' if persist else 'kept in memory'})")
    try:
        httpd.serve_forever()
    except KeyboardInterrupt:
        pass
