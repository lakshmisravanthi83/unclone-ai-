"""DetectifAI detector, tested against a small fake server (no real key or network needed)."""

import json
import threading
from http.server import BaseHTTPRequestHandler, HTTPServer

import numpy as np
import pytest

from app.detectors import DetectifAIDetector

seen = {}


def make_server(reply, status=200):
    class H(BaseHTTPRequestHandler):
        def do_POST(self):
            n = int(self.headers["Content-Length"])
            seen["body"] = self.rfile.read(n)
            seen["headers"] = dict(self.headers)
            self.send_response(status)
            self.end_headers()
            self.wfile.write(json.dumps(reply).encode())

        def log_message(self, *a):
            pass

    srv = HTTPServer(("127.0.0.1", 0), H)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    return srv


def detector(monkeypatch, srv):
    monkeypatch.setenv("DETECTIFAI_URL", f"http://127.0.0.1:{srv.server_port}/v1/deepfake/detect")
    monkeypatch.setenv("DETECTIFAI_API_KEY", "dtf_live_test")
    return DetectifAIDetector()


AUDIO = (np.random.RandomState(0).randn(80000) * 0.1).astype(np.float32)


@pytest.mark.parametrize("verdict,raw,check", [
    ("fake", 0.66, lambda s: s >= 0.75),
    ("real", 0.07, lambda s: s <= 0.30),
    ("not_sure", 0.5, lambda s: s == 0.5),
])
def test_verdict_becomes_score(monkeypatch, verdict, raw, check):
    srv = make_server({"request_id": "req_1", "result": {"verdict": verdict, "score": raw}})
    d = detector(monkeypatch, srv)
    assert check(d.score(AUDIO))
    assert d.last_request_id == "req_1"
    srv.shutdown()


def test_request_is_multipart_with_key_and_idempotency(monkeypatch):
    srv = make_server({"result": {"verdict": "real", "score": 0.1}})
    detector(monkeypatch, srv).score(AUDIO)
    h = seen["headers"]
    assert h["Authorization"] == "Bearer dtf_live_test"
    assert h["Idempotency-Key"]
    assert h["Content-Type"].startswith("multipart/form-data")
    assert b'name="file"' in seen["body"] and b"RIFF" in seen["body"]
    srv.shutdown()


def test_http_error_is_raised_with_detail(monkeypatch):
    srv = make_server({"error": "bad key"}, status=401)
    with pytest.raises(RuntimeError, match="401"):
        detector(monkeypatch, srv).score(AUDIO)
    srv.shutdown()


def test_missing_key_is_clear(monkeypatch):
    monkeypatch.delenv("DETECTIFAI_API_KEY", raising=False)
    monkeypatch.delenv("DETECTIF_API_KEY", raising=False)
    with pytest.raises(RuntimeError, match="DETECTIFAI_API_KEY"):
        DetectifAIDetector()


def test_user_sees_the_plain_score_not_the_adjusted_one(monkeypatch):
    srv = make_server({"result": {"verdict": "fake", "score": 0.66}})
    decision, shown = detector(monkeypatch, srv).score_with_raw(AUDIO)
    assert decision >= 0.75 and abs(shown - 0.66) < 1e-9
    srv.shutdown()
