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
            await page.goto("https://www.netflix.com/login", wait_until="domcontentloaded", timeout=35000)

            await page.fill('input[name="userLoginId"]', email)
            await page.fill('input[name="password"]', password)

            async with page.expect_navigation(wait_until="domcontentloaded", timeout=25000):
                await page.click('button[type="submit"]')

            current_url = page.url.lower()
            body_text = (await page.inner_text("body")).lower()

            if any(phrase in body_text for phrase in [
                "incorrect password",
                "sorry, we can't find an account",
                "wrong password",
                "can't find an account with this email",
            ]):
                return False, "Invalid email or password"

            if any(phrase in body_text for phrase in [
                "enter the code",
                "verify your",
                "captcha",
                "something went wrong",
            ]) and "/browse" not in current_url:
                return False, "Login blocked by challenge or verification screen"

            if "/browse" in current_url or "/youraccount" in current_url or "who's watching?" in body_text:
                return True, "Logged in successfully"

            return False, f"Unexpected post-login state ({current_url})"

        except Exception as e:
            return False, f"Browser/proxy error: {e}"
        finally:
            await browser.close()
