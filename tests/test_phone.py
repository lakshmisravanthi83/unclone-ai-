"""Phone side: ringing the user, the call-start alert, and the alert channels. All faked, no network."""

import io
import os
import urllib.parse

import pytest
from fastapi.testclient import TestClient

from app import alerts, phone
from app.main import app

KEY = "s3cret"


@pytest.fixture
def client(monkeypatch):
    monkeypatch.setenv("ADD_KEY", KEY)
    monkeypatch.setenv("USER_PHONE", "+919999999999")
    monkeypatch.delenv("PUBLIC_URL", raising=False)
    return TestClient(app)


# ---- keys -------------------------------------------------------------------

def test_add_page_needs_the_right_key(client):
    assert client.get("/add").status_code == 403
    assert client.get("/add?key=wrong").status_code == 403
    assert client.post("/add", data={"key": "wrong"}).status_code == 403
    assert client.get("/event/incoming-call?key=wrong").status_code == 403


def test_everything_is_off_when_add_key_is_not_set(client, monkeypatch):
    monkeypatch.delenv("ADD_KEY")
    assert client.get(f"/add?key={KEY}").status_code == 403
    assert client.get("/add?key=").status_code == 403


# ---- ringing the user -------------------------------------------------------

def test_add_page_shows_a_button_but_does_not_call(client, monkeypatch):
    called = []
    monkeypatch.setattr(phone, "start_call", lambda to, url: called.append((to, url)) or "CA1")
    r = client.get(f"/add?key={KEY}")
    assert r.status_code == 200 and "Call me now" in r.text and 'method="post"' in r.text
    assert called == []  # opening the link (or a link preview) must not ring the phone


def test_pressing_the_button_rings_the_user_with_the_webhook_url(client, monkeypatch):
    called = []
    monkeypatch.setattr(phone, "start_call", lambda to, url: called.append((to, url)) or "CA1")
    r = client.post("/add", data={"key": KEY})
    assert r.status_code == 200 and "Hold and accept" in r.text
    assert called == [("+919999999999", "http://testserver/voice/incoming")]


def test_public_url_setting_is_used_for_the_webhook(client, monkeypatch):
    called = []
    monkeypatch.setenv("PUBLIC_URL", "https://abc.trycloudflare.com/")
    monkeypatch.setattr(phone, "start_call", lambda to, url: called.append(url) or "CA1")
    client.post("/add", data={"key": KEY})
    assert called == ["https://abc.trycloudflare.com/voice/incoming"]


def test_missing_user_phone_is_reported(client, monkeypatch):
    monkeypatch.delenv("USER_PHONE")
    r = client.post("/add", data={"key": KEY})
    assert r.status_code == 500 and "USER_PHONE" in r.text


def test_twilio_failure_is_reported_without_leaking_details(client, monkeypatch):
    def boom(to, url):
        raise RuntimeError("secret token abc123")

    monkeypatch.setattr(phone, "start_call", boom)
    r = client.post("/add", data={"key": KEY})
    assert r.status_code == 502 and "abc123" not in r.text


# ---- the webhook for a call Voice Shield placed -----------------------------

def test_outbound_call_alerts_the_number_that_was_rung(client):
    r = client.post("/voice/incoming", data={
        "From": "+14155550100", "To": "+919999999999", "Direction": "outbound-api", "CallSid": "CA9"})
    assert 'value="+919999999999"' in r.text and "+14155550100" not in r.text


def test_inbound_call_alerts_the_caller(client):
    r = client.post("/voice/incoming", data={
        "From": "+919999999999", "To": "+14155550100", "Direction": "inbound", "CallSid": "CA9"})
    assert 'value="+919999999999"' in r.text


# ---- the call-start alert ---------------------------------------------------

def test_incoming_call_event_sends_alert_with_a_link_to_the_add_page(client, monkeypatch):
    sent = []
    monkeypatch.setattr(alerts, "send_alert", lambda to, text: sent.append(text) or "logged")
    r = client.get(f"/event/incoming-call?key={KEY}&caller=%2B918888888888")
    assert r.json() == {"alert": "logged"}
    assert "+918888888888" in sent[0] and "asks for money" in sent[0]
    assert f"http://testserver/add?key={KEY}" in sent[0]


def test_incoming_call_event_works_without_a_caller_number(client, monkeypatch):
    sent = []
    monkeypatch.setattr(alerts, "send_alert", lambda to, text: sent.append(text) or "logged")
    client.get(f"/event/incoming-call?key={KEY}")
    assert "incoming call." in sent[0]


def test_key_with_special_characters_is_encoded_in_the_link(client, monkeypatch):
    monkeypatch.setenv("ADD_KEY", "a b&c")
    sent = []
    monkeypatch.setattr(alerts, "send_alert", lambda to, text: sent.append(text) or "logged")
    client.get("/event/incoming-call", params={"key": "a b&c"})
    assert "key=a%20b%26c" in sent[0]


# ---- alert channels ---------------------------------------------------------

def test_log_channel_is_the_default(monkeypatch):
    monkeypatch.delenv("ALERT_CHANNEL", raising=False)
    assert alerts.send_alert("+91", "hi") == "logged"


def test_telegram_channel_posts_to_the_bot_api(monkeypatch):
    monkeypatch.setenv("ALERT_CHANNEL", "telegram")
    monkeypatch.setenv("TELEGRAM_BOT_TOKEN", "123:ABC")
    monkeypatch.setenv("TELEGRAM_CHAT_ID", "555")
    seen = {}

    class Resp(io.BytesIO):
        def __enter__(self):
            return self

        def __exit__(self, *a):
            return False

    def fake_urlopen(req, timeout=None):
        seen["url"] = req.full_url
        seen["body"] = urllib.parse.parse_qs(req.data.decode())
        return Resp(b"{}")

    monkeypatch.setattr(alerts.urllib.request, "urlopen", fake_urlopen)
    assert alerts.send_alert(None, "hello there") == "sent"
    assert seen["url"] == "https://api.telegram.org/bot123:ABC/sendMessage"
    assert seen["body"]["chat_id"] == ["555"] and seen["body"]["text"] == ["hello there"]


def test_telegram_failure_returns_failed_and_does_not_raise(monkeypatch):
    monkeypatch.setenv("ALERT_CHANNEL", "telegram")
    monkeypatch.setenv("TELEGRAM_BOT_TOKEN", "123:ABC")
    monkeypatch.setenv("TELEGRAM_CHAT_ID", "555")

    def fail(req, timeout=None):
        raise OSError("network down")

    monkeypatch.setattr(alerts.urllib.request, "urlopen", fail)
    assert alerts.send_alert(None, "x") == "failed"


def test_telegram_without_settings_fails_safely(monkeypatch):
    monkeypatch.setenv("ALERT_CHANNEL", "telegram")
    monkeypatch.delenv("TELEGRAM_BOT_TOKEN", raising=False)
    assert alerts.send_alert(None, "x") == "failed"


def test_twilio_channels_need_a_destination(monkeypatch):
    monkeypatch.setenv("ALERT_CHANNEL", "whatsapp")
    monkeypatch.delenv("ALERT_TO", raising=False)
    assert alerts.send_alert(None, "x") == "logged"


# ---- dial-in: the user dials the Voice Shield number during a call ----------

class FakeNumber:
    def __init__(self):
        self.updated = None

    def update(self, **kw):
        self.updated = kw


class FakeClient:
    def __init__(self, numbers):
        self.numbers = numbers
        self.asked = None
        self.incoming_phone_numbers = self

    def list(self, phone_number=None, limit=None):
        self.asked = phone_number
        return self.numbers


def twilio_env(monkeypatch):
    monkeypatch.setenv("TWILIO_ACCOUNT_SID", "AC1")
    monkeypatch.setenv("TWILIO_AUTH_TOKEN", "tok")
    monkeypatch.setenv("TWILIO_NUMBER", "+16625094803")


def test_set_voice_url_updates_the_matching_number(monkeypatch):
    import twilio.rest

    twilio_env(monkeypatch)
    num = FakeNumber()
    fake = FakeClient([num])
    monkeypatch.setattr(twilio.rest, "Client", lambda sid, tok: fake)
    assert phone.set_voice_url("https://x.trycloudflare.com/voice/incoming") == "+16625094803"
    assert fake.asked == "+16625094803"
    assert num.updated == {"voice_url": "https://x.trycloudflare.com/voice/incoming", "voice_method": "POST"}


def test_set_voice_url_complains_when_the_number_is_not_on_the_account(monkeypatch):
    import twilio.rest

    twilio_env(monkeypatch)
    monkeypatch.setattr(twilio.rest, "Client", lambda sid, tok: FakeClient([]))
    with pytest.raises(LookupError):
        phone.set_voice_url("https://x/voice/incoming")


def test_startup_points_the_number_at_the_tunnel(monkeypatch):
    from app import main

    twilio_env(monkeypatch)
    monkeypatch.setenv("PUBLIC_URL", "https://abc.trycloudflare.com/")
    monkeypatch.delenv("SET_VOICE_URL", raising=False)
    seen = []
    monkeypatch.setattr(phone, "set_voice_url", lambda url: seen.append(url) or "+16625094803")
    main.point_number_at_server()
    assert seen == ["https://abc.trycloudflare.com/voice/incoming"]


def test_startup_skips_without_public_url_or_when_switched_off(monkeypatch):
    from app import main

    twilio_env(monkeypatch)
    seen = []
    monkeypatch.setattr(phone, "set_voice_url", lambda url: seen.append(url))
    monkeypatch.delenv("PUBLIC_URL", raising=False)
    main.point_number_at_server()
    monkeypatch.setenv("PUBLIC_URL", "https://abc.trycloudflare.com")
    monkeypatch.setenv("SET_VOICE_URL", "0")
    main.point_number_at_server()
    assert seen == []


def test_startup_does_not_crash_when_twilio_fails(monkeypatch):
    from app import main

    twilio_env(monkeypatch)
    monkeypatch.setenv("PUBLIC_URL", "https://abc.trycloudflare.com")
    monkeypatch.delenv("SET_VOICE_URL", raising=False)

    def boom(url):
        raise RuntimeError("nope")

    monkeypatch.setattr(phone, "set_voice_url", boom)
    main.point_number_at_server()  # must not raise


def test_alert_and_page_show_the_number_to_dial(client, monkeypatch):
    monkeypatch.setenv("TWILIO_NUMBER", "+16625094803")
    sent = []
    monkeypatch.setattr(alerts, "send_alert", lambda to, text: sent.append(text) or "logged")
    client.get(f"/event/incoming-call?key={KEY}")
    assert "dial +16625094803" in sent[0] and f"/add?key={KEY}" in sent[0]
    assert "+16625094803" in client.get(f"/add?key={KEY}").text


def test_no_dial_line_when_no_twilio_number(client, monkeypatch):
    monkeypatch.delenv("TWILIO_NUMBER", raising=False)
    sent = []
    monkeypatch.setattr(alerts, "send_alert", lambda to, text: sent.append(text) or "logged")
    client.get(f"/event/incoming-call?key={KEY}")
    assert "dial" not in sent[0]


# ---- loading the detector before the first call ------------------------------

def test_warm_up_loads_the_detector_once_at_startup(monkeypatch):
    from app import main
    from app.detectors import Detector

    calls = []

    class Slow(Detector):
        name = "slow"

        def warm_up(self):
            calls.append("warm")

    monkeypatch.setattr(app.state, "detector", Slow(), raising=False)
    main.warm_up_detector()
    assert calls == ["warm"]


def test_warm_up_failure_does_not_stop_the_server(monkeypatch):
    from app import main
    from app.detectors import Detector

    class Broken(Detector):
        name = "broken"

        def warm_up(self):
            raise RuntimeError("no model")

    monkeypatch.setattr(app.state, "detector", Broken(), raising=False)
    main.warm_up_detector()  # must not raise


def test_hugging_face_warm_up_scores_quiet_audio(monkeypatch):
    from app.detectors import HuggingFaceDetector

    d = HuggingFaceDetector()
    seen = []
    monkeypatch.setattr(d, "score", lambda audio: seen.append(len(audio)) or 0.0)
    d.warm_up()
    assert seen == [16000]


# ---- two phones ----------------------------------------------------------------

def test_one_phone_shows_a_single_button(client):
    r = client.get(f"/add?key={KEY}")
    assert r.text.count("Call me now") == 1 and r.text.count('name="to"') == 1


def test_two_phones_show_two_buttons_with_masked_numbers(client, monkeypatch):
    monkeypatch.setenv("USER_PHONE", "+919999999999, +918888888888")
    r = client.get(f"/add?key={KEY}")
    assert "Call +91 ******9999" in r.text and "Call +91 ******8888" in r.text
    assert r.text.count('name="to"') == 2


def test_button_rings_the_chosen_phone(client, monkeypatch):
    monkeypatch.setenv("USER_PHONE", "+919999999999,+918888888888")
    called = []
    monkeypatch.setattr(phone, "start_call", lambda to, url: called.append(to) or "CA1")
    assert client.post("/add", data={"key": KEY, "to": "+918888888888"}).status_code == 200
    assert called == ["+918888888888"]


def test_without_a_choice_the_first_phone_rings(client, monkeypatch):
    monkeypatch.setenv("USER_PHONE", "+919999999999,+918888888888")
    called = []
    monkeypatch.setattr(phone, "start_call", lambda to, url: called.append(to) or "CA1")
    client.post("/add", data={"key": KEY})
    assert called == ["+919999999999"]


def test_a_number_that_is_not_yours_is_refused(client, monkeypatch):
    monkeypatch.setenv("USER_PHONE", "+919999999999,+918888888888")
    called = []
    monkeypatch.setattr(phone, "start_call", lambda to, url: called.append(to) or "CA1")
    r = client.post("/add", data={"key": KEY, "to": "+917777777777"})
    assert r.status_code == 400 and called == []
