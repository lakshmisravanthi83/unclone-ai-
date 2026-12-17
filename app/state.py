"""In-memory record of calls, shown on the dashboard. Nothing is written to disk, and no audio is kept."""

import threading
import time
from dataclasses import dataclass, field

from .verdict import LABELS, MESSAGES


@dataclass
class CallState:
    call_sid: str
    stream_sid: str | None = None
    caller: str | None = None
    started_at: float = field(default_factory=time.time)
    ended_at: float | None = None
    status: str = "listening"  # listening, ended
    seconds_heard: float = 0.0
    windows: int = 0  # windows that were scored
    silent_windows: int = 0  # windows skipped because nobody was speaking
    dropped_windows: int = 0  # windows skipped because the detector was too slow
    errors: int = 0
    last_score: float | None = None
    score: float | None = None  # running (smoothed) score
    ai_percent: int | None = None  # running AI-voice percentage shown to the user (0 to 100)
    verdict: str | None = None
    alert_status: str | None = None
    events: list = field(default_factory=list)

    def add_event(self, text: str) -> None:
        self.events.append({"t": round(time.time() - self.started_at, 1), "text": text})
        self.events = self.events[-30:]

    def to_dict(self) -> dict:
        return {
            "call_sid": self.call_sid,
            "caller": self.caller,
            "started_at": self.started_at,
            "ended_at": self.ended_at,
            "status": self.status,
            "seconds_heard": round(self.seconds_heard, 1),
            "windows": self.windows,
            "silent_windows": self.silent_windows,
            "dropped_windows": self.dropped_windows,
            "errors": self.errors,
            "last_score": None if self.last_score is None else round(self.last_score, 3),
            "score": None if self.score is None else round(self.score, 3),
            "ai_percent": self.ai_percent,
            "verdict": self.verdict,
            "label": LABELS.get(self.verdict),
            "message": MESSAGES.get(self.verdict),
            "alert_status": self.alert_status,
            "events": self.events,
        }


class CallStore:
    def __init__(self, keep: int = 50):
        self._calls: dict[str, CallState] = {}
        self._lock = threading.Lock()
        self._keep = keep

    def start(self, call_sid: str, stream_sid: str | None, caller: str | None) -> CallState:
        with self._lock:
            call = CallState(call_sid=call_sid or f"local-{time.time():.0f}", stream_sid=stream_sid, caller=caller)
            self._calls[call.call_sid] = call
            while len(self._calls) > self._keep:
                self._calls.pop(next(iter(self._calls)))
            return call

    def finish(self, call: CallState) -> None:
        call.status = "ended"
        call.ended_at = time.time()
        call.add_event("Call ended")

    def list(self) -> list[dict]:
        with self._lock:
            calls = list(self._calls.values())
        return [c.to_dict() for c in sorted(calls, key=lambda c: c.started_at, reverse=True)]
