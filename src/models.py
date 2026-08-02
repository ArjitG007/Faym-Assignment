"""Core data models shared across the agent.

Keeping these as plain dataclasses (no ORM/pydantic dependency) keeps the
project easy to run anywhere without extra setup, while still giving us
type safety and IDE autocomplete.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime
from enum import Enum
from typing import Optional


class ReturnStatus(str, Enum):
    """Terminal (and non-terminal) states a single line item can end up in.

    These match the values already observed in the reference workbook
    (Faym_Status_Test_Orders.xlsx), so downstream reporting stays consistent
    with existing conventions.
    """
    PENDING = "Pending"
    IN_PROGRESS = "In Progress"
    PLACED = "Return Placed"
    ALREADY_CANCELLED_REFUNDED = "Already Cancelled & Refunded"
    OUT_OF_WINDOW = "Out of window"
    NOT_YET_DELIVERED = "Not yet delivered"
    SUPPORT_NEEDED = "Support Needed"
    FAILED = "Failed"


class TaskStatus(str, Enum):
    TO_DO = "To Do"
    PENDING = "Pending"
    IN_PROGRESS = "In Progress"
    DONE = "Done"
    NEEDS_REVIEW = "Needs human review"


# Task statuses that mean "still needs processing" when read from Excel.
ACTIONABLE_TASK_STATUSES = {TaskStatus.TO_DO, TaskStatus.PENDING}

# Return statuses that count as "terminal" — no further action possible.
TERMINAL_RETURN_STATUSES = {
    ReturnStatus.PLACED,
    ReturnStatus.ALREADY_CANCELLED_REFUNDED,
    ReturnStatus.OUT_OF_WINDOW,
    ReturnStatus.FAILED,
}


@dataclass
class ReturnTask:
    """One line item (single SKU within an order) awaiting a return action."""
    row_index: int              # 1-based Excel row, for write-back
    order_id: str
    platform: str
    product_link: str
    amount: Optional[float]
    num_products: int
    order_date: Optional[datetime]
    delivery_date: Optional[datetime]
    return_window: str
    address: str
    contact_number: str
    status: TaskStatus
    sku_index: int = 0           # position within the order, after exploding
    sku_total: int = 1           # total SKUs the parent order had

    @property
    def is_actionable(self) -> bool:
        return self.status in ACTIONABLE_TASK_STATUSES


@dataclass
class ReturnResult:
    """Outcome of attempting a return for a single ReturnTask."""
    return_id: str = "N/A"
    return_status: ReturnStatus = ReturnStatus.FAILED
    refund_amount: str = "N/A"
    task_status: TaskStatus = TaskStatus.NEEDS_REVIEW
    log: str = ""
    timestamp: datetime = field(default_factory=datetime.utcnow)

    @property
    def is_terminal(self) -> bool:
        return self.return_status in TERMINAL_RETURN_STATUSES
