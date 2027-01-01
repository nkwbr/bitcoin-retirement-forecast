# Bitcoin Retirement Forecast

## Project
**Local-web** Python application: maintains a SQLite database of monthly BTC/USD closes (since 2010), syncs on launch via **keyless** CoinGecko, and projects the viability of a BTC retirement (**Bear** scenario, drawdown + optional DCA) through 2072. Rebuild of an existing spreadsheet model. GitHub repo, **MIT** license.

## Stack
- Python 3.13
- Serve with **waitress**. NEVER the Flask dev server, even locally.
- CoinGecko calls: `timeout=(5, 10)` **required**.
- CoinGecko key: optional `COINGECKO_API_KEY` environment variable, never required. `.env` is not loaded by the code.
- Open the browser tab only **after** waitress is listening.

## Commands
- Launch: `python run.py` → waitress on `127.0.0.1:8000` (default; override: `BTC_FORECAST_PORT`), incremental fallback if busy (8001, 8002…, 20 attempts), then opens a browser tab.
- Tests: `pip install -r requirements.txt -r requirements-dev.txt`, then `pytest tests/ -v`
- Network binding: `127.0.0.1` **only**, never `0.0.0.0` (single-user, no auth)
- Historical seed: `data/seed_monthly_closes.csv` (Coin Metrics Community Data, CC BY-NC 4.0, attribution required in README; 198 months, 2010-07→2026-12). Loaded at startup by `storage.db.seed_from_csv()` and authoritative: at every launch, absent months are inserted and stored rows that differ from the CSV are replaced (even `real`); months outside the CSV are never touched. The CoinGecko sync never overwrites a `real` row. `python scripts/generate_seed.py [output_path]` regenerates and overwrites it and `data/seed_cycle_extremes.csv` (daily peaks and troughs) from the Coin Metrics Community API (`PriceUSD`, keyless; close = last calendar day of the month, UTC); on a missing month, missing last day, invalid price or API failure it exits non-zero without writing.
- Annual release (early January, once Coin Metrics has published December 31): run `generate_seed.py`, check the diff of both CSVs, update month counts and dates here and in README, `LAST_LOW` and the 2030 lows in `tests/test_crash_cycles.py`, and write new SF9 and test plan versions.

## Architecture
- `domain/`: **pure business logic, no I/O or state**: `aggregation` → `projections` (wraps `price_engine`) → `crash_cycles` (optional) → `flow_engine` → `pipeline`. Each is a **package** (`__init__.py`), not a flat file. Test by **composition**: engine on REF, flow on Subsidy.
- Dependencies point inward: `domain/` never imports `storage/`, `sync/`, `web/`, `requests`, `flask`, `sqlite3`. `storage/` may import `domain.models` (boundary types only) and `FlowParams`. `sync/` receives its DAOs by injection.
- Only exception: `flow_engine` and `pipeline` import `FlowParams` from `config/params.py`. No other `domain → config` import. `FlowEngineInput` stays in `flow_engine`, not in `domain/models.py`.
- **Boundary `config/` vs `domain/`:** Bear integrity constants live in `domain/constants.py`, NEVER in `config/`. `config/` holds only app config (loopback host, port, db path) and Pydantic validation of USER flow parameters.
- **Language:** code / fields / routes / logs / UI labels in **English**; spec prose and exchanges in **French**.

## Critical invariants — NEVER BREAK
- **Engine non-regression:** any change to `price_engine` must pass `tests/test_price_engine_nr.py`: `anchor_year=2025, anchor_price=101700, mm_anchor=0.361334851227728` → `nominal_price(2026..2072)` = pilot `L37..L83` **to the cent** (relative guard `1e-9`), run with the pilot's `BearConstants(BEAR_DISCOUNT=0.60)`; the shipped discount is 0.30, guarded by `test_shipped_discount`. Never use `0.3613` (display rounding of `Forecast Bear!C12`, still quoted in superseded specs): it breaks `arr_theo` 2026–2030 and every `nominal_price`. Checks: `arr_theo(2026)=0.210231258`, `nominal(2026)=123080.52`, `nominal(2072)≈2373743`.
- Prices and rates: `float` (IEEE-754 double), never `Decimal`.
- **SOLE engine → flow join:** `nominal_price`. `anchor_year` is shared lineage, not a join. Nothing else crosses.
- **Counter `C = year − anchor_year`**: `C=0` at the anchor, `C=1` at the 1st projection. **Flow side only** (anti-bug V4). The engine indexes by absolute calendar year, never a counter.
- **`anchor_price` (rolling average, capitalization seed) ≠ `reference_price` (KPI `current_portfolio`)** — never merge.
- `reference_price` is not a user parameter: `web/app.py` overwrites it with `MonthlyCloseDAO.get_last_close().price` on `GET /api/forecast` and `POST /api/params`, before validation and pipeline. Never accept it from the frontend.
- **Bear integrity constants** (never a user setting; adjustable per release): `POWER_LAW_EXPONENT=5.7675`, `POWER_LAW_TIME_ORIGIN=2008`, `BEAR_DISCOUNT=0.30`, `BLEND_WINDOW_YEARS=6`, `PLATEAU_ARR=0.03`, `PLATEAU_YEAR=2055`, `SIGMOID_CALENDAR_ORIGIN=2026` (fixed), `HORIZON=2072`. **`MM_WINDOW_YEARS=4` (MM4) centralized in `Aggregator`** (≠ `BLEND_WINDOW_YEARS`, two distinct constants).
- **Projections** (`domain/projections`, ids `power_law` (default), `gold_share`, `vaneck_bear`, `real_stagnation`, `average` = geometric mean of the others via `AVERAGE_OF`): all start from the SAME `anchor_year`/`anchor_price` (12-close mean, moves every month). `power_law` = `PriceEngine`, never altered by the others. Selected by `GET /api/forecast?projection=<id>` (unknown id → 400); the choice lives in the browser's `localStorage`, not in `FlowParams`. Constants in `ProjectionConstants`, per release only; `GOLD_MARKET_VALUE` and `BLOCK_HEIGHT_REF` are snapshots tied to `REFERENCE_YEAR`: refresh all three together.
- **Crash cycles** (`domain/crash_cycles`, `?crash=1`, any projection): trough years `2026 + 4k`; a crash in the anchor year is never applied. Depths = log-linear fit of the COMPLETED 4-year windows of the `daily_close` table (`data/seed_cycle_extremes.csv` from `generate_seed.py`, plus the days of the CoinGecko answer), never peaks or troughs taken from monthly closes. Two measures per cycle: `drawdown` (peak to trough, displayed) and `below_average` (trough vs mean of the 12 previous monthly closes, applied to the projection). A projected low never goes under the previous one (`floor`) unless the trend does. Price ≤ trend, always.
- **`SIGMOID_CALENDAR_ORIGIN=2026` is a fixed calendar rail for convergence, NOT the projection origin.** The projection origin is the anchor, already dynamic (projection starts at `anchor_year + 1`). Never make it dynamic (`= anchor_year`), even for a late launch: a late launch must produce a _lower_ starting ARR (DEC-MOTEUR-01), and a dynamic origin compresses the sigmoid and divides by zero post-2054. Midpoint `(SIGMOID_CALENDAR_ORIGIN + PLATEAU_YEAR)/2 = 2040.5`: ALWAYS derived, never hardcoded (Moteur de prix v1.0 §4.5).
- **`cdv_train` composes inflation AND lifestyle** (DEC-DCA-03): `cdv_train = cdv_inflation × (1+spending_growth)^C`.
- **`keyless` = standard nominal mode ≠ `DEGRADED_*` states** (sync failure). Do not wire keyless → DEGRADED.
- **Serialization `runway = ∞` → `"Infinity"`** (portable JSON string).
- **Pydantic ValidationError → JSON 422**: always `exc.errors(include_context=False)`; the default exposes `ValueError`s that are not JSON-serializable.
- **% fields in FlowParams** (`inflation_rate`, `spending_growth_rate`, `dca_growth_rate`): stored as decimals (0.06 = 6%), converted ×100 for UI display and ÷100 on input. Never store or send as a whole-number percentage.

## Specifications (`docs/specs/`, read on demand)
- One file per version (`_vX_Y`): the highest version of each number is current. A validated spec is never edited: write a new version.
- SF9 = selectable projections and crash cycles.
- ST7 = infra, HTTP, sync. ST8 = `domain/` pipeline and DTO schema.
- When in doubt about a formula or rule, **the spec wins over memory**.
- Exception: on these points the code and this file win over the specs:
  - `MM_WINDOW_YEARS=4` (Agrégation v1.3: 6)
  - CoinGecko close of month M = point dated the 1st of M+1 at 00:00 UTC, no fallback if missing (Synchro §4.4, ST7: last point dated in M)
  - published seed overrides stored `real` closes at startup (Synchro §4.7: `real` frozen; still true for the CoinGecko sync)

## Glossary
- **anchor**: `anchor_year` = year of the last closed month; `anchor_price` = mean of the last 12 closes.
- **mm_anchor**: average of the last `MM_WINDOW_YEARS` annual ARRs; blend anchor.

## Commit conventions (MODE_GIT)
`feat:` · `fix:` · `refactor:` · `test:` · `docs:` · `chore:`
