"""End to end on the server, with a fake Twilio and a mock detector. No network, no model."""

import base64
import json
import time

import numpy as np
import pytest
from fastapi.testclient import TestClient

from app import alerts
from app.audio import mulaw_encode
from app.detectors import MockDetector
from app.main import app, store

FRAME = 160


def speechlike(seconds: float, level: float = 3000.0) -> np.ndarray:
    rng = np.random.default_rng(0)
    n = int(seconds * 8000)
    t = np.arange(n) / 8000
    x = level * np.sin(2 * np.pi * 180 * t) + 0.3 * level * rng.standard_normal(n)
    return np.clip(x, -32000, 32000).astype(np.int16)


def stream(client: TestClient, pcm: np.ndarray, caller: str = "+911111111111") -> None:
    pcm = pcm[: len(pcm) - len(pcm) % FRAME]
    with client.websocket_connect("/media") as ws:
        ws.send_text(json.dumps({"event": "connected"}))
        ws.send_text(json.dumps({"event": "start", "start": {
            "streamSid": "MZtest", "callSid": f"CA{time.time_ns()}", "customParameters": {"caller": caller}}}))
        for i in range(0, len(pcm), FRAME):
            payload = base64.b64encode(mulaw_encode(pcm[i:i + FRAME])).decode()
            ws.send_text(json.dumps({"event": "media", "media": {"payload": payload}}))
        ws.send_text(json.dumps({"event": "stop"}))


def latest_call(client: TestClient, wait_for_verdict: bool = True) -> dict:
    for _ in range(40):
        calls = client.get("/api/calls").json()
        if calls and calls[0]["status"] == "ended" and (calls[0]["verdict"] or not wait_for_verdict):
            return calls[0]
        time.sleep(0.1)
    return client.get("/api/calls").json()[0]


@pytest.fixture
def client(monkeypatch):
    store._calls.clear()
    sent = []
    monkeypatch.setattr(alerts, "send_alert", lambda to, text: sent.append((to, text)) or "logged")
    c = TestClient(app)
    c.sent = sent
    return c


def use(detector):
    app.state.detector = detector


def test_webhook_returns_twiml_with_stream_and_caller(client):
    r = client.post("/voice/incoming", data={"From": "+919876543210", "CallSid": "CA1"})
    assert r.status_code == 200
    assert r.headers["content-type"].startswith("text/xml")
    body = r.text
    assert "<Stream" in body and "wss://testserver/media" in body
    assert 'name="caller"' in body and "+919876543210" in body
    assert "<Say>" in body and "<Pause" in body


def test_webhook_escapes_odd_caller_value(client):
    r = client.post("/voice/incoming", data={"From": 'x"><evil/>', "CallSid": "CA2"})
    assert "<evil/>" not in r.text


def test_ai_voice_gives_ai_verdict_and_alert(client):
    use(MockDetector(0.92))
    stream(client, speechlike(12))
    call = latest_call(client)
    assert call["verdict"] == "ai"
    assert call["label"] == "Likely AI voice"
    assert call["windows"] >= 2
    assert call["seconds_heard"] == pytest.approx(12, abs=0.1)
    assert client.sent and client.sent[0][0] == "+911111111111"
    assert "AI-made" in client.sent[0][1]


def test_human_voice_gives_human_verdict(client):
    use(MockDetector(0.05))
    stream(client, speechlike(12))
    assert latest_call(client)["verdict"] == "human"


def test_middle_score_gives_not_sure(client):
    use(MockDetector(0.55))
    stream(client, speechlike(12))
    assert latest_call(client)["verdict"] == "unsure"


def test_silence_is_skipped_and_gives_no_verdict(client):
    use(MockDetector(0.99))
    stream(client, np.zeros(8000 * 12, dtype=np.int16))
    call = latest_call(client, wait_for_verdict=False)
    assert call["verdict"] is None
    assert call["windows"] == 0 and call["silent_windows"] >= 2
    assert not client.sent


def test_short_call_gets_no_verdict(client):
    use(MockDetector(0.99))
    stream(client, speechlike(3))
    call = latest_call(client, wait_for_verdict=False)
    assert call["verdict"] is None


def test_alert_sent_once_per_verdict_not_per_window(client):
    use(MockDetector(0.9))
    stream(client, speechlike(20))
    latest_call(client)
    assert len(client.sent) == 1


def test_detector_error_does_not_crash_the_call(client):
    class Broken(MockDetector):
        def score(self, audio):
            raise RuntimeError("model down")

    use(Broken())
    stream(client, speechlike(8))
    call = latest_call(client, wait_for_verdict=False)
    assert call["status"] == "ended"
    assert call["errors"] >= 1 and call["verdict"] is None


def test_config_and_health_report_mock(client):
    use(MockDetector(0.5))
    assert client.get("/health").json() == {"ok": True, "detector": "mock", "mock": True}
    cfg = client.get("/api/config").json()
    assert cfg["mock"] is True and cfg["ai_above"] == 0.7 and cfg["human_below"] == 0.4


def test_dashboard_page_loads(client):
    r = client.get("/")
    assert r.status_code == 200 and "Voice Shield Live" in r.text
