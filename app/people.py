"""The people who use Voice Shield: which phone number belongs to which Telegram chat.

In .env, one line, each person as  phone=chat_id  and separated by commas:

    PEOPLE=+916300890844=111111111,+919876543210=222222222

Numbers are compared by their digits only, so +91 63008 90844 and 916300890844 are the same person.
Anyone not on the list gets TELEGRAM_CHAT_ID (the owner), as before.
"""

import os
import re


def digits(number: str | None) -> str:
    return re.sub(r"\D", "", number or "")


def people() -> dict[str, tuple[str, str]]:
    """digits -> (phone as written, chat id)."""
    found: dict[str, tuple[str, str]] = {}
    for item in os.getenv("PEOPLE", "").split(","):
        phone, sep, chat = item.strip().rpartition("=")
        if sep and digits(phone) and chat.strip():
            found[digits(phone)] = (phone.strip(), chat.strip())
    return found


def chat_for(number: str | None) -> str | None:
    """The Telegram chat id for this phone number, or None when the person is not on the list."""
    entry = people().get(digits(number))
    return entry[1] if entry else None


def phone_of(number: str | None) -> str | None:
    """The phone number as written in .env when this person is on the list (or is one of USER_PHONE), else None."""
    entry = people().get(digits(number))
    if entry:
        return entry[0]
    for own in os.getenv("USER_PHONE", "").split(","):
        if digits(own) and digits(own) == digits(number):
            return own.strip()
    return None
