"""Score audio clips (WAV or MP3) the way the server would, and print a table.

    python tools/score_clips.py me.wav ai.mp3                # phone quality: 8 kHz and mu-law (what a real call is)
    python tools/score_clips.py me.wav ai.mp3 --narrow       # 8 kHz but without the mu-law step
    python tools/score_clips.py me.wav ai.mp3 --full-band    # true 16 kHz, nothing removed

Compare the modes. If a mode that keeps more of the sound gives better scores, the narrow phone line is the problem.
Which detector runs depends on DETECTOR (default: huggingface). The first run downloads the model.
Use HF_MODEL=name/of-model to try a different Hugging Face model.
"""

import argparse
import os
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from app.audio import DETECTOR_RATE, load_audio_8k, load_audio_float  # noqa: E402
from app.detectors import get_detector  # noqa: E402
from app.scoring import score_audio16k, score_pcm  # noqa: E402
from app.verdict import LABELS, Thresholds  # noqa: E402


def main() -> None:
    p = argparse.ArgumentParser()
    p.add_argument("clips", nargs="+")
    mode = p.add_mutually_exclusive_group()
    mode.add_argument("--narrow", "--no-phone", dest="narrow", action="store_true",
                      help="8 kHz without the mu-law step")
    mode.add_argument("--full-band", action="store_true", help="true 16 kHz, nothing removed")
    args = p.parse_args()

    thresholds = Thresholds(
        ai_above=float(os.getenv("AI_ABOVE", "0.70")),
        human_below=float(os.getenv("HUMAN_BELOW", "0.40")),
    )
    detector = get_detector()
    quality = ("full band (16 kHz)" if args.full_band
               else "narrow band (8 kHz, no mu-law)" if args.narrow else "phone (8 kHz mu-law)")
    model = getattr(detector, "model_id", "")
    print(f"Detector: {detector.name} {model}" + ("  (MOCK: these scores are not real detection)" if detector.is_mock else ""))
    print(f"Quality: {quality}   AI above {thresholds.ai_above}, human below {thresholds.human_below}\n")

    rows = []
    for path in args.clips:
        try:
            if args.full_band:
                r = score_audio16k(load_audio_float(path, DETECTOR_RATE), detector, thresholds)
            else:
                r = score_pcm(load_audio_8k(path), detector, thresholds, phone=not args.narrow)
        except (ValueError, OSError) as e:
            print(f"{path}: {e}\n")
            continue
        print(f"Scoring {path} ...")
        scores = " ".join("  -" if s is None else f"{s:.2f}" for s in r.window_scores) or "(clip too short)"
        loud = " ".join(f"{int(round(v * 1000)):>4}" for v in r.window_rms)
        print(f"  score:     {scores}   (- = silent)")
        print(f"  loudness:  {loud}   (rms x 1000; low = quiet or pauses)\n")
        rows.append((Path(path).name, r))

    if not rows:
        return
    width = max(len(name) for name, _ in rows + [("file", None)]) + 2
    print(f"{'file'.ljust(width)}{'seconds':>8}{'windows':>9}{'silent':>8}{'average':>9}{'final':>8}  verdict")
    for name, r in rows:
        scored = r.scored
        avg = f"{sum(scored) / len(scored):.2f}" if scored else "-"
        final = "-" if r.final is None else f"{r.final:.2f}"
        verdict = LABELS[r.verdict] if r.verdict else "no verdict (not enough speech)"
        print(f"{name.ljust(width)}{r.seconds:>8.1f}{len(scored):>9}{r.silent:>8}{avg:>9}{final:>8}  {verdict}")


if __name__ == "__main__":
    main()
