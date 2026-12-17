"""Several people, each with their own phone number and Telegram chat."""

import io
import urllib.parse

import pytest
from fastapi.testclient import TestClient

from app import alerts, people, phone
from app.main import app

KEY = "s3cret"
PEOPLE = "+916300890844=111,+919876543210=222"


@pytest.fixture
def client(monkeypatch):
    monkeypatch.setenv("ADD_KEY", KEY)
    monkeypatch.setenv("USER_PHONE", "+916300890844")
    monkeypatch.setenv("PEOPLE", PEOPLE)
    monkeypatch.delenv("PUBLIC_URL", raising=False)
    return TestClient(app)


def test_numbers_match_by_digits_only(monkeypatch):
    monkeypatch.setenv("PEOPLE", PEOPLE)
    assert people.chat_for("+91 98765 43210") == "222"
    assert people.chat_for("919876543210") == "222"
    assert people.chat_for("+911111111111") is None
    assert people.chat_for(None) is None


def test_bad_lines_in_the_list_are_ignored(monkeypatch):
    monkeypatch.setenv("PEOPLE", "garbage, +91123=, =55, +919876543210=222")
    assert list(people.people().values()) == [("+919876543210", "222")]


def test_empty_list_means_nobody(monkeypatch):
    monkeypatch.delenv("PEOPLE", raising=False)
    assert people.people() == {}


def telegram_spy(monkeypatch):
    monkeypatch.setenv("ALERT_CHANNEL", "telegram")
    monkeypatch.setenv("TELEGRAM_BOT_TOKEN", "123:ABC")
    monkeypatch.setenv("TELEGRAM_CHAT_ID", "999")
    seen = []

    class Resp(io.BytesIO):
        def __enter__(self):
            return self

        def __exit__(self, *a):
            return False

    def fake(req, timeout=None):
        seen.append(urllib.parse.parse_qs(req.data.decode())["chat_id"][0])
        return Resp(b"{}")

    monkeypatch.setattr(alerts.urllib.request, "urlopen", fake)
    return seen


def test_alert_goes_to_the_chat_of_that_person(monkeypatch):
    seen = telegram_spy(monkeypatch)
    monkeypatch.setenv("PEOPLE", PEOPLE)
    alerts.send_alert("+919876543210", "hi")
    alerts.send_alert("+916300890844", "hi")
    assert seen == ["222", "111"]


def test_someone_not_on_the_list_goes_to_the_owner(monkeypatch):
    seen = telegram_spy(monkeypatch)
    monkeypatch.setenv("PEOPLE", PEOPLE)
    alerts.send_alert("+917777777777", "hi")
    alerts.send_alert(None, "hi")
    assert seen == ["999", "999"]


def test_person_link_shows_one_button_for_that_person(client):
    r = client.get(f"/add?key={KEY}&phone=%2B919876543210")
    assert r.text.count("<button>") == 1 and "+919876543210" in r.text and "+916300890844" not in r.text


def test_add_page_without_a_person_lists_everyone(client):
    r = client.get(f"/add?key={KEY}")
    assert "Call +91 ******0844" in r.text and "Call +91 ******3210" in r.text


def test_button_rings_the_person_on_the_link(client, monkeypatch):
    called = []
    monkeypatch.setattr(phone, "start_call", lambda to, url: called.append(to) or "CA1")
    assert client.post("/add", data={"key": KEY, "to": "+919876543210"}).status_code == 200
    assert called == ["+919876543210"]


def test_a_stranger_cannot_be_rung(client, monkeypatch):
    called = []
    monkeypatch.setattr(phone, "start_call", lambda to, url: called.append(to) or "CA1")
    assert client.post("/add", data={"key": KEY, "to": "+917777777777"}).status_code == 400
    assert called == []


def test_incoming_call_event_alerts_that_person_with_their_own_link(client, monkeypatch):
    sent = []
    monkeypatch.setattr(alerts, "send_alert", lambda to, text: sent.append((to, text)) or "logged")
    client.get(f"/event/incoming-call?key={KEY}&caller=%2B918888888888&phone=%2B919876543210")
    to, text = sent[0]
    assert to == "+919876543210" and "phone=%2B919876543210" in text


def test_incoming_call_event_with_an_unknown_phone_goes_to_the_owner(client, monkeypatch):
    sent = []
    monkeypatch.setattr(alerts, "send_alert", lambda to, text: sent.append((to, text)) or "logged")
    client.get(f"/event/incoming-call?key={KEY}&phone=%2B917777777777")
    assert sent[0][0] is None and "phone=" not in sent[0][1]
