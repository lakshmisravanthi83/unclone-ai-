"""Check a .env file for the mistakes that make settings silently not work.

Used by tools/check_env.py. It never prints secrets, only whether a setting is filled and how long it is.

The server reads .env with python-dotenv. Two rules of that reader cause most trouble:
  1. If a name appears twice, the LAST one wins, even when the last one is empty.
  2. A real environment variable (for example one set in PowerShell) wins over the .env file.
"""

import io
import os
import re
from dataclasses import dataclass, field

from dotenv import dotenv_values

# name -> what it is for. Names shown with their value (not secret) are in SHOW_VALUE.
SETTINGS = {
    "ADD_KEY": "the /add page and the call-start alert link",
    "ALERT_CHANNEL": "where alerts go (log, telegram, ntfy, whatsapp, sms)",
    "TELEGRAM_BOT_TOKEN": "Telegram alerts",
    "TELEGRAM_CHAT_ID": "Telegram alerts",
    "NTFY_TOPIC": "push notifications through ntfy",
    "PUBLIC_URL": "links in alerts and the address Twilio calls",
    "USER_PHONE": "the phone Voice Shield rings",
    "PEOPLE": "other people: their phone and Telegram chat (optional)",
    "DETECTIFAI_API_KEY": "the DetectifAI detector (when DETECTOR=detectifai)",
    "TWILIO_ACCOUNT_SID": "ringing your phone",
    "TWILIO_AUTH_TOKEN": "ringing your phone",
    "TWILIO_NUMBER": "ringing your phone",
}
SHOW_VALUE = {"ALERT_CHANNEL", "PUBLIC_URL"}

_LINE = re.compile(r"^\s*(?:export\s+)?([A-Za-z_][A-Za-z0-9_]*)\s*=")


@dataclass
class EnvReport:
    path: str
    found: bool = True
    problems: list = field(default_factory=list)
    values: dict = field(default_factory=dict)  # name -> final value the server will use
    lines: dict = field(default_factory=dict)  # name -> [(line number, is_filled), ...]


def _decode(raw: bytes, report: EnvReport) -> str:
    if raw.startswith((b"\xff\xfe", b"\xfe\xff")):
        report.problems.append(
            "The file is saved as UTF-16 (common with PowerShell's > or Out-File). The server cannot read it. "
            "Open it in VS Code, click the encoding at the bottom right, choose Save with Encoding, then UTF-8."
        )
        return raw.decode("utf-16", errors="replace")
    return raw.decode("utf-8-sig", errors="replace")


def check_env_file(path: str = ".env", environ: dict | None = None) -> EnvReport:
    report = EnvReport(path=path)
    environ = os.environ if environ is None else environ
    try:
        with open(path, "rb") as f:
            raw = f.read()
    except FileNotFoundError:
        report.found = False
        report.problems.append(f"{path} was not found in this folder. Run: copy .env.example .env")
        return report

    text = _decode(raw, report)
    report.values = {k: (v or "") for k, v in dotenv_values(stream=io.StringIO(text)).items()}

    for number, line in enumerate(text.splitlines(), 1):
        m = _LINE.match(line)
        if not m:
            continue
        filled = bool((dotenv_values(stream=io.StringIO(line)).get(m.group(1)) or "").strip())
        report.lines.setdefault(m.group(1), []).append((number, filled))

    for name, occurrences in report.lines.items():
        if len(occurrences) > 1:
            where = ", ".join(str(n) for n, _ in occurrences)
            last_filled = occurrences[-1][1]
            report.problems.append(
                f"{name} appears {len(occurrences)} times (lines {where}). Only the LAST one is used"
                + ("." if last_filled else ", and the last one is EMPTY, so the setting is lost.")
                + " Delete the extra lines so each name appears once."
            )

    for name in SETTINGS:
        if name in environ and environ[name] and name in report.values and environ[name] != report.values[name]:
            report.problems.append(
                f"{name} is also set as a system or PowerShell variable with a different value. "
                f"That one wins over .env. Clear it with: Remove-Item Env:{name}"
            )

    def filled(name: str) -> bool:
        return bool(report.values.get(name, "").strip())

    if not filled("ADD_KEY"):
        report.problems.append("ADD_KEY is empty or missing, so /add and /event/incoming-call stay switched off (403).")
    channels = [c.strip().lower() for c in report.values.get("ALERT_CHANNEL", "").split(",")]
    if "telegram" in channels:
        for name in ("TELEGRAM_BOT_TOKEN", "TELEGRAM_CHAT_ID"):
            if not filled(name):
                report.problems.append(f"ALERT_CHANNEL includes telegram but {name} is empty.")
    if "ntfy" in channels and not filled("NTFY_TOPIC"):
        report.problems.append("ALERT_CHANNEL includes ntfy but NTFY_TOPIC is empty.")
    return report


def format_report(report: EnvReport) -> str:
    out = [f"Checking {report.path}", ""]
    if report.found:
        for name, purpose in SETTINGS.items():
            value = report.values.get(name, "")
            if name not in report.values:
                state = "missing"
            elif not value.strip():
                state = "EMPTY"
            elif name in SHOW_VALUE:
                state = f"filled: {value}"
            else:
                state = f"filled ({len(value)} characters)"
            out.append(f"  {name:<20} {state:<28} {purpose}")
        out.append("")
    if report.problems:
        out.append("Problems found:")
        out += [f"  - {p}" for p in report.problems]
        out += ["", "Fix them, save the file, then stop the server (Ctrl+C) and start it again."]
    else:
        out.append("No problems found.")
    return "\n".join(out)
