"""A flickering detector must not send an alert for every window."""

import asyncio

import numpy as np

from app import alerts
from app.session import CallSession
from app.state import CallState
from app.verdict import Thresholds


class Scripted:
    is_mock = True
    name = "scripted"

    def __init__(self, scores):
        self.scores = list(scores)

    def score(self, audio):
        return self.scores.pop(0)


def run(scores, monkeypatch, cooldown="30"):
    monkeypatch.setenv("ALERT_COOLDOWN_S", cooldown)
    sent = []
    monkeypatch.setattr(alerts, "send_alert", lambda to, text: sent.append(text) or "sent")
    call = CallState(call_sid="CAx", caller="+911")
    s = CallSession(call, Scripted(scores), Thresholds(), silence_rms=0.0)
    loud = (np.random.RandomState(1).randn(32000) * 3000).astype(np.int16)

    async def go():
        for _ in scores:
            await s._process(loud)

    asyncio.run(go())
    return call, sent


def test_flicker_sends_at_most_one_alert(monkeypatch):
    call, sent = run([0.9, 0.5, 0.9, 0.5, 0.9, 0.5, 0.9, 0.5, 0.9, 0.5], monkeypatch)
    assert len(sent) <= 1


def test_steady_ai_sends_one_alert(monkeypatch):
    call, sent = run([0.95] * 8, monkeypatch)
    assert len(sent) == 1 and call.verdict == "ai"


def test_real_change_after_cooldown_is_sent(monkeypatch):
    call, sent = run([0.95] * 6 + [0.05] * 12, monkeypatch, cooldown="0")
    assert len(sent) == 2 and call.verdict == "human"


def test_alert_text_shows_the_percentage(monkeypatch):
    call, sent = run([0.95] * 6, monkeypatch)
    assert "95% AI-like, 5% human-like" in sent[0]
    assert call.ai_percent == 95


def test_percentage_is_the_plain_average_of_all_checks(monkeypatch):
    call, sent = run([1.0, 1.0, 1.0, 0.0, 0.0, 0.0], monkeypatch)
    assert call.ai_percent == 50
