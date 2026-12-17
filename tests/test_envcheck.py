import logging

import pytest
from fastapi.testclient import TestClient

from app.envcheck import check_env_file, format_report
from app.main import app

GOOD = """\
ALERT_CHANNEL=telegram
TELEGRAM_BOT_TOKEN=123:supersecrettoken
TELEGRAM_CHAT_ID=8089889680
ADD_KEY=river-lamp-4827
"""


def write(tmp_path, text, name=".env", encoding="utf-8"):
    p = tmp_path / name
    p.write_bytes(text.encode(encoding))
    return str(p)


def test_good_file_has_no_problems(tmp_path):
    r = check_env_file(write(tmp_path, GOOD), environ={})
    assert r.problems == []
    assert "No problems found." in format_report(r)


def test_secrets_are_never_printed_but_safe_values_are(tmp_path):
    r = check_env_file(write(tmp_path, GOOD + "PUBLIC_URL=https://abc.trycloudflare.com\n"), environ={})
    text = format_report(r)
    assert "supersecrettoken" not in text and "river-lamp-4827" not in text and "8089889680" not in text
    assert "filled (15 characters)" in text  # length of the ADD_KEY
    assert "telegram" in text and "https://abc.trycloudflare.com" in text


def test_the_real_mistake_four_lines_on_top_old_empty_line_kept(tmp_path):
    # This is the .env.example layout with the user's four lines pasted above it.
    text = GOOD + "\nALERT_CHANNEL=log\nTELEGRAM_BOT_TOKEN=\nTELEGRAM_CHAT_ID=\nADD_KEY=\n"
    r = check_env_file(write(tmp_path, text), environ={})
    joined = " ".join(r.problems)
    assert "ADD_KEY appears 2 times (lines 4, 9)" in joined and "EMPTY" in joined
    assert "ALERT_CHANNEL appears 2 times (lines 1, 6)" in joined  # the other old lines cause the same trouble
    assert "ADD_KEY is empty or missing" in joined  # the value the server would actually use
    assert r.values["ADD_KEY"] == ""


def test_duplicate_with_last_one_filled_is_still_reported_but_not_empty(tmp_path):
    r = check_env_file(write(tmp_path, "ADD_KEY=\n" + GOOD), environ={})
    assert any("ADD_KEY appears 2 times" in p and "EMPTY" not in p for p in r.problems)
    assert r.values["ADD_KEY"] == "river-lamp-4827"


def test_missing_file(tmp_path):
    r = check_env_file(str(tmp_path / "nope.env"), environ={})
    assert r.found is False and "copy .env.example .env" in r.problems[0]
    assert "Problems found" in format_report(r)


def test_utf16_file_is_detected_and_still_read(tmp_path):
    r = check_env_file(write(tmp_path, GOOD, encoding="utf-16"), environ={})
    assert any("UTF-16" in p for p in r.problems)
    assert r.values.get("ADD_KEY") == "river-lamp-4827"


def test_utf8_bom_is_harmless(tmp_path):
    r = check_env_file(write(tmp_path, "﻿" + GOOD), environ={})
    assert r.problems == [] and r.values["ADD_KEY"] == "river-lamp-4827"


def test_quotes_spaces_and_comments_are_understood(tmp_path):
    text = 'ADD_KEY = "river-lamp-4827"  # my key\nALERT_CHANNEL=log\n'
    r = check_env_file(write(tmp_path, text), environ={})
    assert r.values["ADD_KEY"] == "river-lamp-4827" and r.problems == []


def test_system_variable_that_overrides_env_is_reported(tmp_path):
    r = check_env_file(write(tmp_path, GOOD), environ={"ADD_KEY": "something-else"})
    assert any("system or PowerShell variable" in p and "Remove-Item Env:ADD_KEY" in p for p in r.problems)


def test_same_system_variable_is_fine(tmp_path):
    r = check_env_file(write(tmp_path, GOOD), environ={"ADD_KEY": "river-lamp-4827"})
    assert r.problems == []


def test_empty_add_key_is_reported(tmp_path):
    r = check_env_file(write(tmp_path, "ADD_KEY=\n"), environ={})
    assert any("ADD_KEY is empty or missing" in p for p in r.problems)


def test_telegram_without_token_is_reported(tmp_path):
    r = check_env_file(write(tmp_path, "ALERT_CHANNEL=telegram\nADD_KEY=abc123\n"), environ={})
    assert any("TELEGRAM_BOT_TOKEN is empty" in p for p in r.problems)
    assert any("TELEGRAM_CHAT_ID is empty" in p for p in r.problems)


# ---- server messages ---------------------------------------------------------

def test_403_with_no_add_key_logs_the_reason(monkeypatch, caplog):
    monkeypatch.delenv("ADD_KEY", raising=False)
    with caplog.at_level(logging.WARNING, logger="voice_shield"):
        r = TestClient(app).get("/event/incoming-call?key=whatever")
    assert r.status_code == 403
    assert "ADD_KEY is not set" in caplog.text and "check_env.py" in caplog.text


def test_403_with_wrong_key_logs_lengths_not_keys(monkeypatch, caplog):
    monkeypatch.setenv("ADD_KEY", "river-lamp-4827")
    with caplog.at_level(logging.WARNING, logger="voice_shield"):
        r = TestClient(app).get("/event/incoming-call?key=river-lamp")
    assert r.status_code == 403 and r.json() == {"detail": "Wrong or missing key"}
    assert "address has 10 characters, ADD_KEY has 15" in caplog.text
    assert "river-lamp-4827" not in caplog.text


def test_startup_logs_settings_without_secrets(monkeypatch, caplog):
    monkeypatch.setenv("ADD_KEY", "river-lamp-4827")
    monkeypatch.setenv("ALERT_CHANNEL", "telegram")
    monkeypatch.setenv("TELEGRAM_BOT_TOKEN", "123:supersecrettoken")
    with caplog.at_level(logging.INFO, logger="voice_shield"):
        with TestClient(app):
            pass
    assert "ADD_KEY: set (15 characters)" in caplog.text and "ALERT_CHANNEL: telegram" in caplog.text
    assert "river-lamp-4827" not in caplog.text and "supersecrettoken" not in caplog.text


def test_startup_says_when_add_key_is_missing(monkeypatch, caplog):
    monkeypatch.delenv("ADD_KEY", raising=False)
    with caplog.at_level(logging.INFO, logger="voice_shield"):
        with TestClient(app):
            pass
    assert "ADD_KEY: NOT SET" in caplog.text
