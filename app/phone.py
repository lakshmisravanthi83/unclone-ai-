"""Make Voice Shield call the user's phone.

Two ways to bring Voice Shield into a call:
1. Voice Shield rings the user. The user taps "hold and accept", then "merge". This needs call waiting on the SIM.
   If call waiting is off the network answers "busy" and the phone never rings.
2. The user dials the Voice Shield number (Add call, then Merge). A phone can place a call while on a call.
   This needs the Twilio number's voice URL to point at this server, see set_voice_url.
"""

import os


def start_call(to: str, webhook_url: str) -> str:
    """Ask Twilio to ring `to`. When answered, Twilio asks `webhook_url` what to do. Returns the call id."""
    from twilio.rest import Client

    client = Client(os.environ["TWILIO_ACCOUNT_SID"], os.environ["TWILIO_AUTH_TOKEN"])
    call = client.calls.create(to=to, from_=os.environ["TWILIO_NUMBER"], url=webhook_url)
    return call.sid


def set_voice_url(webhook_url: str) -> str:
    """Point the Twilio number's "when a call comes in" setting at `webhook_url`.

    This is what lets the user dial the Voice Shield number themselves (Add call, then Merge).
    Without it Twilio plays its own demo message and hangs up. Returns the number that was updated.
    """
    from twilio.rest import Client

    number = os.environ["TWILIO_NUMBER"]
    client = Client(os.environ["TWILIO_ACCOUNT_SID"], os.environ["TWILIO_AUTH_TOKEN"])
    found = client.incoming_phone_numbers.list(phone_number=number, limit=1)
    if not found:
        raise LookupError(f"{number} is not a number on this Twilio account")
    found[0].update(voice_url=webhook_url, voice_method="POST")
    return number
