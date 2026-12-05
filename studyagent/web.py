"""零第三方依赖的本地 HTTP 服务与 JSON API。"""

from __future__ import annotations

import json
import mimetypes
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import urlparse

from . import config
from .agent import AgentCore
from .db import reset_database, snapshot


class StudyAgentServer:
    def __init__(self, db_path: str | Path = config.DEFAULT_DB_PATH, host: str = config.HOST,
                 port: int = config.PORT):
        self.db_path = Path(db_path)
        self.host = host
        self.port = port
        self.agent = AgentCore(self.db_path, base_date=config.BASE_DATE, log_dir=config.LOG_DIR)
        self._reset_lock = threading.Lock()

    def serve(self) -> None:
        app = self

        class Handler(BaseHTTPRequestHandler):
            server_version = "StudyAgent/1.0"

            def do_GET(self) -> None:  # noqa: N802
                path = urlparse(self.path).path
                if path == "/api/state":
                    self._json(200, app.state_payload())
                elif path == "/api/health":
                    self._json(200, {"status": "ok", "mode": app.agent.mode})
                else:
                    self._static(path)

            def do_POST(self) -> None:  # noqa: N802
                path = urlparse(self.path).path
                if path == "/api/chat":
                    self._handle_chat()
                elif path == "/api/reset":
                    self._handle_reset()
                else:
                    self._json(404, {"error": "not_found"})

            def _handle_chat(self) -> None:
                try:
                    body = self._read_json()
                    message = body.get("message", "")
                    session_id = body.get("session_id") or ""
                    if not isinstance(message, str):
                        raise ValueError("message 必须是文本")
                    result = app.agent.chat(session_id, message)
                    result["state"] = snapshot(app.db_path)
                    self._json(200, result)
                except ValueError as exc:
                    self._json(400, {"error": "bad_request", "message": str(exc)})
                except Exception as exc:  # 保证接口不因单次异常断开
                    self._json(500, {"error": "server_error", "message": str(exc)})

            def _handle_reset(self) -> None:
                try:
                    body = self._read_json()
                    session_id = body.get("session_id", "")
                    with app._reset_lock:
                        app.agent.reset_session(session_id)
                        reset_database(app.db_path)
                    self._json(200, {"ok": True, **app.state_payload()})
                except Exception as exc:
                    self._json(500, {"error": "server_error", "message": str(exc)})

            def _read_json(self) -> dict:
                length = int(self.headers.get("Content-Length", "0"))
                if length <= 0 or length > 64 * 1024:
                    return {}
                raw = self.rfile.read(length)
                try:
                    data = json.loads(raw.decode("utf-8"))
                except (UnicodeDecodeError, json.JSONDecodeError) as exc:
                    raise ValueError("请求体必须是 UTF-8 JSON") from exc
                return data if isinstance(data, dict) else {}

            def _static(self, path: str) -> None:
                if path in ("", "/"):
                    target = config.STATIC_DIR / "index.html"
                elif path.startswith("/static/"):
                    target = (config.STATIC_DIR / path[len("/static/"):]).resolve()
                    if config.STATIC_DIR.resolve() not in target.parents and target != config.STATIC_DIR.resolve():
                        self._json(403, {"error": "forbidden"})
                        return
                else:
                    self._json(404, {"error": "not_found"})
                    return
                if not target.is_file():
                    self._json(404, {"error": "not_found"})
                    return
                content_type, _ = mimetypes.guess_type(str(target))
                data = target.read_bytes()
                self.send_response(200)
                self.send_header("Content-Type", f"{content_type or 'application/octet-stream'}; charset=utf-8")
                self.send_header("Content-Length", str(len(data)))
                self.send_header("Cache-Control", "no-store")
                self.end_headers()
                self.wfile.write(data)

            def _json(self, status: int, payload: dict) -> None:
                data = json.dumps(payload, ensure_ascii=False).encode("utf-8")
                self.send_response(status)
                self.send_header("Content-Type", "application/json; charset=utf-8")
                self.send_header("Content-Length", str(len(data)))
                self.send_header("Cache-Control", "no-store")
                self.end_headers()
                self.wfile.write(data)

            def log_message(self, fmt: str, *args) -> None:
                return

        httpd = ThreadingHTTPServer((self.host, self.port), Handler)
        print(f"StudyAgent 已启动：http://{self.host}:{self.port}")
        print(f"运行模式：{self.agent.mode}，基准日期：{config.BASE_DATE}")
        httpd.serve_forever()

    def state_payload(self) -> dict:
        return {
            "mode": self.agent.mode,
            "base_date": config.BASE_DATE,
            "model": config.MODEL if self.agent.mode == "llm" else "本地演示规划器",
            **snapshot(self.db_path),
        }
