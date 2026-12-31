import email as email_lib
from email.header import decode_header
import imaplib
import os
import re

IMAP_HOST = os.environ.get("IMAP_HOST", "imap.gmail.com").strip()
IMAP_EMAIL = os.environ.get("IMAP_EMAIL", "").strip()
IMAP_APP_PASSWORD = os.environ.get("IMAP_APP_PASSWORD", "").strip()

VALID_NETFLIX_SENDERS = {
    "info@members.netflix.com",
    "info@account.netflix.com",
}
INVALID_NETFLIX_SENDERS = {
    "info@join.netflix.com",
}


def _decode_header(value: str) -> str:
    if not value:
        return ""
    parts = decode_header(value)
    out = []
    for part, charset in parts:
        if isinstance(part, bytes):
            out.append(part.decode(charset or "utf-8", errors="replace"))
        else:
            out.append(part)
    return "".join(out)


def _extract_sender_addr(from_header: str) -> str:
    decoded = _decode_header(from_header or "").lower()
    match = re.search(r"<([^>]+)>", decoded)
    return (match.group(1) if match else decoded).strip()


def _extract_body_text(msg) -> str:
    chunks = []
    if msg.is_multipart():
        for part in msg.walk():
            if "attachment" in str(part.get("Content-Disposition") or ""):
                continue
            payload = part.get_payload(decode=True)
            if not payload:
                continue
            charset = part.get_content_charset() or "utf-8"
            chunks.append(payload.decode(charset, errors="replace"))
    else:
        payload = msg.get_payload(decode=True)
        if payload:
            charset = msg.get_content_charset() or "utf-8"
            chunks.append(payload.decode(charset, errors="replace"))
    return "\n".join(chunks).lower()


async def check_netflix_credentials(email: str, password: str = "", lookback_msgs: int = 50) -> tuple[bool, str]:
    """
    Async validator called by bot.py.
    Checks the latest IMAP message for `email` and classifies by Netflix From header:
    - info@members.netflix.com / info@account.netflix.com -> (True, reason)
    - info@join.netflix.com -> (False, reason)
    - anything else / not found -> (False, reason) so bot.py doesn't sell unverified rows
    """
    if not IMAP_EMAIL or not IMAP_APP_PASSWORD:
        return False, "IMAP not configured"

    target = (email or "").strip().lower()
    if "@" not in target:
        return False, "Invalid email"

    mail = imaplib.IMAP4_SSL(IMAP_HOST, 993)
    try:
        mail.login(IMAP_EMAIL, IMAP_APP_PASSWORD)
        status, select_data = mail.select("INBOX", readonly=True)
        if status != "OK" or not select_data or not select_data[0]:
            return False, "IMAP INBOX unavailable"

        total_msgs = int(select_data[0])
        if total_msgs <= 0:
            return False, "IMAP INBOX empty"

        start_id = max(1, total_msgs - lookback_msgs + 1)
        for msg_id in range(total_msgs, start_id - 1, -1):
            ok, msg_data = mail.fetch(str(msg_id).encode(), "(RFC822)")
            if ok != "OK" or not msg_data or not isinstance(msg_data[0], tuple):
                continue

            msg = email_lib.message_from_bytes(msg_data[0][1])
            recipients = " ".join(
                filter(
                    None,
                    [
                        msg.get("To", ""),
                        msg.get("Delivered-To", ""),
                        msg.get("X-Original-To", ""),
                        msg.get("X-Forwarded-To", ""),
                        msg.get("Cc", ""),
                    ],
                )
            ).lower()
            body = _extract_body_text(msg)

            if target not in recipients and target not in body:
                continue

            sender = _extract_sender_addr(msg.get("From", ""))
            if sender in VALID_NETFLIX_SENDERS:
                return True, f"IMAP valid ({sender})"
            if sender in INVALID_NETFLIX_SENDERS:
                return False, f"IMAP invalid ({sender})"
            return False, f"IMAP unknown sender ({sender or 'none'})"

        return False, "No matching Netflix email in recent INBOX"
    except Exception as exc:
        return False, f"IMAP error: {type(exc).__name__}: {exc}"
    finally:
        try:
            mail.logout()
        except Exception:
            pass
