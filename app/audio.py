"""Audio helpers.

Twilio Media Streams send 8 kHz, 8-bit mu-law audio in 20 ms frames (160 bytes).
Detectors want 16 kHz float32 in the range -1..1.

The mu-law code is written with numpy because Python 3.13 removed `audioop`.
"""

from fractions import Fraction

import numpy as np
from scipy.io import wavfile
from scipy.signal import resample_poly

MULAW_BIAS = 0x84
MULAW_CLIP = 32635
TWILIO_RATE = 8000
DETECTOR_RATE = 16000

# exponent = floor(log2(n)) for n in 1..255 (index 0 is unused but kept as 0)
_EXP_LUT = np.array([0] + [i.bit_length() - 1 for i in range(1, 256)], dtype=np.int32)


def mulaw_decode(data: bytes) -> np.ndarray:
    """G.711 mu-law bytes -> int16 PCM."""
    u = (~np.frombuffer(data, dtype=np.uint8)).astype(np.int32)
    sign = u & 0x80
    exponent = (u >> 4) & 0x07
    mantissa = u & 0x0F
    t = ((mantissa << 3) + MULAW_BIAS) << exponent
    pcm = np.where(sign != 0, MULAW_BIAS - t, t - MULAW_BIAS)
    return pcm.astype(np.int16)


def mulaw_encode(pcm: np.ndarray) -> bytes:
    """int16 PCM -> G.711 mu-law bytes. Used by the call simulator and the tests."""
    s = pcm.astype(np.int32)
    sign = np.where(s < 0, 0x80, 0)
    s = np.minimum(np.abs(s), MULAW_CLIP) + MULAW_BIAS
    exponent = _EXP_LUT[s >> 7]
    mantissa = (s >> (exponent + 3)) & 0x0F
    out = ~(sign | (exponent << 4) | mantissa) & 0xFF
    return out.astype(np.uint8).tobytes()


def to_detector_audio(pcm8k: np.ndarray) -> np.ndarray:
    """int16 PCM at 8 kHz -> float32 at 16 kHz in -1..1."""
    x = pcm8k.astype(np.float32) / 32768.0
    return resample_poly(x, 2, 1).astype(np.float32)


def _read_audio(path: str) -> tuple[np.ndarray, int]:
    """Read an audio file into float32 samples and a sample rate.

    soundfile reads WAV, MP3, FLAC and OGG. If it is not installed, plain WAV files still work through scipy.
    """
    try:
        import soundfile as sf
    except ImportError:
        sf = None
    if sf is not None:
        data, rate = sf.read(path, dtype="float32")
        return data, rate
    if not str(path).lower().endswith(".wav"):
        raise ValueError("Reading files other than WAV needs soundfile. Run: pip install soundfile")
    rate, data = wavfile.read(path)
    if data.dtype == np.int16:
        data = data.astype(np.float32) / 32768.0
    elif data.dtype == np.int32:
        data = data.astype(np.float32) / 2147483648.0
    elif data.dtype == np.uint8:
        data = (data.astype(np.float32) - 128.0) / 128.0
    else:
        data = data.astype(np.float32)
    return data, rate


def load_audio_float(path: str, target_rate: int) -> np.ndarray:
    """Read a WAV or MP3 file as mono float32 in -1..1 at the given sample rate."""
    try:
        data, rate = _read_audio(path)
    except Exception as e:
        raise ValueError(f"Could not read {path} ({e}). Use a WAV or MP3 file.") from e
    if data.ndim > 1:
        data = data.mean(axis=1)
    if rate != target_rate:
        ratio = Fraction(target_rate, rate).limit_denominator(1000)
        data = resample_poly(data, ratio.numerator, ratio.denominator)
    return np.clip(data, -1, 1).astype(np.float32)


def load_audio_8k(path: str) -> np.ndarray:
    """Read a WAV or MP3 file and return int16 mono PCM at 8 kHz, the sample rate of a phone call."""
    x = load_audio_float(path, TWILIO_RATE)
    return (x * 32767).astype(np.int16)


load_wav_8k = load_audio_8k  # old name, kept so older scripts keep working


def rms(x: np.ndarray) -> float:
    """Loudness of a float audio array. Used to skip silence."""
    if x.size == 0:
        return 0.0
    return float(np.sqrt(np.mean(np.square(x, dtype=np.float64))))
