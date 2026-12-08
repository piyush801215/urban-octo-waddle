import os
from playwright.async_api import async_playwright

PROXY_SERVER = os.environ.get("PROXY_SERVER", "").strip()
PROXY_USERNAME = os.environ.get("PROXY_USERNAME", "").strip()
PROXY_PASSWORD = os.environ.get("PROXY_PASSWORD", "").strip()


def _build_proxy_config() -> dict | None:
    if not PROXY_SERVER:
        return None
    proxy = {"server": PROXY_SERVER}
    if PROXY_USERNAME:
        proxy["username"] = PROXY_USERNAME
    if PROXY_PASSWORD:
        proxy["password"] = PROXY_PASSWORD
    return proxy


async def _first_visible(page, selectors: list[str]):
    for selector in selectors:
        locator = page.locator(selector)
        count = await locator.count()
        for i in range(min(count, 5)):
            item = locator.nth(i)
            try:
                if await item.is_visible():
                    return item
            except Exception:
                continue
    return None


async def _submit_step(page) -> None:
    button_selectors = [
        'button[type="submit"]',
        'button:has-text("Continue")',
        'button:has-text("Sign In")',
        'button:has-text("Next")',
        '[data-uia*="login"] button',
        '[data-uia*="submit"]',
    ]
    btn = await _first_visible(page, button_selectors)
    if btn:
        await btn.click()
    else:
        await page.keyboard.press("Enter")


async def check_netflix_credentials(email: str, password: str) -> tuple[bool, str]:
    """
    Returns (is_valid, status_or_reason).
    Note: If Netflix triggers a challenge/error without proving bad credentials,
    caller can keep or re-queue the account instead of permanently discarding it.
    """
    proxy_cfg = _build_proxy_config()

    async with async_playwright() as p:
        browser = await p.chromium.launch(
            headless=True,
            args=[
                "--no-sandbox",
                "--disable-dev-shm-usage",
                "--disable-blink-features=AutomationControlled",
            ],
        )
        context = await browser.new_context(
            proxy=proxy_cfg,
            viewport={"width": 1366, "height": 768},
            user_agent=(
                "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
                "AppleWebKit/537.36 (KHTML, like Gecko) "
                "Chrome/131.0.0.0 Safari/537.36"
            ),
        )
        await context.add_init_script(
            "Object.defineProperty(navigator, 'webdriver', { get: () => undefined });"
        )
        page = await context.new_page()

        try:
            await page.goto(
                "https://www.netflix.com/signin",
                wait_until="networkidle",
                timeout=40000,
            )
            await page.wait_for_timeout(1500)

            email_input = await _first_visible(
                page,
                [
                    'input[name="userLoginId"]',
                    'input[data-uia="login-field"]',
                    'input[autocomplete="email"]',
                    'input[type="email"]',
                    'input[type="text"]',
                ],
            )
            if not email_input:
                snippet = (await page.inner_text("body"))[:200].replace("\n", " ")
                return False, f"No email input on {page.url} | text={snippet}"

            await email_input.click()
            await email_input.fill(email)
            await _submit_step(page)
            await page.wait_for_timeout(3000)

            # Some flows show password right away or after submitting email
            pw_input = await _first_visible(
                page,
                [
                    'input[name="password"]',
                    'input[data-uia="password-field"]',
                    'input[autocomplete="current-password"]',
                    'input[type="password"]',
                ],
            )
            if pw_input and password:
                await pw_input.click()
                await pw_input.fill(password)
                await _submit_step(page)
                await page.wait_for_timeout(3500)

            current_url = page.url.lower()
            body_text = (await page.inner_text("body")).lower()
            compact_text = " ".join(body_text.split())

            # Explicit bad credentials
            bad_cred_markers = [
                "incorrect password",
                "wrong password",
                "sorry, we can't find an account",
                "can't find an account with this email",
                "no account found with this email",
                "doesn't match our records",
            ]
            if any(m in compact_text for m in bad_cred_markers):
                return False, f"Rejected credentials on {current_url}"

            # Code sent / verification prompt or logged-in / profile screen
            valid_markers = [
                "enter the code",
                "code we sent",
                "sign-in code",
                "verification code",
                "check your email",
                "check your phone",
                "send code",
                "who's watching?",
                "manage profiles",
                "add profile",
            ]
            if (
                any(path in current_url for path in ["/browse", "/youraccount", "/profiles", "/manageprofiles"])
                or any(m in compact_text for m in valid_markers)
            ):
                return True, f"Valid / code flow reached ({current_url})"

            return False, f"Unclear state url={current_url} | sample={compact_text[:180]}"

        except Exception as e:
            return False, f"Exception: {type(e).__name__}: {e}"
        finally:
            await browser.close()
