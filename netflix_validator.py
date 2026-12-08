import os
from playwright.async_api import async_playwright

PROXY_SERVER = os.environ.get("PROXY_SERVER", "").strip()
PROXY_USERNAME = os.environ.get("PROXY_USERNAME", "").strip()
PROXY_PASSWORD = os.environ.get("PROXY_PASSWORD", "").strip()


def _build_proxy_config() -> dict | None:
    if not PROXY_SERVER:
        return None
    cfg = {"server": PROXY_SERVER}
    if PROXY_USERNAME:
        cfg["username"] = PROXY_USERNAME
    if PROXY_PASSWORD:
        cfg["password"] = PROXY_PASSWORD
    return cfg


async def _find_visible_input(page, selectors: list[str]):
    for sel in selectors:
        loc = page.locator(sel).first
        try:
            if await loc.count() > 0 and await loc.is_visible():
                return loc
        except Exception:
            continue
    return None


async def _click_submit(page) -> None:
    submit_selectors = [
        'button[type="submit"]',
        'button:has-text("Continue")',
        'button:has-text("Sign In")',
        'button:has-text("Next")',
    ]
    for sel in submit_selectors:
        btn = page.locator(sel).first
        try:
            if await btn.count() > 0 and await btn.is_visible():
                await btn.click()
                return
        except Exception:
            continue
    await page.keyboard.press("Enter")


async def check_netflix_credentials(email: str, password: str) -> tuple[bool, str]:
    proxy_cfg = _build_proxy_config()

    async with async_playwright() as p:
        browser = await p.chromium.launch(headless=True)
        context = await browser.new_context(
            proxy=proxy_cfg,
            user_agent=(
                "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
                "AppleWebKit/537.36 (KHTML, like Gecko) "
                "Chrome/131.0.0.0 Safari/537.36"
            ),
        )
        page = await context.new_page()

        try:
            await page.goto("https://www.netflix.com/signin", wait_until="domcontentloaded", timeout=35000)
            await page.wait_for_timeout(1500)

            email_input = await _find_visible_input(
                page,
                [
                    'input[name="userLoginId"]',
                    'input[type="email"]',
                    'input[autocomplete="email"]',
                    'input[name="email"]',
                ],
            )
            if not email_input:
                return False, "Email input not found on /signin"

            await email_input.fill(email)
            await _click_submit(page)
            await page.wait_for_timeout(2500)

            # Check if a password input appeared on the same or next step
            pw_input = await _find_visible_input(
                page,
                [
                    'input[name="password"]',
                    'input[type="password"]',
                    'input[autocomplete="current-password"]',
                ],
            )
            if pw_input:
                await pw_input.fill(password)
                await _click_submit(page)
                await page.wait_for_timeout(3000)

            current_url = page.url.lower()
            body_text = (await page.inner_text("body")).lower()

            # Explicit invalid account / password messages
            invalid_phrases = [
                "incorrect password",
                "wrong password",
                "sorry, we can't find an account",
                "can't find an account with this email",
                "no account found with this email",
                "please enter a valid email",
            ]
            if any(phrase in body_text for phrase in invalid_phrases):
                return False, "Account or password rejected on /signin"

            # Code sent / verification prompt or successful login screen
            code_or_success_phrases = [
                "enter the code",
                "code we sent",
                "sign-in code",
                "verification code",
                "check your email",
                "check your phone",
                "who's watching?",
                "manage profiles",
            ]
            if (
                any(p in current_url for p in ["/browse", "/youraccount", "/profiles"])
                or any(phrase in body_text for phrase in code_or_success_phrases)
            ):
                return True, "Sign-in progressed (code sent or logged in)"

            return False, f"Unrecognized /signin response ({current_url})"

        except Exception as e:
            return False, f"Browser/proxy error: {e}"
        finally:
            await browser.close()
