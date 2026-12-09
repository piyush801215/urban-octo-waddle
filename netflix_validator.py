
import os
from urllib.parse import urlparse
from curl_cffi.requests import AsyncSession

PROXY_SERVER = os.environ.get("PROXY_SERVER", "").replace("[", "").replace("]", "").strip()
PROXY_USERNAME = os.environ.get("PROXY_USERNAME", "").strip()
PROXY_PASSWORD = os.environ.get("PROXY_PASSWORD", "").strip()
USE_PROXY_FOR_COOKIE = os.environ.get("USE_PROXY_FOR_COOKIE", "false").strip().lower() in (
    "1",
    "true",
    "yes",
)


def _build_proxy_url() -> str | None:
    if not USE_PROXY_FOR_COOKIE or not PROXY_SERVER:
        return None
    raw = PROXY_SERVER

    if "://" not in raw and "@" not in raw:
        parts = raw.split(":")
        if len(parts) == 4:
            host, port, user, pwd = [p.strip() for p in parts]
            return f"http://{user}:{pwd}@{host}:{port}"
        if len(parts) == 2:
            host, port = [p.strip() for p in parts]
            if PROXY_USERNAME and PROXY_PASSWORD:
                return f"http://{PROXY_USERNAME}:{PROXY_PASSWORD}@{host}:{port}"
            return f"http://{host}:{port}"

    candidate = raw if "://" in raw else f"http://{raw}"
    parsed = urlparse(candidate)
    if parsed.hostname and parsed.port:
        user = PROXY_USERNAME or (parsed.username or "")
        pwd = PROXY_PASSWORD or (parsed.password or "")
        scheme = parsed.scheme or "http"
        if user and pwd:
            return f"{scheme}://{user}:{pwd}@{parsed.hostname}:{parsed.port}"
        return f"{scheme}://{parsed.hostname}:{parsed.port}"

    return raw


def _parse_cookie_header(cookie_str: str) -> dict[str, str]:
    cookies: dict[str, str] = {}
    cleaned = cookie_str.strip()
    if cleaned.lower().startswith("cookie:"):
        cleaned = cleaned.split(":", 1)[1].strip()
    for part in cleaned.split(";"):
        part = part.strip()
        if "=" in part:
            k, v = part.split("=", 1)
            cookies[k.strip()] = v.strip()
    return cookies


async def check_cookie_valid(cookie_str: str) -> tuple[bool, str]:
    if not cookie_str or not cookie_str.strip():
        return False, "Missing cookie"

    cookies_dict = _parse_cookie_header(cookie_str)
    if not cookies_dict:
        return False, "Invalid cookie format"

    proxy_url = _build_proxy_url()
    proxies = {"http": proxy_url, "https": proxy_url} if proxy_url else None

    headers = {
        "User-Agent": (
            "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
            "AppleWebKit/537.36 (KHTML, like Gecko) "
            "Chrome/131.0.0.0 Safari/537.36"
        ),
        "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,image/avif,image/webp,*/*;q=0.8",
        "Accept-Language": "en-US,en;q=0.9",
        "Upgrade-Insecure-Requests": "1",
    }

    try:
        async with AsyncSession(impersonate="chrome131", timeout=25) as session:
            resp = await session.get(
                "https://www.netflix.com/youraccount",
                cookies=cookies_dict,
                headers=headers,
                proxies=proxies,
                allow_redirects=True,
            )
            final_url = str(resp.url).lower()
            body = " ".join((resp.text or "").lower().split())

            print(
                f"[cookie-check] status={resp.status_code} url={final_url} len={len(resp.text or '')}",
                flush=True,
            )

            if "/login" in final_url or ("sign in" in body[:4000] and "membership" not in body):
                return False, f"Cookie expired or redirected to login ({final_url})"

            auth_markers = [
                "membership & billing",
                "account",
                "profiles",
                "who's watching?",
                "manage profiles",
                "plan details",
                "sign out of all devices",
            ]
            if resp.status_code == 200 and any(m in body for m in auth_markers):
                return True, f"Valid cookie session ({final_url})"

            return False, f"Unclear cookie response status={resp.status_code} url={final_url}"

    except Exception as exc:
        print(f"[cookie-check] error: {type(exc).__name__}: {exc}", flush=True)
        return False, f"Cookie check error: {type(exc).__name__}: {exc}"


async def check_netflix_credentials(email: str, password: str) -> tuple[bool, str]:
    """Compatibility entry point imported by bot.py."""
    if not email or not password:
        return False, "Invalid credentials: missing email or password"

    if "|" in password:
        _, cookie_str = password.split("|", 1)
        return await check_cookie_valid(cookie_str)

    return False, "Invalid credentials: missing cookie (use password|cookie)"
