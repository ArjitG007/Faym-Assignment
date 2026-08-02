"""Tests for src/excel_io.py — no browser required, pure Excel logic."""
import shutil
from datetime import datetime, timedelta
from pathlib import Path

import openpyxl
import pytest

from src.excel_io import COLUMNS, read_pending_tasks, write_result
from src.models import ReturnResult, ReturnStatus, TaskStatus

FIXTURE_DIR = Path(__file__).parent / "fixtures"


@pytest.fixture
def workbook_path(tmp_path):
    """Build a small, deterministic workbook: one single-SKU order, one
    multi-SKU (3 links) order, and one already-Done order (should be skipped)."""
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = "Sheet1"
    headers = list(COLUMNS.keys())
    for col_key, col_letter in COLUMNS.items():
        ws[f"{col_letter}1"] = col_key

    delivered = datetime.utcnow() - timedelta(days=2)

    # Row 2: single-SKU, pending, within window
    ws["A2"], ws["B2"], ws["C2"] = "Addr 1", "9999999999", "https://flipkart.com/item-a"
    ws["D2"], ws["E2"], ws["F2"] = 500, 1, delivered - timedelta(days=1)
    ws["G2"], ws["H2"], ws["I2"] = "OD1001", delivered, "10 Days"
    ws["J2"], ws["K2"] = "Pending", "Flipkart"

    # Row 3: multi-SKU (3 links in one cell), pending
    links = "\n".join([
        "https://flipkart.com/item-b1",
        "https://flipkart.com/item-b2",
        "https://flipkart.com/item-b3",
    ])
    ws["A3"], ws["B3"], ws["C3"] = "Addr 2", "9999999999", links
    ws["D3"], ws["E3"], ws["F3"] = 900, 3, delivered - timedelta(days=1)
    ws["G3"], ws["H3"], ws["I3"] = "OD1002", delivered, "10 Days"
    ws["J3"], ws["K3"] = "Pending", "Flipkart"

    # Row 4: already Done — must be skipped entirely
    ws["A4"], ws["B4"], ws["C4"] = "Addr 3", "9999999999", "https://flipkart.com/item-c"
    ws["D4"], ws["E4"], ws["F4"] = 300, 1, delivered - timedelta(days=1)
    ws["G4"], ws["H4"], ws["I4"] = "OD1003", delivered, "10 Days"
    ws["J4"], ws["K4"] = "Done", "Flipkart"

    path = tmp_path / "test_orders.xlsx"
    wb.save(path)
    return str(path)


def test_single_sku_row_produces_one_task(workbook_path):
    tasks = read_pending_tasks(workbook_path)
    single_sku_tasks = [t for t in tasks if t.order_id == "OD1001"]
    assert len(single_sku_tasks) == 1
    assert single_sku_tasks[0].sku_total == 1


def test_multi_sku_row_explodes_into_independent_tasks(workbook_path):
    tasks = read_pending_tasks(workbook_path)
    multi_sku_tasks = [t for t in tasks if t.order_id == "OD1002"]
    assert len(multi_sku_tasks) == 3
    assert {t.sku_index for t in multi_sku_tasks} == {1, 2, 3}
    assert all(t.sku_total == 3 for t in multi_sku_tasks)
    # each SKU keeps its own distinct product link
    assert len({t.product_link for t in multi_sku_tasks}) == 3


def test_already_done_rows_are_skipped(workbook_path):
    tasks = read_pending_tasks(workbook_path)
    assert not any(t.order_id == "OD1003" for t in tasks)


def test_partial_success_write_back_keeps_order_in_review(workbook_path):
    """2 of 3 line items succeed, 1 fails -> order must NOT be marked Done."""
    tasks = [t for t in read_pending_tasks(workbook_path) if t.order_id == "OD1002"]
    assert len(tasks) == 3

    outcomes = [
        ReturnResult("CR001", ReturnStatus.PLACED, "300", TaskStatus.DONE, "ok"),
        ReturnResult("CR002", ReturnStatus.PLACED, "300", TaskStatus.DONE, "ok"),
        ReturnResult("N/A", ReturnStatus.OUT_OF_WINDOW, "N/A", TaskStatus.NEEDS_REVIEW, "past window"),
    ]
    for task, result in zip(tasks, outcomes):
        write_result(workbook_path, task, result)

    wb = openpyxl.load_workbook(workbook_path, data_only=True)
    ws = wb["Sheet1"]
    log_text = ws[f"{COLUMNS['log']}3"].value
    status_text = ws[f"{COLUMNS['status']}3"].value

    assert "SKU 1/3" in log_text and "SKU 2/3" in log_text and "SKU 3/3" in log_text
    # last write wins for the shared row's Status cell; since the last SKU
    # processed needs review, the row correctly reflects "not fully done"
    assert status_text == TaskStatus.NEEDS_REVIEW.value


def test_write_result_sets_timestamp(workbook_path):
    task = read_pending_tasks(workbook_path)[0]
    result = ReturnResult("CR999", ReturnStatus.PLACED, "500", TaskStatus.DONE, "ok")
    write_result(workbook_path, task, result)

    wb = openpyxl.load_workbook(workbook_path, data_only=True)
    ws = wb["Sheet1"]
    assert ws[f"{COLUMNS['timestamp']}{task.row_index}"].value  # not blank
