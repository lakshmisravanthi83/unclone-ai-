"""One live call: collect audio, cut it into windows, score each window, decide the verdict.

Audio flow:
  20 ms mu-law frames -> 8 kHz buffer -> 4 second windows every 2 seconds
  -> 16 kHz float -> skip if silent -> detector (in a thread) -> running score -> verdict -> alert
"""

import asyncio
import logging
import os
import time

import numpy as np

from . import alerts
from .audio import TWILIO_RATE, mulaw_decode, rms, to_detector_audio
from .detectors import Detector
from .state import CallState
from .verdict import MESSAGES, ScoreTracker, Thresholds, verdict_for

log = logging.getLogger("voice_shield.session")

# DetectifAI needs a recording longer than 4 seconds, so its window is 5 seconds.
WINDOW_S = int(os.getenv("WINDOW_SECONDS") or (5 if os.getenv("DETECTOR", "").lower() == "detectifai" else 4))
# How often a new window is scored. A bigger number means fewer API calls (saves DetectifAI credits).
HOP_S = int(os.getenv("HOP_SECONDS", "2"))
WINDOW = WINDOW_S * TWILIO_RATE
HOP = HOP_S * TWILIO_RATE


class CallSession:
    def __init__(self, call: CallState, detector: Detector, thresholds: Thresholds, silence_rms: float | None = None):
        self.call = call
        self.detector = detector
        self.thresholds = thresholds
        self.silence_rms = float(os.getenv("SILENCE_RMS", "0.01")) if silence_rms is None else silence_rms
        self.tracker = ScoreTracker()
        self._shown_sum = 0.0  # for the average percentage shown to the user (same number on the dashboard)
        self._buf = np.zeros(0, dtype=np.int16)
        self._queue: asyncio.Queue = asyncio.Queue(maxsize=4)
        self._worker: asyncio.Task | None = None
        # A verdict must hold for this many windows in a row before it is shown and sent (stops flip-flopping).
        self.stable_windows = int(os.getenv("VERDICT_STABLE_WINDOWS", "3"))
        # At most one alert in this many seconds.
        self.alert_cooldown = float(os.getenv("ALERT_COOLDOWN_S", "30"))
        self._candidate: str | None = None
        self._candidate_count = 0
        self._last_alert_at: float | None = None

    def start(self) -> None:
        self.call.add_event("Voice Shield joined the call")
        self._worker = asyncio.create_task(self._run())

    def feed(self, mulaw: bytes) -> None:
        """Called for every 20 ms frame. Cheap: only decodes and cuts windows."""
        pcm = mulaw_decode(mulaw)
        self.call.seconds_heard += len(pcm) / TWILIO_RATE
        self._buf = np.concatenate([self._buf, pcm])
        while len(self._buf) >= WINDOW:
            window = self._buf[:WINDOW].copy()
            self._buf = self._buf[HOP:]
            try:
                self._queue.put_nowait(window)
            except asyncio.QueueFull:
                self.call.dropped_windows += 1

    async def close(self) -> None:
        """Finish scoring what is already queued, then stop."""
        if self._worker is None:
            return
        try:
            await asyncio.wait_for(self._queue.put(None), timeout=5)
            await asyncio.wait_for(self._worker, timeout=30)
        except (asyncio.TimeoutError, asyncio.CancelledError):
            self._worker.cancel()

    async def _run(self) -> None:
        while True:
            window = await self._queue.get()
            if window is None:
                return
            try:
                await self._process(window)
            except Exception:  # keep listening even if one window fails
                log.exception("Window failed")
                self.call.errors += 1

    async def _process(self, window8k: np.ndarray) -> None:
        call = self.call
        audio = to_detector_audio(window8k)
        if rms(audio) < self.silence_rms:
            call.silent_windows += 1
            return
        try:
            scorer = getattr(self.detector, "score_with_raw", None)
            if scorer is not None:
                score, shown = await asyncio.to_thread(scorer, audio)
            else:
                score = await asyncio.to_thread(self.detector.score, audio)
                shown = score
        except Exception as e:
            call.errors += 1
            call.add_event(f"Detector error: {e}")
            return
        running = self.tracker.add(score)
        self._shown_sum += min(max(float(shown), 0.0), 1.0)
        call.ai_percent = round(self._shown_sum / (call.windows + 1) * 100)
        call.windows += 1
        call.last_score = score
        call.score = running
        if not self.tracker.ready:
            return
        verdict = verdict_for(running, self.thresholds)
        if verdict == self._candidate:
            self._candidate_count += 1
        else:
            self._candidate, self._candidate_count = verdict, 1
        if verdict == call.verdict or self._candidate_count < self.stable_windows:
            return
        call.verdict = verdict
        call.add_event(f"Verdict: {verdict} (score {running:.2f})")
        now = time.monotonic()
        if self._last_alert_at is not None and now - self._last_alert_at < self.alert_cooldown:
            call.add_event("Alert held back (sent one a moment ago)")
            return
        self._last_alert_at = now
        text = MESSAGES[verdict] + (
            f"\n\nAverage so far ({call.windows} checks): {call.ai_percent}% AI-like, {100 - call.ai_percent}% human-like."
        )
        call.alert_status = await asyncio.to_thread(alerts.send_alert, call.caller, text)
