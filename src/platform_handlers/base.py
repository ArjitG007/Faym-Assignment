"""Strategy-pattern interface every platform handler must implement.

Adding a new marketplace = writing one new subclass; the orchestrator never
needs to change.
"""
from __future__ import annotations

from abc import ABC, abstractmethod
from datetime import datetime
from typing import TYPE_CHECKING, Any

from ..models import ReturnResult, ReturnStatus, ReturnTask, TaskStatus

if TYPE_CHECKING:
    # Only needed for type hints — importing playwright for real here would
    # force it to be installed even for `--dry-run`, which defeats the point.
    from playwright.sync_api import BrowserContext


class PlatformHandler(ABC):
    """One instance per platform (Amazon, Flipkart, ...)."""

    name: str
    supports_batch_return: bool = False  # True = one flow can cover multiple SKUs at once

    def __init__(self, context: "BrowserContext | Any"):
        self.context = context

    @abstractmethod
    def ensure_logged_in(self) -> None:
        """Navigate to the platform and complete login if the persisted
        session has expired. Must be idempotent — a no-op if already logged in."""

    @abstractmethod
    def check_eligibility(self, task: ReturnTask) -> bool:
        """Return False (and let the caller record Out-of-window/Not-yet-
        delivered) before attempting any return-flow UI interaction."""

    @abstractmethod
    def place_return(self, task: ReturnTask) -> ReturnResult:
        """Drive the actual return micro-flow for one line item and return
        the captured outcome. Must never raise on expected business
        failures (out of window, not eligible) — those are normal results,
        not exceptions. Exceptions are reserved for unexpected technical
        failures (selector not found, timeout, navigation error), which the
        orchestrator will retry."""

    # --- shared helper available to all subclasses ---
    def _result(
        self,
        return_id: str,
        return_status: ReturnStatus,
        refund_amount: str,
        task_status: TaskStatus,
        log: str,
    ) -> ReturnResult:
        return ReturnResult(
            return_id=return_id,
            return_status=return_status,
            refund_amount=refund_amount,
            task_status=task_status,
            log=log,
            timestamp=datetime.utcnow(),
        )
