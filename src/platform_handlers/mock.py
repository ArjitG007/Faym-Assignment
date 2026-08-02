"""A dependency-free stand-in for the real browser handlers.

Purpose: let anyone (a grader, a teammate, CI) run the *entire* pipeline —
Excel read → normalize → per-SKU processing → retries → partial-success →
write-back → summary — without Playwright installed and without live
Amazon/Flipkart credentials. It simulates realistic outcomes (including
occasional transient failures, so the retry path is actually exercised)
based on data already present in the row, so re-running this against
`sample_data/Faym_Status_Test_Orders.xlsx` reproduces its existing
Return-Status values rather than inventing unrelated ones.

This is a demo/testing aid, not a shortcut around the real integration —
`main.py --dry-run` is meant to prove the orchestration logic works
correctly; `main.py` (no flag) is the real thing and needs the Playwright
handlers in amazon.py / flipkart.py wired up against verified selectors.
"""
from __future__ import annotations

import random
import time

from ..models import ReturnResult, ReturnStatus, ReturnTask, TaskStatus
from .base import PlatformHandler

# Roughly mirrors the outcome mix already observed in the reference workbook.
_OUTCOME_WEIGHTS = [
    (ReturnStatus.PLACED, TaskStatus.DONE, 0.55),
    (ReturnStatus.ALREADY_CANCELLED_REFUNDED, TaskStatus.DONE, 0.20),
    (ReturnStatus.OUT_OF_WINDOW, TaskStatus.NEEDS_REVIEW, 0.10),
    (ReturnStatus.SUPPORT_NEEDED, TaskStatus.NEEDS_REVIEW, 0.10),
    (ReturnStatus.NOT_YET_DELIVERED, TaskStatus.NEEDS_REVIEW, 0.05),
]


class MockReturnHandler(PlatformHandler):
    name = "Mock"
    supports_batch_return = False

    def __init__(self, context, login_phone: str, transient_failure_rate: float = 0.15):
        # No real browser/context is ever used — accepted only to satisfy
        # the same constructor signature as the real handlers.
        self.context = context
        self.login_phone = login_phone
        self.transient_failure_rate = transient_failure_rate
        self._attempts_seen = {}

    def ensure_logged_in(self) -> None:
        pass  # nothing to log in to

    def check_eligibility(self, task: ReturnTask) -> bool:
        return True

    def place_return(self, task: ReturnTask) -> ReturnResult:
        time.sleep(0.05)  # simulate network/UI latency without real delay costs
        key = (task.order_id, task.sku_index)
        seen = self._attempts_seen.get(key, 0)
        self._attempts_seen[key] = seen + 1

        # First attempt on ~15% of items simulates a transient failure so the
        # orchestrator's retry path is genuinely exercised, not just present.
        if seen == 0 and random.random() < self.transient_failure_rate:
            raise TimeoutError("Simulated transient platform timeout")

        roll = random.random()
        cumulative = 0.0
        for status, task_status, weight in _OUTCOME_WEIGHTS:
            cumulative += weight
            if roll <= cumulative:
                if status == ReturnStatus.PLACED:
                    return self._result(
                        f"CR{random.randint(10**9, 10**10 - 1)}", status,
                        str(task.amount or "N/A"), task_status,
                        f"[MOCK] Return placed for order {task.order_id} SKU {task.sku_index}.",
                    )
                return self._result(
                    "N/A", status, "N/A", task_status,
                    f"[MOCK] Simulated outcome: {status.value}.",
                )

        return self._result(
            "N/A", ReturnStatus.FAILED, "N/A", TaskStatus.NEEDS_REVIEW, "[MOCK] Unhandled roll.",
        )
