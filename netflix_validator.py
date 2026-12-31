import email as email_lib
from email.header import decode_header
import imaplib
import os
import re

IMAP_HOST = os.environ.get("IMAP_HOST", "imap.gmail.com").strip()
IMAP_EMAIL = os.environ.get("IMAP_EMAIL", "").strip()
IMAP_APP_PASSWORD = os.environ.get("IMAP_APP_PASSWORD", "").strip()

VALID_NETFLIX_SENDERS = (
    "info@members.netflix.com",
    "info@account.netflix.com",
)
INVALID_NETFLIX_SENDERS = (
    "info@join.netflix.com",
)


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


def _detect_sender_status(msg) -> tuple[str, str]:
    """
    Checks outer From/Reply-To/X-Original-From first, then forwarded body text.
    Returns ('valid' | 'invalid' | 'unknown', matched_sender_or_from).
    """
    header_blob = " ".join(
        [
            _decode_header(msg.get("From", "")),
            _decode_header(msg.get("Reply-To", "")),
            _decode_header(msg.get("X-Original-From", "")),
        ]
    ).lower()

    for s in VALID_NETFLIX_SENDERS:
        if s in header_blob:
            return "valid", s
    for s in INVALID_NETFLIX_SENDERS:
        if s in header_blob:
            return "invalid", s

    # Fallback for forwarded emails where outer From is rewritten
    body = _extract_body_text(msg)
    for s in VALID_NETFLIX_SENDERS:
        if s in body:
            return "valid", f"{s} (forwarded)"
    for s in INVALID_NETFLIX_SENDERS:
        if s in body:
            return "invalid", f"{s} (forwarded)"

    raw_from = _decode_header(msg.get("From", "")).strip() or "unknown"
    return "unknown", raw_from


async def check_netflix_credentials(email: str, password: str = "") -> tuple[bool, str]:
    """
    Searches Gmail ([Gmail]/All Mail, fallback INBOX) for `email`,
    inspects the last 2 matching messages, and checks their From address.
    """
    if not IMAP_EMAIL or not IMAP_APP_PASSWORD:
        return False, "IMAP not configured"

    target = (email or "").strip().lower()
    if "@" not in target:
        return False, "Invalid email"

    mail = imaplib.IMAP4_SSL(IMAP_HOST, 993)
    try:
        mail.login(IMAP_EMAIL, IMAP_APP_PASSWORD)

        # Prefer Gmail All Mail so archived/labeled emails are found too
        status, _ = mail.select('"[Gmail]/All Mail"', readonly=True)
        if status != "OK":
            status, _ = mail.select("INBOX", readonly=True)
        if status != "OK":
            return False, "IMAP mailbox unavailable"

        # Search for any message mentioning the target email (header or body)
        status, data = mail.search(None, "TEXT", f'"{target}"')
        if status != "OK" or not data or not data[0]:
            return False, f"No email found in IMAP for {target}"

        msg_ids = data[0].split()
        # Take only the last 2 matching messages (newest first)
        last_two = list(reversed(msg_ids[-2:]))

        seen_senders = []
        for msg_id in last_two:
            ok, msg_data = mail.fetch(msg_id, "(RFC822)")
            if ok != "OK" or not msg_data or not isinstance(msg_data[0], tuple):
                continue

            msg = email_lib.message_from_bytes(msg_data[0][1])
            verdict, detail = _detect_sender_status(msg)
            seen_senders.append(detail)

            if verdict == "valid":
                return True, f"IMAP valid ({detail})"
            if verdict == "invalid":
                return False, f"IMAP invalid ({detail})"

        return False, f"Last 2 messages had unknown From: {', '.join(seen_senders) or 'none'}"
    except Exception as exc:
        return False, f"IMAP error: {type(exc).__name__}: {exc}"
    finally:
        try:
            mail.logout()
        except Exception:
            pass
