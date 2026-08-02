"""Ties together Excel I/O, platform handlers, and the anti-detection layer
into the end-to-end run loop described in the spec:

  1. Read next pending task
  2. Open/reuse the right platform's browser
  3. Initiate the return
  4. Capture return ID, status, refund amount
  5. Write back to Excel — per line item
  6. Mark Done / flag for human review

Partial-success handling: SKUs are processed independently (own try/except,
own retry budget, own write-back). One SKU failing never blocks or drops
another SKU on the same order.
"""
from __future__ import annotations

import logging
from collections import defaultdict
from typing import Dict, List, Type

from .excel_io import read_pending_tasks, write_result
from .models import ReturnResult, ReturnStatus, ReturnTask, TaskStatus
from .platform_handlers.base import PlatformHandler
from .platform_handlers.mock import MockReturnHandler

logger = logging.getLogger(__name__)


class ReturnAutomationOrchestrator:
    def __init__(
        self,
        workbook_path: str,
        profile_dir: str,
        amazon_login_phone: str,
        flipkart_login_phone: str,
        max_retries: int = 2,
        headless: bool = False,
        dry_run: bool = False,
    ):
        """
        dry_run: when True, no browser/Playwright is launched at all — every
        platform is served by MockReturnHandler. This is what makes the
        pipeline runnable and demoable (retries, partial-success, write-back,
        summary stats) without Playwright installed and without live
        Amazon/Flipkart credentials.
        """
        self.workbook_path = workbook_path
        self.max_retries = max_retries
        self.dry_run = dry_run
        self._handlers: Dict[str, PlatformHandler] = {}
        self._login_phones = {"amazon": amazon_login_phone, "flipkart": flipkart_login_phone}

        if dry_run:
            self.context = None
            self._human_delay = lambda *a, **k: None
        else:
            # Imported lazily so `--dry-run` never requires Playwright to be
            # installed at all.
            from .anti_detection import human_delay, launch_persistent_browser
            self.context = launch_persistent_browser(profile_dir, headless=headless)
            self._human_delay = human_delay

    def _get_handler(self, platform: str) -> PlatformHandler:
        key = platform.strip().lower()
        if key not in self._handlers:
            if self.dry_run:
                handler = MockReturnHandler(self.context, self._login_phones.get(key, ""))
            else:
                from .platform_handlers.amazon import AmazonReturnHandler
                from .platform_handlers.flipkart import FlipkartReturnHandler
                registry: Dict[str, Type[PlatformHandler]] = {
                    "amazon": AmazonReturnHandler,
                    "flipkart": FlipkartReturnHandler,
                }
                handler_cls = registry.get(key)
                if handler_cls is None:
                    raise ValueError(f"No handler registered for platform '{platform}'")
                handler = handler_cls(self.context, self._login_phones.get(key, ""))
            handler.ensure_logged_in()
            self._handlers[key] = handler
        return self._handlers[key]

    def _process_line_item(self, task: ReturnTask) -> ReturnResult:
        handler = self._get_handler(task.platform)
        attempt = 0
        last_exc: Exception | None = None

        while attempt <= self.max_retries:
            try:
                result = handler.place_return(task)
                return result
            except Exception as exc:  # noqa: BLE001 — deliberately broad: any
                # unexpected technical failure should retry, not crash the run.
                attempt += 1
                last_exc = exc
                logger.warning(
                    "Attempt %d/%d failed for order %s SKU %d/%d: %s",
                    attempt, self.max_retries + 1, task.order_id,
                    task.sku_index, task.sku_total, exc,
                )
                self._human_delay(1.0, 3.0)

        # Exhausted retries — flag for human review rather than losing the item.
        return ReturnResult(
            return_id="N/A",
            return_status=ReturnStatus.FAILED,
            refund_amount="N/A",
            task_status=TaskStatus.NEEDS_REVIEW,
            log=f"Failed after {self.max_retries + 1} attempts. Last error: {last_exc}",
        )

    def run(self) -> Dict[str, List[ReturnResult]]:
        tasks = read_pending_tasks(self.workbook_path)
        results_by_order: Dict[str, List[ReturnResult]] = defaultdict(list)

        # Group by order so we can report an order-level summary, even
        # though every SKU is processed and written back independently.
        tasks_by_order: Dict[str, List[ReturnTask]] = defaultdict(list)
        for t in tasks:
            tasks_by_order[t.order_id].append(t)

        for order_id, order_tasks in tasks_by_order.items():
            logger.info("Processing order %s (%d line item(s))", order_id, len(order_tasks))
            for task in order_tasks:
                result = self._process_line_item(task)
                write_result(self.workbook_path, task, result)
                results_by_order[order_id].append(result)
                self._human_delay()  # pace requests between items, not just within a flow

            all_terminal = all(r.is_terminal for r in results_by_order[order_id])
            outcome = "DONE" if all_terminal else "NEEDS HUMAN REVIEW (partial)"
            logger.info("Order %s finished: %s", order_id, outcome)

        self._print_summary(results_by_order)
        return results_by_order

    @staticmethod
    def _print_summary(results_by_order: Dict[str, List[ReturnResult]]) -> None:
        total_items = sum(len(v) for v in results_by_order.values())
        placed = sum(
            1 for v in results_by_order.values() for r in v
            if r.return_status == ReturnStatus.PLACED
        )
        needs_review = sum(
            1 for v in results_by_order.values() for r in v
            if r.task_status == TaskStatus.NEEDS_REVIEW
        )
        print("\n=== Run Summary ===")
        print(f"Orders processed : {len(results_by_order)}")
        print(f"Line items total : {total_items}")
        print(f"Returns placed   : {placed}")
        print(f"Needs review     : {needs_review}")
