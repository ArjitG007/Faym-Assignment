"""Amazon: capable of a BATCH flow (one return session can cover every
eligible item on the order) but the agent still records a result per line
item, since the write-back requirement is always per-SKU regardless of how
efficiently the platform lets us submit the request.

Same caveat as flipkart.py applies to selectors — isolated here for easy
re-capture via `playwright codegen amazon.in`.
"""
from __future__ import annotations

import logging
from typing import Dict, List

from playwright.sync_api import TimeoutError as PWTimeoutError

from ..anti_detection import human_click, human_delay, wait_for_manual_otp
from ..models import ReturnResult, ReturnStatus, ReturnTask, TaskStatus
from .base import PlatformHandler

logger = logging.getLogger(__name__)

ORDERS_URL = "https://www.amazon.in/gp/css/order-history"


class AmazonReturnHandler(PlatformHandler):
    name = "Amazon"
    supports_batch_return = True

    def __init__(self, context, login_phone: str):
        super().__init__(context)
        self.login_phone = login_phone
        self.page = context.new_page()
        self._batch_cache: Dict[str, ReturnResult] = {}  # order_id -> shared batch outcome

    def ensure_logged_in(self) -> None:
        self.page.goto(ORDERS_URL, wait_until="domcontentloaded")
        if self.page.locator("text=Your Orders").first.is_visible(timeout=3000):
            return

        logger.info("Amazon session expired/absent — logging in")
        self.page.goto("https://www.amazon.in/ap/signin", wait_until="domcontentloaded")
        self.page.fill("input#ap_email", self.login_phone)
        human_click(self.page, "input#continue")
        wait_for_manual_otp(self.page, self.name)
        self.page.wait_for_url("**/gp/**", timeout=60_000)

    def check_eligibility(self, task: ReturnTask) -> bool:
        # Amazon's own "Return or Replace Items" page reports eligibility
        # directly per item, so we defer to the UI check inside place_return
        # rather than duplicating window-math here.
        return True

    def place_return(self, task: ReturnTask) -> ReturnResult:
        # If we already ran the batch flow for this order (a prior SKU in
        # the same order triggered it), reuse that outcome instead of
        # re-driving the whole UI flow for every remaining SKU.
        if task.order_id in self._batch_cache:
            cached = self._batch_cache[task.order_id]
            return self._result(
                cached.return_id, cached.return_status, cached.refund_amount,
                cached.task_status, cached.log + " (shared batch outcome)",
            )

        try:
            self.page.goto(ORDERS_URL, wait_until="domcontentloaded")
            self.page.fill("input#orderFilter, input[type='search']", task.order_id)
            self.page.keyboard.press("Enter")
            human_delay()

            return_btn = self.page.locator("text=Return or Replace Items").first
            if not return_btn.is_visible(timeout=5000):
                if self.page.locator("text=Refunded").first.is_visible(timeout=1000):
                    result = self._result(
                        "N/A", ReturnStatus.ALREADY_CANCELLED_REFUNDED, "N/A",
                        TaskStatus.DONE, "Order already shows as refunded on platform.",
                    )
                else:
                    result = self._result(
                        "N/A", ReturnStatus.OUT_OF_WINDOW, "N/A", TaskStatus.NEEDS_REVIEW,
                        "Return window has closed for this order (no return action available).",
                    )
                self._batch_cache[task.order_id] = result
                return result

            human_click(self.page, "text=Return or Replace Items")
            # Amazon lists every eligible item on the order here — select all
            # (batch), which is the point of this handler being batch-capable.
            checkboxes = self.page.locator("input[type='checkbox'][name*='item']")
            count = checkboxes.count()
            for i in range(count):
                checkboxes.nth(i).check()

            human_click(self.page, "select#returnReason >> nth=0")
            self.page.select_option("select#returnReason", label="No longer needed")
            human_click(self.page, "button:has-text('Continue')")
            human_click(self.page, "text=Refund to original payment method")
            human_click(self.page, "button:has-text('Confirm your return')")

            self.page.wait_for_selector("text=Return initiated", timeout=20_000)
            return_id_el = self.page.locator("text=/[0-9]{3}-[0-9]{7}-[0-9]{7}/").first
            return_id = return_id_el.inner_text(timeout=5000) if return_id_el.is_visible() else "N/A"
            refund_el = self.page.locator("text=/₹\\s?[0-9,]+/").first
            refund_amount = refund_el.inner_text(timeout=3000) if refund_el.is_visible() else str(task.amount or "N/A")

            result = self._result(
                return_id, ReturnStatus.PLACED, refund_amount, TaskStatus.DONE,
                f"Batch return placed for order {task.order_id} "
                f"({count} item(s)). Return ID: {return_id}, Refund: {refund_amount}",
            )
            self._batch_cache[task.order_id] = result
            return result

        except PWTimeoutError as exc:
            logger.warning("Amazon return flow timed out for order %s: %s", task.order_id, exc)
            raise
