import numpy as np

from app.audio import mulaw_decode, mulaw_encode, rms, to_detector_audio


def test_silence_is_0xff():
    assert mulaw_encode(np.zeros(4, dtype=np.int16)) == b"\xff\xff\xff\xff"
    assert not mulaw_decode(b"\xff\xff").any()


def test_roundtrip_is_close():
    t = np.arange(8000) / 8000
    x = (12000 * np.sin(2 * np.pi * 440 * t)).astype(np.int16)
    y = mulaw_decode(mulaw_encode(x))
    # mu-law keeps about 13 bits of range; the error stays small relative to the signal
    err = np.abs(x.astype(np.int32) - y.astype(np.int32))
    assert err.max() < 600
    assert np.corrcoef(x, y)[0, 1] > 0.999


def test_sign_is_kept():
    y = mulaw_decode(mulaw_encode(np.array([-20000, 20000], dtype=np.int16)))
    assert y[0] < 0 < y[1]


def test_all_256_codes_decode_without_error():
    pcm = mulaw_decode(bytes(range(256)))
    assert pcm.shape == (256,)
    assert pcm.min() >= -32124 and pcm.max() <= 32124


def test_resample_doubles_length_and_scales_to_float():
    x = np.full(8000, 16384, dtype=np.int16)
    y = to_detector_audio(x)
    assert y.dtype == np.float32
    assert len(y) == 16000
    assert abs(float(np.median(y)) - 0.5) < 0.02


def test_rms():
    assert rms(np.zeros(10, dtype=np.float32)) == 0.0
    assert abs(rms(np.full(10, 0.5, dtype=np.float32)) - 0.5) < 1e-6
    assert rms(np.zeros(0, dtype=np.float32)) == 0.0
