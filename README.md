# Voice Shield Live

Checks a live phone call for AI-made voices.

When someone on a call asks for money, the user taps a link and Voice Shield rings their phone. The user
accepts it and merges it into the call. Voice Shield listens to the call, scores the voice with a deepfake
detector, and sends the user a verdict and advice. See `docs/PHONE_SETUP.md`.

This is the server. It receives live call audio from Twilio, cuts it into 4 second windows, scores each
window, keeps a smoothed running score, decides a verdict, and sends an alert.

## Roadmap

| Step | What | Status |
|---|---|---|
| 1 | Server, scoring, verdicts, alerts, dashboard, call simulator | Built. Tested with a simulated call and a mock detector |
| 2 | Run the real free detector on real voices and tune the thresholds | Tool built (`tools/score_clips.py`). You run it on your clips |
| 3 | Twilio number, public tunnel, first real call | Code built and tested with fakes. You set up the accounts: `docs/PHONE_SETUP.md` |
| 4 | Alerts to your phone | Telegram built (free). WhatsApp and SMS code exists but Twilio trials restrict them |
| 5 | The alert when any call comes in | Server side built (`/event/incoming-call`). Android automation app does the trigger |
| 6 | DetectifAI detector, Hindi messages, polish and demo | Not started |

## Setup (Windows PowerShell)

```
cd voice-shield-live
python -m venv .venv
.venv\Scripts\activate
pip install -r requirements-dev.txt
python -m pytest -q
```

You should see `22 passed`.

## Try it with no phone and no model (mock detector)

Terminal 1:
```
$env:DETECTOR="mock"; $env:MOCK_SCORE="0.9"
python -m uvicorn app.main:app --port 8000
```
Terminal 2 (any WAV file works):
```
python tools/simulate_call.py some_clip.wav --speed 0
```
Open http://localhost:8000. The page shows a MOCK banner, because those scores are fixed test values and not real detection.

## Step 2: the real detector

Audio files can be WAV or MP3 (also FLAC and OGG). MP3 is lossy, so WAV is better when you have a choice,
but MP3 is fine for a first look. Put your clips in the project folder, then:

```
pip install -r requirements-detector.txt
$env:DETECTOR="huggingface"
python tools/score_clips.py my_voice.wav tts_voice.wav
```

The first run downloads the model (about 380 MB). By default the tool squeezes each clip to phone quality
(8 kHz mu-law) before scoring, the way a real call would sound. Two other modes help find out why a clip
scores badly:

| Option | What the detector hears |
|---|---|
| (none) | Phone quality: 8 kHz and mu-law, exactly what Twilio sends |
| `--narrow` | 8 kHz, without the mu-law step |
| `--full-band` | True 16 kHz, nothing removed |

If a mode that keeps more of the sound gives much better scores, the narrow phone line is the problem.
To try a different Hugging Face model, set `HF_MODEL` (for example `$env:HF_MODEL="name/of-model"`).

For each clip it prints one score and one loudness number per 4 second window, then a final table. Use:
- Several clips of your own voice (should score low).
- Several text-to-speech clips (should score high).

Write down the final score for each clip. Then set `AI_ABOVE` and `HUMAN_BELOW` so the verdicts match what you know.
If the labels look reversed (your voice scores high, the AI clip low), set `FAKE_LABEL` to the model's other label.

To watch a clip go through the full server and dashboard, start the server with `DETECTOR=huggingface`
and run `python tools/simulate_call.py my_voice.wav --speed 0`.

Voice rule: use only your own voice, or voices recorded with the speaker's permission.

## Settings

Copy `.env.example` to `.env`, then start the server with:
```
python -m uvicorn app.main:app --port 8000 --env-file .env
```

## How the pieces fit

```
Call comes in (user + caller)
  /event/incoming-call  -> Telegram: "tap to add Voice Shield"      (fired by an Android automation)
  user taps the link -> /add -> "Call me now" -> Twilio rings the user
  user taps Hold and accept, then Merge calls
        |
Twilio --POST /voice/incoming--> TwiML: start stream, say "checking this call", stay on the line
        |
Twilio Media Streams --WebSocket /media--> 20 ms mu-law frames, 8 kHz
        |
app/session.py   4 s windows every 2 s -> skip silence -> detector -> smoothed score -> verdict
        |
app/alerts.py    Telegram (or WhatsApp / SMS) message with the verdict
        |
app/static       dashboard at /

The user can also dial the Voice Shield number themselves if the Twilio number is reachable from their phone.
```

| File | Job |
|---|---|
| `app/main.py` | Webhook, WebSocket, dashboard and API routes |
| `app/session.py` | One live call: windows, scoring, verdict, alert |
| `app/audio.py` | mu-law decoding, resampling, loudness |
| `app/detectors.py` | Detectors: Hugging Face, mock, DetectifAI placeholder |
| `app/verdict.py` | Thresholds, messages, running score |
| `app/alerts.py` | Sends the alert (log, Telegram, WhatsApp, SMS) |
| `app/phone.py` | Makes Twilio ring the user's phone |
| `app/scoring.py` | Scores a whole clip (used by `tools/score_clips.py`) |
| `docs/PHONE_SETUP.md` | Step-by-step phone, Twilio, Telegram and tunnel setup |
| `app/envcheck.py` | Finds mistakes in `.env` (duplicate names, empty values, wrong encoding) |
| `tools/check_env.py` | Runs that check: `python tools/check_env.py` |
| `tools/simulate_call.py` | Streams a WAV file like Twilio would |

## Known limits

- Not tested yet against real Twilio, Telegram or a real phone call. Those parts are tested only with fakes.
- The Hugging Face detector scored real human voice clips unreliably (it flipped between 0 and 1). Use it to test
  the plumbing, not to judge accuracy. The hackathon gives a DetectifAI key for the real detector.
- A second incoming call needs call waiting on the SIM (otherwise Twilio sees `busy`). The user can also dial the Voice Shield number during a call.
- Anyone who knows the Voice Shield number can start a session by dialling it (no Twilio signature check yet).
- Whether merging works depends on the phone plan and carrier. Test it on your SIM first.
- After a merge, the audio has both the user and the caller in it. Detection may be worse on that mix.
- A call shorter than about 6 seconds of speech gets no verdict.
- Calls are recorded only as numbers (scores and events) in memory. No audio is saved. Restarting the server clears the history.
- There is no check that requests really come from Twilio. Add one before sharing the URL publicly.
- If you submit this project to the Unclone hackathon, rule 5.1 says work built before 16 October cannot be presented as hackathon work.
