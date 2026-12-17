"""Send a message to the user's phone.

ALERT_CHANNEL=log        print to the server log only (default, needs nothing)
ALERT_CHANNEL=telegram   Telegram bot message (free, works anywhere, recommended while building)
ALERT_CHANNEL=whatsapp   Twilio WhatsApp (sandbox number by default)
ALERT_CHANNEL=sms        Twilio SMS (SMS to India has extra rules, see docs/PHONE_SETUP.md)

For whatsapp and sms the message goes to ALERT_TO if it is set, otherwise to the caller's number.
For telegram it goes to the chat of the person on the PEOPLE list whose number matches, otherwise to TELEGRAM_CHAT_ID.
"""

import logging
import os
import urllib.parse
import urllib.request

from . import people

log = logging.getLogger("voice_shield.alerts")


def _send_telegram(text: str, number: str | None = None) -> None:
    token = os.environ["TELEGRAM_BOT_TOKEN"]
    # A person on the PEOPLE list gets their own messages. Everyone else goes to the owner's chat.
    chat_id = people.chat_for(number) or os.environ["TELEGRAM_CHAT_ID"]
    body = urllib.parse.urlencode(
        {"chat_id": chat_id, "text": text, "disable_web_page_preview": "true"}
    ).encode()
    req = urllib.request.Request(f"https://api.telegram.org/bot{token}/sendMessage", data=body, method="POST")
    with urllib.request.urlopen(req, timeout=10) as resp:
        resp.read()


def _send_twilio(channel: str, to: str, text: str) -> None:
    from twilio.rest import Client

    client = Client(os.environ["TWILIO_ACCOUNT_SID"], os.environ["TWILIO_AUTH_TOKEN"])
    if channel == "whatsapp":
        sender = os.getenv("TWILIO_WHATSAPP_FROM", "whatsapp:+14155238886")
        dest = to if to.startswith("whatsapp:") else f"whatsapp:{to}"
    elif channel == "sms":
        sender = os.environ["TWILIO_SMS_FROM"]
        dest = to
    else:
        raise ValueError(f"Unknown ALERT_CHANNEL: {channel}")
    client.messages.create(from_=sender, to=dest, body=text)


def send_alert(to: str | None, text: str) -> str:
    """Returns 'logged', 'sent' or 'failed'. Never raises, so a bad alert cannot stop a call check."""
    channel = os.getenv("ALERT_CHANNEL", "log").lower()
    channel_to = os.getenv("ALERT_TO") or to
    if channel == "log":
        to = channel_to
        log.info("ALERT to %s: %s", to, text)
        return "logged"
    try:
        if channel == "telegram":
            _send_telegram(text, to)
        else:
            if not channel_to:
                log.info("ALERT (no destination number): %s", text)
                return "logged"
            _send_twilio(channel, channel_to, text)
        return "sent"
    except Exception:
        log.exception("Could not send alert")
        return "failed"
