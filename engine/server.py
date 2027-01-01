"""One loopback origin, an in-memory capability, and a small JSON-only action surface."""

from __future__ import annotations

import errno
import hmac
import secrets
import threading
import webbrowser
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

from . import dashboard
from .common import Problem, decode, digest, encode, require
from .desk import Desk


class Console(ThreadingHTTPServer):
    allow_reuse_address = False
    daemon_threads = True
    request_queue_size = 12

    def __init__(self, desk, port):
        self.desk = desk
        self.secret = secrets.token_hex(32)
        super().__init__(("127.0.0.1", port), Handler)
        self.host = "127.0.0.1:" + str(self.server_port)
        self.origin = "http://" + self.host

    def handle_error(self, request, client_address):
        # Do not print browser request lines, action bodies, or user paths.
        pass


class Handler(BaseHTTPRequestHandler):
    server_version = "Conductor"
    sys_version = ""
    timeout = 12

    def log_message(self, *args):
        pass

    def send(self, status, data=None, *, html=False, etag=None):
        payload = (data if html else encode(data)).encode("utf-8") if data is not None else b""
        self.send_response(status)
        self.send_header(
            "Content-Type", ("text/html" if html else "application/json") + "; charset=utf-8"
        )
        self.send_header("Content-Length", str(len(payload)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("Referrer-Policy", "no-referrer")
        self.send_header("X-Frame-Options", "DENY")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Cross-Origin-Resource-Policy", "same-origin")
        self.send_header("Cross-Origin-Opener-Policy", "same-origin")
        self.send_header(
            "Content-Security-Policy",
            "frame-ancestors 'none'; base-uri 'none'; form-action 'none'; object-src 'none'",
        )
        if etag:
            self.send_header("ETag", etag)
        self.end_headers()
        if payload:
            self.wfile.write(payload)

    def allowed(self, post=False):
        if self.headers.get_all("Host") != [self.server.host]:
            return False
        origins = self.headers.get_all("Origin", [])
        if (post or origins) and origins != [self.server.origin]:
            return False
        if self.headers.get("Sec-Fetch-Site", "none") not in ("none", "same-origin"):
            return False
        if self.path.startswith("/api/") or post:
            token = self.headers.get("X-Conductor", "")
            return token.isascii() and hmac.compare_digest(token, self.server.secret)
        return True

    def do_GET(self):
        if not self.allowed():
            return self.send(403, {"error": "현재 서버의 주소로 다시 열어주세요."})
        if self.path == "/favicon.ico":
            return self.send(204)
        if self.path not in ("/", "/api/state"):
            return self.send(404, {"error": "등록되지 않은 주소입니다."})
        try:
            state = self.server.desk.state()
            if self.path == "/":
                return self.send(
                    200,
                    dashboard.page({**state, "token": self.server.secret}, interactive=True),
                    html=True,
                )
            etag = '"' + digest({k: v for k, v in state.items() if k != "time"}) + '"'
            if self.headers.get("If-None-Match") == etag:
                return self.send(304, etag=etag)
            return self.send(200, state, etag=etag)
        except Problem as exc:
            return self.send(409, {"error": str(exc)})
        except (ConnectionError, TimeoutError):
            return
        except Exception:  # noqa: BLE001 - redact unexpected local errors at the HTTP boundary
            return self.send(
                500, {"error": "상태를 읽을 수 없습니다. 작업 폴더의 기록과 권한을 확인하세요."}
            )

    def do_POST(self):
        if not self.allowed(post=True):
            return self.send(403, {"error": "현재 서버의 주소로 다시 열어주세요."})
        if self.path not in (
            "/api/action",
            "/api/draft",
            "/api/catalog",
            "/api/guides",
            "/api/spec",
            "/api/page",
            "/api/open",
            "/api/diff",
            "/api/study",
            "/api/trace",
            "/api/verify",
        ):
            return self.send(404, {"error": "등록되지 않은 주소입니다."})
        lengths = self.headers.get_all("Content-Length", [])
        if (
            "Transfer-Encoding" in self.headers
            or len(lengths) != 1
            or len(lengths[0]) > 6
            or not lengths[0].isascii()
            or not lengths[0].isdecimal()
            or not 0 < int(lengths[0]) <= 65536
            or self.headers.get_content_type() != "application/json"
        ):
            return self.send(400, {"error": "64 KiB 이하의 JSON 요청만 허용됩니다."})
        try:
            raw = self.rfile.read(int(lengths[0]))
            require(len(raw) == int(lengths[0]), "요청 본문이 불완전합니다.")
            body = decode(raw.decode("utf-8"))
            if self.path == "/api/catalog":
                return self.send(200, self.server.desk.catalog(body))
            if self.path == "/api/guides":
                return self.send(200, self.server.desk.guides(body))
            if self.path == "/api/spec":
                return self.send(200, self.server.desk.spec(body))
            if self.path == "/api/study":
                return self.send(200, self.server.desk.study(body))
            if self.path == "/api/trace":
                return self.send(200, self.server.desk.trace(body))
            if self.path == "/api/verify":
                return self.send(200, self.server.desk.verification(body))
            if self.path == "/api/page":
                return self.send(200, self.server.desk.page(body))
            if self.path == "/api/diff":
                return self.send(200, self.server.desk.changes(body))
            if self.path == "/api/open":
                return self.send(200, self.server.desk.show(body))
            if self.path == "/api/draft":
                return self.send(200, self.server.desk.compare(body))
            if isinstance(body, dict) and body.get("action") == "shutdown":
                self.send(200, {"message": "서버를 종료합니다."})
                threading.Thread(target=self.server.shutdown, daemon=True).start()
                return
            answer = self.server.desk.action(body)
            self.send(200, answer if isinstance(answer, dict) else {"message": answer})
        except Problem as exc:
            self.send(409, {"error": str(exc)})
        except (ValueError, TypeError, KeyError, AttributeError, RecursionError):
            self.send(400, {"error": "요청 항목을 확인하세요."})
        except (ConnectionError, TimeoutError):
            return
        except Exception:  # noqa: BLE001 - redact unexpected local errors at the HTTP boundary
            self.send(500, {"error": "요청이 완료됐는지 작업 현황을 확인하세요."})


DEFAULT_PORT = 8765


def bind(desk, port=None):
    if port is not None:
        return Console(desk, port)
    try:
        return Console(desk, DEFAULT_PORT)
    except OSError as exc:
        if exc.errno != errno.EADDRINUSE and getattr(exc, "winerror", None) not in (10048, 10013):
            raise
        # Never open or signal the application that already owns the preferred port.
        return Console(desk, 0)


def serve(root, live, port=None, open_browser=True):
    require(port is None or 0 <= port <= 65535, "포트 번호는 0~65535입니다.")
    with Desk(root, live) as desk:
        try:
            server = bind(desk, port)
        except OSError as exc:
            raise Problem(
                "로컬 서버를 열 수 없습니다. 다른 포트를 지정하거나 127.0.0.1 허용 여부를 확인하세요."
            ) from exc
        with server:
            print(server.origin + "/", flush=True)
            print("브라우저에서 서버 종료를 누르거나 이 창에서 Ctrl+C를 누르세요.", flush=True)
            if open_browser:
                threading.Thread(
                    target=webbrowser.open, args=(server.origin + "/",), daemon=True
                ).start()
            try:
                server.serve_forever(poll_interval=0.15)
            except KeyboardInterrupt:
                pass
    return 0
