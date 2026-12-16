"""Email from scheduled runs. Standard library only.

Recipients: alert_emails.txt in the project folder, one address per line, # for comments. The file is not in
git (the repository is public); alert_emails.example.txt is the template.

The message goes straight to the mail relay: compute nodes run no mail service, so `mail` / `mailx`
there would queue it and never send it. Optional config.json settings:
    "mail": {"smtp": "out.mail.virginia.edu", "from": "someone@virginia.edu"}
"""
from __future__ import annotations

import getpass
import json
import re
import smtplib
from email.message import EmailMessage
from email.utils import formatdate, make_msgid
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
RECIPIENTS = ROOT / "alert_emails.txt"
ADDRESS = re.compile(r"[^@\s,;<>]+@[^@\s,;<>]+\.[A-Za-z]{2,}")


def recipients() -> tuple[list[str], list[str]]:
    """(addresses, lines that are not an address)"""
    good, bad = [], []
    if RECIPIENTS.exists():
        for line in RECIPIENTS.read_text().splitlines():
            for a in re.split(r"[,;\s]+", line.split("#", 1)[0].strip()):
                if a:
                    (good if ADDRESS.fullmatch(a) else bad).append(a)
    return list(dict.fromkeys(good)), bad


def send(subject: str, body: str) -> list[str]:
    """Send to everyone in alert_emails.txt; returns the addresses. Raises RuntimeError if it could not."""
    to, bad = recipients()
    if bad:
        body += f"\n\nNote: not a valid address in {RECIPIENTS.name}, ignored: {', '.join(bad)}"
    if not to:
        raise RuntimeError(f"no addresses in {RECIPIENTS} (copy alert_emails.example.txt and add some)")
    try:
        cfg = json.loads((ROOT / "config.json").read_text()).get("mail", {})
    except (OSError, ValueError):                 # a broken config.json must not stop the alert about it
        cfg = {}
    msg = EmailMessage()
    msg["Subject"] = subject
    msg["From"] = f"Fluveillance Dashboard <{cfg.get('from') or getpass.getuser() + '@virginia.edu'}>"
    msg["To"] = ", ".join(to)
    msg["Date"] = formatdate(localtime=True)
    msg["Message-ID"] = make_msgid(domain="virginia.edu")
    msg["Auto-Submitted"] = "auto-generated"
    msg.set_content(body)
    try:
        with smtplib.SMTP(cfg.get("smtp") or "out.mail.virginia.edu", 25, timeout=60) as s:
            refused = s.send_message(msg)
    except (OSError, smtplib.SMTPException) as e:
        raise RuntimeError(f"could not send email: {type(e).__name__}: {e}") from None
    if refused:
        raise RuntimeError(f"the mail server refused: {', '.join(refused)}")
    return to
