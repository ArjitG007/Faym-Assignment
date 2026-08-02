"""Reads pending return tasks from Excel, normalizes multi-SKU orders into
individual line items, and writes results back at the line-item level.

Design note: the source workbook occasionally stores several product links
in a single cell for one order (newline-separated). The assignment requires
write-back *per line item*, so we explode those rows into one ReturnTask per
SKU here, at the boundary — nothing downstream needs to know the input was
ever bundled.
"""
from __future__ import annotations

import logging
import re
from datetime import datetime
from typing import List, Optional

import openpyxl
from openpyxl.worksheet.worksheet import Worksheet

from .models import ReturnResult, ReturnTask, TaskStatus

logger = logging.getLogger(__name__)

# Column layout matching the reference workbook (Faym_Status_Test_Orders.xlsx).
# Kept as an explicit map (not positional magic numbers) so a schema change
# only requires editing this dict.
COLUMNS = {
    "address": "A",
    "contact_number": "B",
    "product_link": "C",
    "amount": "D",
    "no_of_product": "E",
    "order_date": "F",
    "order_id": "G",
    "delivery_date": "H",
    "return_window": "I",
    "status": "J",
    "platform": "K",
    "refund_id": "L",
    "return_status": "M",
    "refund_amount": "N",
    "timestamp": "O",
    "log": "P",
}
HEADER_ROW = 1
FIRST_DATA_ROW = 2

_URL_RE = re.compile(r"https?://\S+")


def _split_product_links(raw: Optional[str]) -> List[str]:
    """Extract one or more product URLs from a possibly multi-line cell."""
    if not raw:
        return [""]
    links = _URL_RE.findall(str(raw))
    return links if links else [str(raw).strip()]


def _safe_str(value) -> str:
    return "" if value is None else str(value).strip()


def load_workbook(path: str):
    return openpyxl.load_workbook(path, data_only=True)


def read_pending_tasks(path: str, sheet_name: str = "Sheet1") -> List[ReturnTask]:
    """Read the workbook and return one ReturnTask per SKU (already exploded),
    filtered to only actionable (Pending/To Do) rows.
    """
    wb = load_workbook(path)
    ws: Worksheet = wb[sheet_name]

    tasks: List[ReturnTask] = []
    for row in range(FIRST_DATA_ROW, ws.max_row + 1):
        order_id = _safe_str(ws[f"{COLUMNS['order_id']}{row}"].value)
        if not order_id:
            continue  # blank spacer row

        status_raw = _safe_str(ws[f"{COLUMNS['status']}{row}"].value) or "Pending"
        try:
            status = TaskStatus(status_raw)
        except ValueError:
            status = TaskStatus.PENDING

        product_links = _split_product_links(ws[f"{COLUMNS['product_link']}{row}"].value)
        sku_total = len(product_links)

        for sku_idx, link in enumerate(product_links, start=1):
            task = ReturnTask(
                row_index=row,
                order_id=order_id,
                platform=_safe_str(ws[f"{COLUMNS['platform']}{row}"].value),
                product_link=link,
                amount=_to_float(ws[f"{COLUMNS['amount']}{row}"].value),
                num_products=_to_int(ws[f"{COLUMNS['no_of_product']}{row}"].value),
                order_date=_to_datetime(ws[f"{COLUMNS['order_date']}{row}"].value),
                delivery_date=_to_datetime(ws[f"{COLUMNS['delivery_date']}{row}"].value),
                return_window=_safe_str(ws[f"{COLUMNS['return_window']}{row}"].value),
                address=_safe_str(ws[f"{COLUMNS['address']}{row}"].value),
                contact_number=_safe_str(ws[f"{COLUMNS['contact_number']}{row}"].value),
                status=status,
                sku_index=sku_idx,
                sku_total=sku_total,
            )
            if task.is_actionable:
                tasks.append(task)
            else:
                logger.info(
                    "Skipping row %s SKU %s/%s (order %s): status=%s is not actionable",
                    row, sku_idx, sku_total, order_id, status.value,
                )

    logger.info("Loaded %d actionable line items from %s", len(tasks), path)
    return tasks


def write_result(path: str, task: ReturnTask, result: ReturnResult, sheet_name: str = "Sheet1") -> None:
    """Write a single line item's outcome back to its Excel row.

    NOTE: when a source row was exploded into multiple SKUs, all SKUs share
    the same physical Excel row (the source schema has no per-SKU row). In
    that case we append to the Log/Return-status cells rather than overwrite,
    so no SKU's outcome silently clobbers another's. Production deployments
    with truly independent per-SKU rows (recommended — see README) would
    write directly with no special-casing.
    """
    wb = load_workbook(path)
    ws: Worksheet = wb[sheet_name]
    row = task.row_index

    def _append_or_set(col_key: str, new_value: str) -> None:
        cell = ws[f"{COLUMNS[col_key]}{row}"]
        if task.sku_total > 1:
            existing = _safe_str(cell.value)
            prefix = f"[SKU {task.sku_index}/{task.sku_total}] "
            entry = f"{prefix}{new_value}"
            cell.value = f"{existing}\n{entry}" if existing else entry
        else:
            cell.value = new_value

    ws[f"{COLUMNS['refund_id']}{row}"].value = result.return_id if task.sku_total == 1 else ws[f"{COLUMNS['refund_id']}{row}"].value
    _append_or_set("return_status", result.return_status.value)
    _append_or_set("refund_amount", result.refund_amount)
    _append_or_set("log", result.log)
    ws[f"{COLUMNS['timestamp']}{row}"].value = result.timestamp.isoformat()
    ws[f"{COLUMNS['status']}{row}"].value = result.task_status.value

    wb.save(path)
    logger.info(
        "Wrote back row %s SKU %s/%s: %s / %s",
        row, task.sku_index, task.sku_total, result.return_status.value, result.task_status.value,
    )


def _to_float(value) -> Optional[float]:
    try:
        return float(value) if value not in (None, "", "N/A") else None
    except (TypeError, ValueError):
        return None


def _to_int(value) -> int:
    try:
        return int(value) if value not in (None, "", "N/A") else 1
    except (TypeError, ValueError):
        return 1


def _to_datetime(value) -> Optional[datetime]:
    if isinstance(value, datetime):
        return value
    return None
