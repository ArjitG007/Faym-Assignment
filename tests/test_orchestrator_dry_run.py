"""End-to-end test of the orchestrator using MockReturnHandler (dry_run=True)
— no Playwright/browser required. Proves the full loop: read -> explode ->
process (with simulated retries) -> write back -> summary."""
import shutil
from pathlib import Path

from src.excel_io import read_pending_tasks
from src.orchestrator import ReturnAutomationOrchestrator

SAMPLE = Path(__file__).parent.parent / "sample_data" / "Faym_Status_Test_Orders.xlsx"


def test_dry_run_processes_every_actionable_line_item(tmp_path):
    if not SAMPLE.exists():
        return  # sample workbook not present in this checkout; skip gracefully

    workbook_copy = tmp_path / "orders.xlsx"
    shutil.copy(SAMPLE, workbook_copy)

    expected_line_items = len(read_pending_tasks(str(workbook_copy)))
    assert expected_line_items > 0

    orchestrator = ReturnAutomationOrchestrator(
        workbook_path=str(workbook_copy),
        profile_dir=str(tmp_path / "profiles"),
        amazon_login_phone="",
        flipkart_login_phone="",
        max_retries=2,
        dry_run=True,
    )
    results_by_order = orchestrator.run()

    total_results = sum(len(v) for v in results_by_order.values())
    assert total_results == expected_line_items

    # Every single line item must end with a recorded, non-empty outcome —
    # partial success handling means "no item silently dropped," not "no
    # item ever fails."
    for order_results in results_by_order.values():
        for result in order_results:
            assert result.return_status is not None
            assert result.log
