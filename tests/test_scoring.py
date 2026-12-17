import numpy as np
import pytest
from scipy.io import wavfile

from app.audio import load_audio_8k, load_audio_float, load_wav_8k
from app.detectors import MockDetector
from app.scoring import score_audio16k, score_pcm
from tests.test_flow import speechlike


def test_ai_clip_gets_ai_verdict_and_expected_window_count():
    r = score_pcm(speechlike(12), MockDetector(0.9))
    assert r.verdict == "ai"
    assert len(r.window_scores) == 5  # 4 s windows every 2 s over 12 s
    assert r.final == pytest.approx(0.9)
    assert r.silent == 0


def test_human_clip_gets_human_verdict():
    assert score_pcm(speechlike(12), MockDetector(0.1)).verdict == "human"


def test_silent_clip_has_no_verdict():
    r = score_pcm(np.zeros(8000 * 12, dtype=np.int16), MockDetector(0.99))
    assert r.verdict is None and r.final is None
    assert r.silent == 5 and r.scored == []


def test_short_clip_has_no_windows():
    r = score_pcm(speechlike(3), MockDetector(0.99))
    assert r.window_scores == [] and r.verdict is None


def test_phone_flag_changes_audio_but_not_window_count():
    a = score_pcm(speechlike(10), MockDetector(0.5), phone=True)
    b = score_pcm(speechlike(10), MockDetector(0.5), phone=False)
    assert len(a.window_scores) == len(b.window_scores)


def test_full_band_scoring_uses_same_windows_and_keeps_16k():
    seen = []

    class Spy(MockDetector):
        def score(self, audio):
            seen.append(len(audio))
            return 0.9

    audio = np.random.default_rng(1).standard_normal(16000 * 12).astype(np.float32) * 0.1
    r = score_audio16k(audio, Spy(0.9))
    assert len(r.window_scores) == 5 and r.verdict == "ai"
    assert set(seen) == {4 * 16000}  # 4 second windows at 16 kHz, nothing reduced to 8 kHz first


def test_loudness_is_recorded_for_every_window_including_silent_ones():
    r = score_pcm(np.zeros(8000 * 8, dtype=np.int16), MockDetector(0.5))
    assert len(r.window_rms) == len(r.window_scores) == 3
    assert all(v == 0.0 for v in r.window_rms)


def test_load_audio_float_keeps_requested_rate(tmp_path):
    rate = 44100
    t = np.arange(rate) / rate
    path = tmp_path / "tone.wav"
    wavfile.write(path, rate, (8000 * np.sin(2 * np.pi * 300 * t)).astype(np.int16))
    x = load_audio_float(str(path), 16000)
    assert x.dtype == np.float32 and len(x) == pytest.approx(16000, abs=2)


def test_load_wav_resamples_to_8k_and_handles_stereo(tmp_path):
    rate = 44100
    t = np.arange(rate) / rate
    mono = (8000 * np.sin(2 * np.pi * 300 * t)).astype(np.int16)
    path = tmp_path / "stereo.wav"
    wavfile.write(path, rate, np.stack([mono, mono], axis=1))
    pcm = load_wav_8k(str(path))
    assert pcm.dtype == np.int16
    assert len(pcm) == pytest.approx(8000, abs=2)


def test_load_gives_friendly_error_for_non_audio(tmp_path):
    bad = tmp_path / "bad.wav"
    bad.write_bytes(b"this is not audio")
    with pytest.raises(ValueError, match="WAV or MP3"):
        load_audio_8k(str(bad))


def test_load_reads_other_formats_through_soundfile(tmp_path):
    sf = pytest.importorskip("soundfile")
    rate = 22050
    t = np.arange(rate) / rate
    x = (0.3 * np.sin(2 * np.pi * 300 * t)).astype(np.float32)
    path = tmp_path / "tone.flac"
    sf.write(str(path), x, rate)
    pcm = load_audio_8k(str(path))
    assert len(pcm) == pytest.approx(8000, abs=2)
    assert np.abs(pcm).max() > 5000
