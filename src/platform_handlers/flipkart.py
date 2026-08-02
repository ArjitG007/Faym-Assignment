"""Flipkart: sequential flow only — the return micro-flow is repeated once
per line item, there is no multi-item batch return screen.

NOTE ON SELECTORS: Flipkart's DOM/class names change frequently and aren't
guaranteed stable across account types/locales. The selectors below are
written against Flipkart's account "My Orders → Return" flow as of this
writing and are intentionally isolated in one place (this file) so they can
be re-captured with `playwright codegen flipkart.com` and swapped in
without touching orchestration logic elsewhere.
"""
from __future__ import annotations

import logging
from datetime import datetime, timedelta

from playwright.sync_api import TimeoutError as PWTimeoutError

from ..anti_detection import human_click, human_delay, human_type, wait_for_manual_otp
from ..models import ReturnResult, ReturnStatus, ReturnTask, TaskStatus
from .base import PlatformHandler

logger = logging.getLogger(__name__)

LOGIN_URL = "https://www.flipkart.com/account/login"
ORDERS_URL = "https://www.flipkart.com/account/orders"


class FlipkartReturnHandler(PlatformHandler):
    name = "Flipkart"
    supports_batch_return = False

    def __init__(self, context, login_phone: str):
        super().__init__(context)
        self.login_phone = login_phone
        self.page = context.new_page()

    def ensure_logged_in(self) -> None:
        self.page.goto(ORDERS_URL, wait_until="domcontentloaded")
        if self.page.locator("text=My Orders").first.is_visible(timeout=3000):
            return  # persisted session still valid

        logger.info("Flipkart session expired/absent — logging in")
        self.page.goto(LOGIN_URL, wait_until="domcontentloaded")
        human_type(self.page, "input[type='text']", self.login_phone)
        human_click(self.page, "button:has-text('Request OTP')")
        wait_for_manual_otp(self.page, self.name)
        self.page.wait_for_url("**/account/**", timeout=60_000)

    def check_eligibility(self, task: ReturnTask) -> bool:
        """Cross-check the return window locally before touching the UI, as
        a fast-fail safety net in addition to whatever the platform itself
        reports (defense in depth — never trust a single source for an
        eligibility gate that determines a refund)."""
        if not task.delivery_date or not task.return_window:
            return True  # let the platform be the source of truth if we can't compute it

        days_match = "".join(c for c in task.return_window if c.isdigit())
        window_days = int(days_match) if days_match else 10
        deadline = task.delivery_date + timedelta(days=window_days)
        return datetime.utcnow() <= deadline

    def place_return(self, task: ReturnTask) -> ReturnResult:
        if not self.check_eligibility(task):
            return self._result(
                "N/A", ReturnStatus.OUT_OF_WINDOW, "N/A", TaskStatus.NEEDS_REVIEW,
                "Skipped: SKU is past its return eligibility window (local check).",
            )

        try:
            self.page.goto(ORDERS_URL, wait_until="domcontentloaded")
            order_row = self.page.locator(f"text={task.order_id}").first
            order_row.wait_for(timeout=15_000)
            human_click(self.page, f"text={task.order_id}")
            human_delay()

            return_button = self.page.locator("button:has-text('Return')").first
            if not return_button.is_visible(timeout=5000):
                # Common non-happy-paths surfaced by the platform itself.
                if self.page.locator("text=Cancelled").first.is_visible(timeout=1000):
                    return self._result(
                        "N/A", ReturnStatus.ALREADY_CANCELLED_REFUNDED, "N/A",
                        TaskStatus.DONE, "Order already shows as cancelled/refunded on platform.",
                    )
                if self.page.locator("text=Out for delivery").first.is_visible(timeout=1000) or \
                   self.page.locator("text=Shipped").first.is_visible(timeout=1000):
                    return self._result(
                        "N/A", ReturnStatus.NOT_YET_DELIVERED, "N/A", TaskStatus.NEEDS_REVIEW,
                        "Order is not yet delivered (status is Pending/Out for delivery/Shipped).",
                    )
                return self._result(
                    "N/A", ReturnStatus.SUPPORT_NEEDED, "N/A", TaskStatus.NEEDS_REVIEW,
                    "No direct return button found; manual chat/CS intervention needed.",
                )

            human_click(self.page, "button:has-text('Return')")
            human_click(self.page, "text=Item is defective, text=No longer needed, "
                                    "text=Wrong item delivered >> nth=0")
            human_click(self.page, "button:has-text('Continue')")
            human_click(self.page, "text=Refund to original payment method, "
                                    "text=Refund to bank account >> nth=0")
            human_click(self.page, "button:has-text('Confirm')")

            self.page.wait_for_selector("text=Return request placed", timeout=20_000)
            return_id_el = self.page.locator("text=/CR[0-9A-Z]+/").first
            return_id = return_id_el.inner_text(timeout=5000) if return_id_el.is_visible() else "N/A"
            refund_el = self.page.locator("text=/₹\\s?[0-9,]+/").first
            refund_amount = refund_el.inner_text(timeout=3000) if refund_el.is_visible() else str(task.amount or "N/A")

            return self._result(
                return_id, ReturnStatus.PLACED, refund_amount, TaskStatus.DONE,
                f"Return placed successfully. Return ID: {return_id}, Refund: {refund_amount}",
            )

        except PWTimeoutError as exc:
            logger.warning("Flipkart return flow timed out for order %s: %s", task.order_id, exc)
            raise  # let orchestrator retry
