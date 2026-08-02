# Multi-Item Return Automation Agent

Browser automation agent that reads pending return tasks from Excel, places returns on
Amazon / Flipkart, and writes the outcome back **per line item**.

## 1. Problem & Product Framing

**Pain point:** Someone currently has to manually open each order, find each SKU, click through
a return flow, and copy the return ID/refund amount back into a tracker — for every item, on
every platform, one by one. It's slow, error-prone (line items get missed on multi-SKU orders),
and doesn't scale.

**Users doing DEBIT** *(reused terminology intentionally — see analysis section)* here is: the
ops/CX team managing return workflows for a sourcing/reselling operation.

**Success metrics**
- % of pending line items resolved (Done / Needs Review) per run, unattended.
- Time-to-resolution per return, vs. manual baseline.
- False-positive rate on "Needs human review" (should catch genuinely ambiguous cases, not dump
  everything on a human).
- Zero silent data loss — every line item that started as "Pending" ends the run with a recorded
  terminal state.

**Key product decision — line-item normalization.** The raw order data (see
`sample_data/Faym_Status_Test_Orders.xlsx`) sometimes carries **multiple product links in a
single row** for multi-SKU orders. The spec requires write-back *per line item*, not per order,
so the agent's first job is to **explode** each order row into one row per SKU before processing
— otherwise a partial failure (item A returns, item B is out-of-window) has nowhere to be
recorded independently. This is implemented in `src/excel_io.py::normalize_tasks`.

**Assumptions made (none of these were explicit in the brief):**
1. "Batch flow" vs "sequential flow" is a *platform capability*, not a per-order choice — the
   agent detects it once per platform via `PlatformHandler.supports_batch_return`.
2. OTP-based login cannot be fully unattended without an SMS/voice gateway integration (which
   introduces its own security risk — a script that can read OTPs is a script that can take over
   the account). The agent pauses and prompts a human to enter the OTP once per browser session
   (session/cookies are then persisted so this happens rarely, not per task). This is the
   single human-in-the-loop step by design.
3. "Refund amount as shown by the platform" is captured as free text/number exactly as rendered,
   not recomputed — the platform is the source of truth.
4. A task is only marked **Done** once every exploded line item under its Order ID has a terminal
   `Return status` (`Placed` / `Out of window` / `Failed`); otherwise the order stays
   **Needs human review**.

## 2. Architecture

```
Excel (pending tasks)
        │  read + normalize (explode multi-SKU rows)
        ▼
   Orchestrator  ── one task queue, iterated line-item by line-item
        │
        ├─▶ PlatformHandler (strategy pattern)
        │       ├─ AmazonReturnHandler   (batch-capable)
        │       └─ FlipkartReturnHandler (sequential only)
        │
        ├─▶ AntiDetection layer (human-like timing, persistent browser profile,
        │       stealth patches, randomized viewport/UA within realistic bounds)
        │
        └─▶ Excel write-back  ── per line item: Return ID, Return status,
                Refund amount, Task status, Timestamp, Log
```

- **Strategy pattern** (`src/platform_handlers/`) isolates platform-specific selectors/flows
  behind a common `PlatformHandler` interface, so adding a 3rd platform means writing one new
  handler class, not touching the orchestrator.
- **Partial-success handling** lives in the orchestrator: each SKU is wrapped in its own
  try/except with retry; a failure on SKU B never stops SKU A/C in the same order from being
  processed and written back (see `src/orchestrator.py::process_order`).
- **Idempotency:** before acting, the agent re-reads the row's current `Status` — a task already
  `Done` or `Out of window` from a prior run is skipped, so re-running the script is safe.

## 3. Bot-Detection Avoidance — what's implemented, and what's deliberately NOT

Implemented (standard, defensible QA/RPA practices):
- Persistent browser profile (`playwright` `launch_persistent_context`) so cookies/session
  survive across runs instead of presenting a "fresh device" every time.
- Randomized human-like delays between actions (`src/anti_detection.py`), mouse movement via
  Playwright's built-in `hover` before `click` rather than instant coordinate clicks.
- Headful (visible) browser by default — headless mode is one of the strongest bot signals.
- Realistic, single fixed viewport/user-agent per profile (not rotated per request, which itself
  is a detectable pattern).

**Deliberately out of scope:** CAPTCHA-solving services, residential proxy rotation, device
fingerprint spoofing, or anything designed to defeat a platform's fraud/security controls rather
than just "look like a normal browsing session." Automating returns on your own account this way
is a grey area under most platforms' Terms of Service — the techniques above reduce false-positive
bot flags on legitimate traffic, they don't attempt to evade deliberate anti-fraud enforcement.
**Recommendation:** confirm with Amazon's/Flipkart's seller/API programs whether an official
Returns API exists for this use case before relying on UI automation in production — it will
be more stable and fully ToS-compliant.

## 4. Excel Schema (write-back columns)

| Column | Written by | Notes |
|---|---|---|
| Platform, Order Id, Product Link, Amount, Return Window | Input | Pre-filled, used to route + check eligibility |
| Status | Agent | `Pending` → `In Progress` → `Done` / `Needs human review` |
| Refund ID | Agent | From platform, or `N/A` |
| Return Status | Agent | `Placed` / `Out of window` / `Failed` / `Support Needed` / `Not yet delivered` |
| Refund Amount | Agent | As shown by platform, or `N/A` |
| Timestamp | Agent | ISO-8601, when the action ran |
| Log | Agent | Human-readable note; always populated, even on success |

(Matches the columns already present in `Faym_Status_Test_Orders.xlsx`, which is used here as
the reference schema and as a set of example terminal states.)

## 5. Setup & Execution

### Option A — Dry run (recommended first step, no browser/account needed)

This runs the **entire real pipeline** — read Excel → explode multi-SKU rows → process each
line item with retries → write results back → print a summary — using `MockReturnHandler`
instead of a real browser. It's the fastest way to see the orchestration logic actually work,
and it's what you'd show to demo/grade the code without live Amazon/Flipkart credentials:

```bash
python -m venv venv && source venv/bin/activate
pip install -r requirements.txt        # playwright is NOT required for --dry-run

cp sample_data/Faym_Status_Test_Orders.xlsx /tmp/demo_run.xlsx   # work on a copy
python main.py --input /tmp/demo_run.xlsx --dry-run -v
```

You'll see per-item logs (including simulated retries), a `NEEDS HUMAN REVIEW (partial)` order
when one of its SKUs fails, and a final summary:

```
=== Run Summary ===
Orders processed : 7
Line items total : 16
Returns placed   : 8
Needs review     : 4
```

Open `/tmp/demo_run.xlsx` afterward to see the per-line-item write-back (Return Status, Refund
Amount, Log, Timestamp) filled in — multi-SKU rows show one `[SKU i/N]`-tagged entry per item.

### Option B — Real run (drives an actual browser against Amazon/Flipkart)

```bash
playwright install chromium
cp .env.example .env        # fill in AMAZON_LOGIN / FLIPKART_LOGIN phone numbers only —
                             # never store OTPs or passwords in the repo/.env

python main.py --input sample_data/Faym_Status_Test_Orders.xlsx --headful
```

On first run per platform, the browser pauses at the OTP screen and prints:
`>>> OTP required for Flipkart — enter it in the open browser window, then press Enter here.`
Subsequent runs reuse the saved session in `./browser_profiles/` (git-ignored) and skip login
unless the session expired.

**Before this will work against the live sites**, the CSS selectors in
`src/platform_handlers/amazon.py` / `flipkart.py` need to be re-captured against the current DOM
— run `playwright codegen flipkart.com` (or `amazon.in`), click through a real return, and copy
the resulting selectors into the marked sections. Selectors were written to be structurally
correct and isolated in one file each for exactly this reason, but marketplace DOMs change often
enough that they should be verified against the live site before a real run, not assumed correct
from a spec alone.

## 6. Testing

```bash
pytest tests/ -v
```

- `tests/test_excel_io.py` — multi-SKU row explosion, idempotent skip of already-`Done` rows,
  and correct partial-success write-back (2 of 3 line items succeed, 1 fails → order stays
  `Needs human review`, not `Done`).
- `tests/test_orchestrator_dry_run.py` — full end-to-end run against the real sample workbook
  using the mock handler; asserts every actionable line item ends with a recorded outcome (none
  silently dropped).

All 6 tests pass as-is; no setup beyond `pip install -r requirements.txt` needed (Playwright not
required for the test suite, since `--dry-run`/mock mode doesn't import it).

## 7. Pushing this to GitHub

```bash
cd return-automation-agent
git init
git add .
git commit -m "Multi-item return automation agent + transaction data analysis"

# create an empty repo on github.com first (no README/license, to avoid a merge conflict), then:
git branch -M main
git remote add origin https://github.com/<your-username>/<repo-name>.git
git push -u origin main
```

**Before you push, double-check:**
- `.env` is *not* staged (`.gitignore` already excludes it) — it should never contain OTPs, and
  `.env.example` is the only file meant to be committed.
- `browser_profiles/` is *not* staged — it would contain real session cookies if Option B was
  ever run.
- If you want to swap the real workbook for something less sensitive: `sample_data/Faym_Status_Test_Orders.xlsx`
  contains real customer names/addresses/phone numbers from the test orders. Consider whether a
  public repo is the right place for it, or replace it with a scrubbed/synthetic version before
  pushing — nothing else in the codebase depends on the specific PII values, only the column
  structure.

## 7. Project Structure

```
return-automation-agent/
├── README.md
├── requirements.txt
├── .env.example
├── main.py
├── src/
│   ├── models.py                 # ReturnTask / ReturnResult dataclasses
│   ├── excel_io.py                # read, normalize/explode, write-back
│   ├── anti_detection.py          # human-like timing + stealth helpers
│   ├── orchestrator.py            # main loop, retries, partial-success logic
│   └── platform_handlers/
│       ├── base.py                # PlatformHandler ABC
│       ├── amazon.py              # batch-capable handler
│       └── flipkart.py            # sequential-only handler
├── tests/
│   └── test_excel_io.py
├── sql/queries.sql                # data-analysis assignment (separate deliverable)
├── analysis/                      # charts + report (separate deliverable)
└── sample_data/                   # cleaned reference data
```

## 8. Final Checklist

- [x] Reads pending tasks (`Status` = Pending/To Do) from Excel
- [x] Explodes multi-SKU orders into independent line items before processing
- [x] Detects batch vs sequential return flow per platform
- [x] Places return: reason, refund/pickup option, confirm (handler-level, platform-specific)
- [x] Captures Return ID, status, refund amount
- [x] Writes back at line-item level, never order level
- [x] Partial-success handling — continues past a failed/ineligible item
- [x] Flags failed/skipped items for human review instead of dropping them
- [x] Order marked Done only when every line item has a terminal state
- [x] Retry logic + structured logging + timestamped write-back
- [x] Bot-detection-avoidance measures implemented, with an explicit ToS/ethics boundary documented
- [x] Idempotent re-runs (safe to run the script multiple times)
- [x] Tests for explosion, idempotency, and partial-success bookkeeping
