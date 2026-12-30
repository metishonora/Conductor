"""Exercise only a disposable loopback server, without any access to a remote service."""

import json
import sys
import tempfile
import threading
import unittest
from http.client import HTTPConnection
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import conductor
from engine import records
from engine.common import encode
from engine.desk import Desk
from engine.server import Console, bind


class LocalServerTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        tmp = tempfile.TemporaryDirectory()
        cls.addClassCleanup(tmp.cleanup)
        cls.root = Path(tmp.name).resolve() / "브라우저 시험"
        records.init(cls.root, "Local", "demo")
        conductor.sample(cls.root, True)
        desk = Desk(cls.root, delay=0.1).start()
        cls.addClassCleanup(desk.close)
        cls.server = Console(desk, 0)
        cls.addClassCleanup(cls.server.server_close)
        cls.thread = threading.Thread(target=cls.server.serve_forever, daemon=True)
        cls.thread.start()
        cls.addClassCleanup(cls.thread.join)
        cls.addClassCleanup(cls.server.shutdown)

    def request(self, path="/api/state", method="GET", body=None, **headers):
        client = HTTPConnection("127.0.0.1", self.server.server_port, timeout=5)
        try:
            if body is not None:
                body = body.encode() if isinstance(body, str) else encode(body).encode()
            client.request(method, path, body=body, headers=headers)
            r = client.getresponse()
            return r.status, r.read().decode(), dict(r.getheaders())
        finally:
            client.close()

    def auth(self):
        return {"X-Conductor": self.server.secret}

    def action(self, body, **headers):
        h = {**self.auth(), "Origin": self.server.origin, "Content-Type": "application/json", **headers}
        return self.request("/api/action", "POST", body, **h)

    def test_default_port_in_use_selects_new_origin_without_taking_over(self):
        with patch("engine.server.DEFAULT_PORT", self.server.server_port):
            with bind(self.server.desk) as other:
                self.assertNotEqual(other.server_port, self.server.server_port)
                self.assertEqual(other.server_address[0], "127.0.0.1")
            with self.assertRaises(OSError):
                bind(self.server.desk, self.server.server_port)
        self.assertEqual(self.request("/")[0], 200)

    def test_bound_address_and_headers(self):
        self.assertEqual(self.server.server_address[0], "127.0.0.1")
        status, body, headers = self.request("/")
        self.assertEqual(status, 200)
        self.assertIn(self.server.secret, body)
        self.assertIn("connect-src 'self'", body)
        self.assertIn("frame-ancestors 'none'", headers["Content-Security-Policy"])
        self.assertEqual(headers["Cache-Control"], "no-store")
        self.assertNotIn("Access-Control-Allow-Origin", headers)
        self.assertNotIn(str(self.root), body)
        self.assertNotIn("bool signal_expired", body)

    def test_wrong_host_origin_and_missing_token_are_rejected(self):
        self.assertEqual(self.request("/", Host="example.invalid")[0], 403)
        self.assertEqual(self.request("/", **{"Sec-Fetch-Site": "cross-site"})[0], 403)
        self.assertEqual(self.request()[0], 403)
        self.assertEqual(self.action({}, Origin="null")[0], 403)
        self.assertEqual(self.action({}, Origin="http://example.invalid")[0], 403)
        self.assertEqual(self.action({}, **{"X-Conductor": "expired"})[0], 403)
        self.assertEqual(self.request("/api/action", "POST", {}, **self.auth())[0], 403)
        self.assertEqual(self.request("/work/SignalRx/SignalRx.c")[0], 404)
        self.assertEqual(self.request("/sessions.json")[0], 404)
        self.assertEqual(self.request("/config.toml")[0], 404)
        self.assertFalse(records.load(self.root)[0]["runs"])

    def test_invalid_or_unsupported_requests(self):
        self.assertEqual(self.action("a" * 65537)[0], 400)
        self.assertEqual(self.action({}, **{"Content-Type": "text/plain"})[0], 400)
        for body in ("{", "{}", '{"action":"run","action":"run"}', {"action": "other", "nonce": "abc"}):
            self.assertEqual(self.action(body)[0], 409)
        self.assertEqual(
            self.request("/api/other", "POST", {}, Origin=self.server.origin, **self.auth())[0], 404
        )

    def test_local_reads_never_respond_to_get_cross_origin_or_wrong_token(self):
        headers = {**self.auth(), "Origin": self.server.origin, "Content-Type": "application/json"}
        for route in ("/api/draft", "/api/catalog"):
            self.assertEqual(self.request(route, **self.auth())[0], 404)
            for key, value in (("X-Conductor", "expired"), ("Origin", "null")):
                self.assertEqual(self.request(route, "POST", {}, **{**headers, key: value})[0], 403)
            self.assertEqual(self.request(route, "POST", {"action": "shutdown"}, **headers)[0], 409)
        code, body, meta = self.request("/api/catalog", "POST", {}, **headers)
        self.assertEqual(code, 200)
        self.assertIn("SignalRx.c", body)
        self.assertNotIn("bool signal_expired", body)
        self.assertEqual(meta["Cache-Control"], "no-store")
        self.assertEqual(self.request("/api/draft", "POST", {"run": "../work"}, **headers)[0], 409)

    def test_no_session_paths_etag_changes_on_manual_revision(self):
        status, body, h = self.request(**self.auth())
        self.assertEqual(status, 200)
        self.assertNotIn(self.server.secret, body)
        self.assertNotIn("session_id", body)
        self.assertNotIn("approved", body)
        self.assertEqual(len(json.loads(body)["tasks"]), 5)
        again = {**self.auth(), "If-None-Match": h["ETag"]}
        self.assertEqual(self.request(**again)[0], 304)
        file = self.root / "work/SignalRx/SignalRx.c"
        file.write_bytes(file.read_bytes() + b"\n/* revised */")
        self.assertEqual(self.request(**again)[0], 200)

    def test_valid_decision_over_local_json_only(self):
        data = json.loads(self.request(**self.auth())[1])
        meta = next(t for t in data["tasks"] if t["id"] == "T04")
        action = {
            "action": "decide",
            "tasks": ["T04"],
            "answer": "비활성",
            "source": "모의",
            "nonce": "request1",
            "stamps": {"T04": meta["stamp"]},
        }
        self.assertEqual(self.action(action)[0], 200)
        self.assertEqual(self.action(action)[0], 200)
        self.assertEqual(self.action(dict(action, nonce="new"))[0], 409)
        self.assertEqual(len(records.load(self.root)[1]), 2)


if __name__ == "__main__":
    unittest.main()
