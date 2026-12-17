"""Score a whole clip the same way the server scores a live call.

Used by tools/score_clips.py to see what scores your real and AI clips get, so you can set the thresholds.

Three ways to score a clip:
  score_pcm(..., phone=True)    8 kHz mu-law, exactly what Twilio sends (default)
  score_pcm(..., phone=False)   8 kHz without the mu-law step (still narrow band)
  score_audio16k(...)           true full band, 16 kHz, nothing removed
"""

import os
from dataclasses import dataclass, field

import numpy as np

from .audio import DETECTOR_RATE, mulaw_decode, mulaw_encode, rms, to_detector_audio
from .detectors import Detector
from .session import HOP, HOP_S, WINDOW, WINDOW_S
from .verdict import ScoreTracker, Thresholds, verdict_for


@dataclass
class ClipResult:
    seconds: float
    window_scores: list = field(default_factory=list)  # None marks a silent window
    window_rms: list = field(default_factory=list)  # loudness of every window, 0 to 1
    final: float | None = None  # smoothed score, same as the server's running score
    verdict: str | None = None

    @property
    def scored(self) -> list[float]:
        return [s for s in self.window_scores if s is not None]

    @property
    def silent(self) -> int:
        return sum(1 for s in self.window_scores if s is None)


def _score_windows(windows, seconds, detector, thresholds, silence_rms) -> ClipResult:
    """`windows` yields 16 kHz float32 arrays, one per 4 second window."""
    thresholds = thresholds or Thresholds()
    silence_rms = float(os.getenv("SILENCE_RMS", "0.01")) if silence_rms is None else silence_rms
    result = ClipResult(seconds=seconds)
    tracker = ScoreTracker()
    for audio in windows:
        level = rms(audio)
        result.window_rms.append(level)
        if level < silence_rms:
            result.window_scores.append(None)
            continue
        score = detector.score(audio)
        result.window_scores.append(score)
        tracker.add(score)
    if tracker.value is not None:
        result.final = tracker.value
        if tracker.ready:
            result.verdict = verdict_for(tracker.value, thresholds)
    return result


def score_pcm(
    pcm8k: np.ndarray,
    detector: Detector,
    thresholds: Thresholds | None = None,
    silence_rms: float | None = None,
    phone: bool = True,
) -> ClipResult:
    if phone:
        pcm8k = mulaw_decode(mulaw_encode(pcm8k))
    windows = (to_detector_audio(pcm8k[s:s + WINDOW]) for s in range(0, len(pcm8k) - WINDOW + 1, HOP))
    return _score_windows(windows, len(pcm8k) / 8000, detector, thresholds, silence_rms)


def score_audio16k(
    audio: np.ndarray,
    detector: Detector,
    thresholds: Thresholds | None = None,
    silence_rms: float | None = None,
) -> ClipResult:
    """Full-band scoring. Same windows as the server, but the audio is never reduced to 8 kHz."""
    win = WINDOW_S * DETECTOR_RATE
    hop = HOP_S * DETECTOR_RATE
    windows = (audio[s:s + win] for s in range(0, len(audio) - win + 1, hop))
    return _score_windows(windows, len(audio) / DETECTOR_RATE, detector, thresholds, silence_rms)
