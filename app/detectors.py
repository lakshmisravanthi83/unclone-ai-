"""Voice detectors. Every detector turns 16 kHz float32 audio into a score from 0 to 1.

The score is the probability that the voice is AI-made.

To use the DetectifAI API set DETECTOR=detectifai and DETECTIFAI_API_KEY in .env.
"""

import os
import re
import threading

import numpy as np

DEFAULT_MODEL = "MelodyMachine/Deepfake-audio-detection-V2"


class Detector:
    name = "base"
    is_mock = False

    def score(self, audio: np.ndarray) -> float:  # pragma: no cover - interface
        raise NotImplementedError

    def score_with_raw(self, audio: np.ndarray) -> tuple[float, float]:
        """(score used for the verdict, score shown to the user as the AI percentage).

        Most detectors use the same number for both. DetectifAI adjusts the first one to follow its verdict,
        so the second one keeps the plain score it returned.
        """
        value = self.score(audio)
        return value, value

    def warm_up(self) -> None:
        """Load whatever is slow to load, so the first real call is not delayed. Does nothing by default."""


class MockDetector(Detector):
    """For tests only. Returns a fixed score. The dashboard shows a MOCK banner when this is used."""

    name = "mock"
    is_mock = True

    def __init__(self, value: float = 0.5):
        self.value = value

    def score(self, audio: np.ndarray) -> float:
        return self.value


def guess_fake_label(labels: list[str]) -> str:
    """Pick the model label that most likely means 'AI-made'."""
    fake_words = {"fake", "spoof", "spoofed", "ai", "synthetic", "deepfake", "generated"}
    real_words = {"real", "bonafide", "human", "genuine", "authentic", "original"}
    for lab in labels:
        if set(re.findall(r"[a-z]+", lab.lower())) & fake_words:
            return lab
    if len(labels) == 2:
        for lab in labels:
            if not set(re.findall(r"[a-z]+", lab.lower())) & real_words:
                return lab
    return labels[0]


class HuggingFaceDetector(Detector):
    """Free local model from Hugging Face. Good for building and testing without any API key."""

    name = "huggingface"

    def __init__(self, model_id: str | None = None, fake_label: str | None = None):
        self.model_id = model_id or os.getenv("HF_MODEL", DEFAULT_MODEL)
        self.fake_label = fake_label or os.getenv("FAKE_LABEL") or None
        self._pipe = None
        self._lock = threading.Lock()

    def _load(self):
        if self._pipe is None:
            from transformers import pipeline  # imported late so tests do not need torch

            self._pipe = pipeline("audio-classification", model=self.model_id)
        return self._pipe

    def warm_up(self) -> None:
        """Load the model and score one second of quiet audio. The first load takes a while."""
        self.score(np.zeros(16000, dtype=np.float32))

    def score(self, audio: np.ndarray) -> float:
        with self._lock:
            pipe = self._load()
            out = pipe({"raw": audio, "sampling_rate": 16000}, top_k=None)
        by_label = {o["label"]: float(o["score"]) for o in out}
        label = self.fake_label if self.fake_label in by_label else guess_fake_label(list(by_label))
        return by_label[label]


class DetectifAIDetector(Detector):
    """DetectifAI deepfake detection API: POST /v1/deepfake/detect, multipart field `file`.

    The API wants a recording longer than 4 seconds, so run with WINDOW_SECONDS=5 (set automatically
    when DETECTOR=detectifai). It answers with a verdict (real, fake, not_sure) and a score from 0 to 1.
    We follow the verdict, as their docs advise, and turn it into a score that our thresholds understand:
      fake      -> at least 0.75 (above AI_ABOVE, so the call is flagged)
      real      -> at most 0.30 (below HUMAN_BELOW)
      not_sure  -> 0.50 (in between, so no verdict is forced)
    """

    name = "detectifai"
    DEFAULT_URL = "https://platform.detectif.ai/v1/deepfake/detect"

    def __init__(self):
        self.url = os.getenv("DETECTIFAI_URL") or self.DEFAULT_URL
        self.key = os.getenv("DETECTIFAI_API_KEY") or os.getenv("DETECTIF_API_KEY")
        if not self.key:
            raise RuntimeError("Set DETECTIFAI_API_KEY in .env (the key that starts with dtf_live_).")
        self.timeout = float(os.getenv("DETECTIFAI_TIMEOUT", "8"))
        self.last_request_id = None

    def warm_up(self) -> None:
        """No test request (it would use credits). Just say which key is in use, by its last 4 characters."""
        import logging

        source = "DETECTIFAI_API_KEY" if os.getenv("DETECTIFAI_API_KEY") else "DETECTIF_API_KEY"
        logging.getLogger("voice_shield").info(
            "DetectifAI key in use: ending ...%s (from %s, %d characters). Address: %s",
            self.key[-4:], source, len(self.key), self.url,
        )

    @staticmethod
    def _wav_bytes(audio: np.ndarray) -> bytes:
        import io

        import soundfile as sf

        buf = io.BytesIO()
        sf.write(buf, audio, 16000, format="WAV", subtype="PCM_16")
        return buf.getvalue()

    def _post(self, wav: bytes) -> dict:
        import json
        import urllib.error
        import urllib.request
        import uuid

        boundary = uuid.uuid4().hex
        body = (
            f"--{boundary}\r\nContent-Disposition: form-data; name=\"file\"; filename=\"clip.wav\"\r\n"
            f"Content-Type: audio/wav\r\n\r\n"
        ).encode() + wav + f"\r\n--{boundary}--\r\n".encode()
        req = urllib.request.Request(
            self.url, data=body, method="POST",
            headers={
                "Authorization": f"Bearer {self.key}",
                "Idempotency-Key": str(uuid.uuid4()),
                "Content-Type": f"multipart/form-data; boundary={boundary}",
            },
        )
        try:
            with urllib.request.urlopen(req, timeout=self.timeout) as resp:
                return json.load(resp)
        except urllib.error.HTTPError as e:
            detail = e.read()[:300].decode("utf-8", "replace")
            raise RuntimeError(f"DetectifAI HTTP {e.code}: {detail}") from None

    def score_with_raw(self, audio: np.ndarray) -> tuple[float, float]:
        data = self._post(self._wav_bytes(audio))
        self.last_request_id = data.get("request_id")
        result = data["result"]
        verdict = result.get("verdict")
        raw = min(max(float(result.get("score", 0.5)), 0.0), 1.0)
        if verdict == "fake":
            return max(raw, 0.75), raw
        if verdict == "real":
            return min(raw, 0.30), raw
        return 0.50, raw  # not_sure, or anything unexpected

    def score(self, audio: np.ndarray) -> float:
        return self.score_with_raw(audio)[0]


def get_detector(name: str | None = None) -> Detector:
    name = (name or os.getenv("DETECTOR", "huggingface")).lower()
    if name == "mock":
        return MockDetector(float(os.getenv("MOCK_SCORE", "0.5")))
    if name == "huggingface":
        return HuggingFaceDetector()
    if name == "detectifai":
        return DetectifAIDetector()
    raise ValueError(f"Unknown detector: {name}")
