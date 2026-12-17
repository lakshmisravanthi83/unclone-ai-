"""Voice Shield Live: the server Twilio talks to.

Endpoints
  POST /voice/incoming       Twilio calls this when a Voice Shield call is answered. Returns TwiML.
  WS   /media                Twilio streams the live call audio here.
  GET  /add?key=...          Page with a "Call me now" button. Voice Shield rings the user's phone.
  POST /add                  Does the ringing (the button on that page).
  GET  /event/incoming-call  For a phone automation: sends the "add Voice Shield" alert with a link.
  GET  /                     Dashboard (live view of calls and verdicts).
  GET  /api/calls            Call list as JSON.
  GET  /api/config           Detector name, thresholds.
  GET  /health

/add and /event/incoming-call need ?key= to match ADD_KEY. If ADD_KEY is not set they are switched off.
"""

import asyncio
import base64
import html
import json
import logging
import os
import secrets
import urllib.parse
from contextlib import asynccontextmanager
from pathlib import Path
from xml.sax.saxutils import quoteattr

from fastapi import FastAPI, Form, HTTPException, Request, WebSocket, WebSocketDisconnect
from fastapi.responses import FileResponse, HTMLResponse, Response

from . import alerts, people, phone
from .detectors import get_detector
from .session import CallSession
from .state import CallStore
from .verdict import Thresholds

logging.basicConfig(level=logging.INFO)
log = logging.getLogger("voice_shield")

STATIC = Path(__file__).parent / "static"
ANNOUNCEMENT = os.getenv("ANNOUNCEMENT", "Voice Shield is checking this call for A I voices.")

def log_settings() -> None:
    """One line per important setting at startup, so a wrong .env is visible straight away. Secrets are never printed."""
    key = os.getenv("ADD_KEY")
    log.info("ADD_KEY: %s", f"set ({len(key)} characters)" if key
             else "NOT SET, so /add and /event/incoming-call are switched off. Run: python tools/check_env.py")
    log.info("ALERT_CHANNEL: %s", os.getenv("ALERT_CHANNEL", "log"))
    log.info("PUBLIC_URL: %s", os.getenv("PUBLIC_URL") or "not set")
    phones = user_phones()
    log.info("USER_PHONE: %s", f"{len(phones)} number(s) set" if phones else "not set")
    log.info("PEOPLE: %s", f"{len(people.people())} person(s) with their own Telegram chat" if people.people() else "none (all alerts go to TELEGRAM_CHAT_ID)")


def user_phones() -> list[str]:
    """The user's own phone numbers from USER_PHONE. One number, or several separated by commas."""
    return [p.strip() for p in os.getenv("USER_PHONE", "").split(",") if p.strip()]


def allowed_phones() -> list[str]:
    """Every number Voice Shield may ring: the owner's USER_PHONE numbers and the people on the PEOPLE list."""
    out = list(user_phones())
    seen = {people.digits(p) for p in out}
    for d, (phone_text, _chat) in people.people().items():
        if d not in seen:
            out.append(phone_text)
            seen.add(d)
    return out


def dial_in_number() -> str:
    """The Voice Shield number the user can dial during a call. Empty when not configured."""
    return os.getenv("TWILIO_NUMBER", "").strip()


def point_number_at_server() -> None:
    """At startup, tell Twilio to send calls to the Voice Shield number to this server.

    Needed because the tunnel address changes every time cloudflared starts. Never stops the server from starting.
    Set SET_VOICE_URL=0 to switch it off.
    """
    base = os.getenv("PUBLIC_URL", "").rstrip("/")
    needed = ("TWILIO_ACCOUNT_SID", "TWILIO_AUTH_TOKEN", "TWILIO_NUMBER")
    if os.getenv("SET_VOICE_URL", "1") == "0" or not base or not all(os.getenv(n) for n in needed):
        log.info("Dial-in: not set up (needs PUBLIC_URL and the three TWILIO_ settings)")
        return
    try:
        number = phone.set_voice_url(f"{base}/voice/incoming")
        log.info("Dial-in: %s now sends calls to %s/voice/incoming", number, base)
    except Exception as e:
        log.warning("Dial-in: could not update the Twilio number (%s). Set its Voice URL by hand in the Twilio Console.",
                    type(e).__name__)


def warm_up_detector() -> None:
    """Load the detector before any call, so the first call is not stuck waiting for the model.

    The first load can take 10 to 60 seconds. Without this the first call's windows pile up and get dropped.
    """
    try:
        d = detector()
        log.info("Detector: %s. Loading it now, please wait...", d.name)
        d.warm_up()
        log.info("Detector ready. You can make calls now.")
    except Exception as e:
        log.warning("Detector could not be loaded (%s: %s). Calls will show errors until this is fixed.",
                    type(e).__name__, e)


@asynccontextmanager
async def lifespan(_app: FastAPI):
    log_settings()
    await asyncio.to_thread(point_number_at_server)
    await asyncio.to_thread(warm_up_detector)
    yield


app = FastAPI(title="Voice Shield Live", lifespan=lifespan)
store = CallStore()


def thresholds() -> Thresholds:
    return Thresholds(
        ai_above=float(os.getenv("AI_ABOVE", "0.70")),
        human_below=float(os.getenv("HUMAN_BELOW", "0.40")),
    )


def detector():
    """Created on first use. Tests can set app.state.detector before the first call."""
    if not hasattr(app.state, "detector"):
        app.state.detector = get_detector()
    return app.state.detector


@app.get("/")
def dashboard():
    return FileResponse(STATIC / "index.html")


@app.get("/health")
def health():
    d = detector()
    return {"ok": True, "detector": d.name, "mock": d.is_mock}


@app.get("/api/config")
def config():
    d = detector()
    t = thresholds()
    return {"detector": d.name, "mock": d.is_mock, "ai_above": t.ai_above, "human_below": t.human_below}


@app.get("/api/calls")
def calls():
    return store.list()


def public_url(request: Request) -> str:
    """The address Twilio and the user's phone can reach this server on (your tunnel address)."""
    configured = os.getenv("PUBLIC_URL")
    if configured:
        return configured.rstrip("/")
    host = request.headers.get("x-forwarded-host") or request.headers.get("host") or "localhost"
    proto = request.headers.get("x-forwarded-proto") or request.url.scheme
    return f"{proto}://{host}"


def require_key(key: str | None) -> None:
    expected = os.getenv("ADD_KEY")
    if not expected:
        log.warning("403: ADD_KEY is not set on the server. Run: python tools/check_env.py, fix .env, restart the server.")
        raise HTTPException(status_code=403, detail="Wrong or missing key")
    if not secrets.compare_digest((key or "").encode(), expected.encode()):
        log.warning("403: the key in the address does not match ADD_KEY (address has %d characters, ADD_KEY has %d).",
                    len(key or ""), len(expected))
        raise HTTPException(status_code=403, detail="Wrong or missing key")


def simple_page(title: str, body: str, status: int = 200) -> HTMLResponse:
    page = (
        '<!doctype html><html lang="en"><head><meta charset="utf-8">'
        '<meta name="viewport" content="width=device-width, initial-scale=1">'
        f"<title>{html.escape(title)}</title>"
        "<style>body{font:18px/1.5 system-ui,sans-serif;max-width:30rem;margin:2rem auto;padding:0 1rem}"
        "button{font:inherit;font-weight:700;padding:.9rem 1.4rem;border:0;border-radius:10px;background:#0E5A78;color:#fff;width:100%}"
        "</style></head><body>"
        f"<h1>{html.escape(title)}</h1>{body}</body></html>"
    )
    return HTMLResponse(page, status_code=status)


@app.post("/voice/incoming")
async def voice_incoming(
    request: Request,
    From: str = Form(default=""),
    To: str = Form(default=""),
    Direction: str = Form(default=""),
    CallSid: str = Form(default=""),
):
    """Twilio webhook. Voice Shield is on a call: either the user dialled in, or Voice Shield rang the user.

    We start the audio stream (listen only), say a short line so everyone on the call knows,
    then keep the line open. The alert goes to the user: the caller if they dialled in,
    or the number we rang if Voice Shield placed the call.
    """
    user = To if Direction.startswith("outbound") else From
    stream_url = public_url(request).replace("https://", "wss://").replace("http://", "wss://") + "/media"
    twiml = f"""<?xml version="1.0" encoding="UTF-8"?>
<Response>
  <Start>
    <Stream url={quoteattr(stream_url)}>
      <Parameter name="caller" value={quoteattr(user)}/>
    </Stream>
  </Start>
  <Say>{ANNOUNCEMENT}</Say>
  <Pause length="3600"/>
</Response>"""
    log.info("Voice Shield call %s (%s) user %s", CallSid, Direction or "inbound", user)
    return Response(content=twiml, media_type="text/xml")


def masked(number: str) -> str:
    """+919876543210 becomes +91 ******3210, for buttons on a page."""
    return f"{number[:3]} ******{number[-4:]}" if len(number) > 8 else number


@app.get("/add")
def add_page(key: str | None = None, phone: str | None = None):
    """Opened from the alert link. A button, so that link previews cannot start a call by accident."""
    require_key(key)
    number = dial_in_number()
    dial = (
        f"<p>If your phone does not ring, tap <b>Add call</b>, dial <b>{html.escape(number)}</b>, "
        "then tap <b>Merge calls</b>.</p>"
    ) if number else ""
    k = html.escape(key)
    mine = people.phone_of(phone) if phone else None  # the link was made for this person
    phones = [mine] if mine else allowed_phones()
    if len(phones) <= 1:
        to_field = f'<input type="hidden" name="to" value="{html.escape(phones[0])}">' if phones else ""
        buttons = (f'<form method="post" action="/add"><input type="hidden" name="key" value="{k}">{to_field}'
                   "<button>Call me now</button></form>")
    else:  # more than one phone: the user picks which one should ring
        buttons = "".join(
            f'<form method="post" action="/add" style="margin:.5rem 0"><input type="hidden" name="key" value="{k}">'
            f'<input type="hidden" name="to" value="{html.escape(p)}"><button>Call {html.escape(masked(p))}</button></form>'
            for p in phones
        )
    return simple_page(
        "Add Voice Shield",
        "<p>Press the button. Voice Shield will ring your phone. "
        f"Choose <b>Hold and accept</b>, then tap <b>Merge calls</b>.</p>{buttons}{dial}",
    )


@app.post("/add")
async def add_call(request: Request, key: str = Form(default=""), to: str = Form(default="")):
    require_key(key)
    phones = allowed_phones()
    if not phones:
        return simple_page("Not set up", "<p>USER_PHONE is not set on the server.</p>", status=500)
    target = people.phone_of(to) if to else phones[0]
    if to and not target:  # only numbers you set up can be rung
        raise HTTPException(status_code=400, detail="That number is not set up")
    webhook = f"{public_url(request)}/voice/incoming"
    try:
        sid = await asyncio.to_thread(phone.start_call, target, webhook)
    except Exception as e:
        log.exception("Could not start the call")
        return simple_page("Could not call you", f"<p>{html.escape(type(e).__name__)}. Check the server log.</p>", status=502)
    log.info("Ringing %s (call %s)", target, sid)
    return simple_page(
        "Calling you now",
        "<p>Voice Shield is ringing your phone. Choose <b>Hold and accept</b>, then tap <b>Merge calls</b>.</p>",
    )


@app.api_route("/event/incoming-call", methods=["GET", "POST"])
async def incoming_call_event(request: Request, key: str | None = None, caller: str | None = None,
                              phone: str | None = None):
    """For a phone automation (MacroDroid, Tasker, Shortcuts). Call it whenever a call comes in.

    Sends the user one message: if this person asks for money, tap here to add Voice Shield.
    """
    require_key(key)
    owner = people.phone_of(phone) if phone else None  # whose phone this call is on, when known
    link = f"{public_url(request)}/add?key={urllib.parse.quote(key)}"
    if owner:
        link += f"&phone={urllib.parse.quote(owner)}"
    who = f" from {caller}" if caller else ""
    number = dial_in_number()
    text = (
        f"Voice Shield: incoming call{who}. If this person asks for money, "
        f"tap to add Voice Shield to your call: {link}"
    )
    if number:
        text += f"\nOr tap Add call, dial {number}, then Merge calls."
    status = await asyncio.to_thread(alerts.send_alert, owner, text)
    return {"alert": status}


@app.websocket("/media")
async def media(ws: WebSocket):
    """Twilio Media Streams: JSON messages with events connected, start, media, stop."""
    await ws.accept()
    session: CallSession | None = None
    try:
        while True:
            msg = json.loads(await ws.receive_text())
            event = msg.get("event")
            if event == "start":
                info = msg.get("start", {})
                params = info.get("customParameters", {}) or {}
                call = store.start(info.get("callSid"), info.get("streamSid"), params.get("caller"))
                session = CallSession(call, detector(), thresholds())
                session.start()
            elif event == "media" and session is not None:
                session.feed(base64.b64decode(msg["media"]["payload"]))
            elif event == "stop":
                break
    except WebSocketDisconnect:
        pass
    finally:
        if session is not None:
            await session.close()
            store.finish(session.call)
