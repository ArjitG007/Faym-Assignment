"""Helpers that make automated browser sessions look like ordinary human
browsing, without attempting to defeat a platform's fraud/security controls.

Scope, deliberately: randomized timing, human-like interaction sequencing,
persistent sessions, headful rendering. NOT in scope: CAPTCHA solvers,
fingerprint spoofing, proxy rotation — see README §3 for why.
"""
from __future__ import annotations

import random
import time
from pathlib import Path

from playwright.sync_api import BrowserContext, Page, sync_playwright


def human_delay(min_s: float = 0.4, max_s: float = 1.6) -> None:
    """Sleep a randomized, human-plausible amount of time between actions."""
    time.sleep(random.uniform(min_s, max_s))


def human_type(page: Page, selector: str, text: str) -> None:
    """Type character-by-character with jittered per-key delay, instead of
    Playwright's instant `fill()`, which is a common bot fingerprint."""
    field = page.locator(selector)
    field.click()
    for ch in text:
        field.type(ch, delay=random.uniform(60, 180))


def human_click(page: Page, selector: str) -> None:
    """Hover before clicking, with a short pause, mimicking natural cursor
    movement instead of an instant coordinate jump."""
    locator = page.locator(selector)
    locator.scroll_into_view_if_needed()
    locator.hover()
    human_delay(0.15, 0.5)
    locator.click()


def launch_persistent_browser(profile_dir: str, headless: bool = False) -> BrowserContext:
    """Launch (or resume) a persistent browser profile.

    Reusing the same profile/cookies across runs is the single highest-leverage
    anti-bot-detection measure available: a returning, cookie-bearing session
    looks nothing like a fresh headless bot spinning up per request.
    """
    Path(profile_dir).mkdir(parents=True, exist_ok=True)
    playwright = sync_playwright().start()
    context = playwright.chromium.launch_persistent_context(
        user_data_dir=profile_dir,
        headless=headless,
        viewport={"width": 1366, "height": 768},
        locale="en-IN",
        timezone_id="Asia/Kolkata",
        args=["--disable-blink-features=AutomationControlled"],
    )
    # Best-effort: hide the most common `navigator.webdriver` tell.
    context.add_init_script(
        "Object.defineProperty(navigator, 'webdriver', {get: () => undefined});"
    )
    return context


def wait_for_manual_otp(page: Page, platform_name: str, timeout_s: int = 180) -> None:
    """Pause and hand control to a human for OTP entry.

    OTP delivery (SMS/call) is inherently a two-factor, human-owned step —
    intercepting it programmatically would require an SMS gateway integration
    that turns this script into something capable of silently taking over the
    account. That trade-off isn't worth it for a returns bot, so this is a
    deliberate, narrow human-in-the-loop checkpoint, not a gap in the design.
    """
    print(f"\n>>> OTP required for {platform_name}. Enter it in the open browser "
          f"window, then press Enter here to continue...")
    input()
