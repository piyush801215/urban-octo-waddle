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

COUNTRY_NAMES = {
    "DE": "Germany", "US": "United States", "GB": "United Kingdom", "UK": "United Kingdom",
    "FR": "France", "ES": "Spain", "IT": "Italy", "NL": "Netherlands", "BR": "Brazil",
    "MX": "Mexico", "CA": "Canada", "AU": "Australia", "JP": "Japan", "KR": "South Korea",
    "ID": "Indonesia", "MY": "Malaysia", "SG": "Singapore", "PH": "Philippines", "TH": "Thailand",
    "IN": "India", "TR": "Turkey", "PL": "Poland", "SE": "Sweden", "NO": "Norway", "AT": "Austria",
    "CH": "Switzerland", "BE": "Belgium", "PT": "Portugal", "AR": "Argentina", "CO": "Colombia",
    "CL": "Chile", "PE": "Peru", "SA": "Saudi Arabia", "AE": "UAE", "ZA": "South Africa",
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


def _extract_account_country(body_text: str) -> str:
    # 1. Netflix SRC footer code, e.g. "SRC: ..._en_DE_EVO" -> "Germany (DE)"
    src_match = re.search(r"src:\s*[a-z0-9_-]+_[a-z]{2}_([a-z]{2})_[a-z0-9]+", body_text, re.IGNORECASE)
    if src_match:
        cc = src_match.group(1).upper()
        name = COUNTRY_NAMES.get(cc)
        return f"{name} ({cc})" if name else cc

    # 2. Fallback: "Netflix Services <Country>"
    svc_match = re.search(r"netflix services\s+([a-z]+)", body_text, re.IGNORECASE)
    if svc_match:
        return svc_match.group(1).title()

    return "Unknown"


def _detect_sender_status(msg) -> tuple[str, str]:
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
    inspects the last 2 matching messages, checks their From address,
    and extracts the account country from the Netflix email footer.
    """
    if not IMAP_EMAIL or not IMAP_APP_PASSWORD:
        return False, "IMAP not configured"

    target = (email or "").strip().lower()
    if "@" not in target:
        return False, "Invalid email"

    mail = imaplib.IMAP4_SSL(IMAP_HOST, 993)
    try:
        mail.login(IMAP_EMAIL, IMAP_APP_PASSWORD)

        status, _ = mail.select('"[Gmail]/All Mail"', readonly=True)
        if status != "OK":
            status, _ = mail.select("INBOX", readonly=True)
        if status != "OK":
            return False, "IMAP mailbox unavailable"

        status, data = mail.search(None, "TEXT", f'"{target}"')
        if status != "OK" or not data or not data[0]:
            return False, f"No email found in IMAP for {target}"

        msg_ids = data[0].split()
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
                acct_country = _extract_account_country(_extract_body_text(msg))
                return True, f"IMAP valid ({detail}) | COUNTRY:{acct_country}"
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
