# FlowSure — Predict. Protect. Recover.

FlowSure (built on Relay) is a full-stack universal supply-chain problem solver, ML disruption forecaster, interactive analytics suite, and live Google Sheets workspace designed for retail shops, manufacturers, pharmacies, food/restaurants, wholesalers, e-commerce, and multi-warehouse operations.

## Architecture & Directory Structure

- `backend/` — FastAPI + Python 3.15 domain engine (`SciPy MILP`, `NumPy`, `OpenPyXL`, `ReportLab`, `SQLite` runtime with `PostgreSQL` DDL parity)
  - `backend/migrations/postgres/001_init.sql` — PostgreSQL 15+ schema migration
  - `backend/migrations/sqlite/001_init.sql` — SQLite schema migration used automatically for zero-config local execution
  - `backend/app/models.py` — Typed Pydantic contracts for scenarios, daily stock traces, shortages, MILP options, and evidence
  - `backend/app/seed.py` — Coherent synthetic dataset (**Apex Pumps India Pvt. Ltd.**) seeded into isolated `org-live` and `org-demo` workspaces
  - `backend/app/engine/simulator.py` — Multi-level BOM explosion, single-pool shared-component allocation, end-of-day stock runway engine, overlapping event combiner, and deterministic verification fixture
  - `backend/app/engine/optimizer.py` — `scipy.optimize.milp` integer lot-size sourcing optimizer (`FASTEST`, `CHEAPEST`, `BALANCED`, `DO_NOTHING`, plus separate `POLICY_SAFETY_STOCK`) and server-side modify/revalidation pricing
  - `backend/app/engine/forecast.py` — Seasonal Fourier-AR(7) + festival regressor demand forecast vs Seasonal-Naive holdout benchmark, residual anomaly detector (`|z| >= 2.5`), 0–100 supplier resilience index, and background single-supplier stress test
  - `backend/app/engine/importer.py` — Two-phase CSV/XLSX import validator (column mapping, negative inventory rejection, unknown SKU/warehouse rejection, DFS cyclic BOM detection, atomic commit)
  - `backend/app/engine/reports.py` — ReportLab PDF & CSV exports respecting active scenario, role scope, and warehouse filters
  - `backend/tests/test_acceptance.py` — Automated pytest acceptance suite
- `frontend/` — Next.js 15 + TypeScript + Tailwind CSS v4 + Recharts + Leaflet ("Field Ledger" design system)

## Setup & Running Locally

### 1. Backend (FastAPI on port 8000)
```powershell
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install fastapi uvicorn pydantic numpy scipy openpyxl reportlab pytest httpx python-multipart
Set-Location backend
..\.venv\Scripts\python.exe -m uvicorn app.main:app --host 127.0.0.1 --port 8000
```

### 2. Frontend (Next.js on port 3000)
```powershell
Set-Location frontend
npm install
npm run dev
```
Open `http://127.0.0.1:3000` in your browser.

### 3. Running Automated Tests
```powershell
Set-Location backend
..\.venv\Scripts\python.exe -m pytest tests/test_acceptance.py -v
```

### Optional Environment Variables
- `RELAY_DB_PATH` — Override SQLite database path (defaults to `backend/data/relay.db`)
- `RELAY_DEFAULT_PASSWORD` — Override seeded development password (defaults to `relay-demo-2026` for local/demo accounts; never stored in frontend source)
- `RELAY_TOKEN_SECRET` — Secret used to encrypt OAuth tokens at rest in `oauth_tokens`
- `GOOGLE_OAUTH_CLIENT_ID` / `GOOGLE_OAUTH_CLIENT_SECRET` / `GOOGLE_OAUTH_REDIRECT_URI` — Private read-only Google Sheets OAuth 2.0 credentials (callback defaults to `/api/connectors/sheets/oauth-callback`, scope `https://www.googleapis.com/auth/spreadsheets.readonly`)
- `GEMINI_API_KEY` / `OPENAI_API_KEY` — Optional LLM key for Ask Relay prose polishing (when unset, Relay runs transparently in `deterministic_evidence_summary` mode)

## Model, Risk, and Scoring Assumptions

1. **Stock Consumption Convention**: End-of-day consumption (`available = opening + arrivals_before_demand`, `fulfilled = min(available, demand)`, `closing = available - fulfilled`).
   - `safety_breach_date`: first day `closing < safety_stock`.
   - `last_units_consumed_date`: final day positive units are consumed before depletion.
   - `first_unfulfilled_demand_date`: first day `unfulfilled_demand > 0`.
2. **Shared Component Allocation**: Shared components (e.g., `COMP-CTRL-MC2` shared by `PUMP-IND-400` via `SUB-DRIVE-400` and directly by `PUMP-AGR-220`) draw from a single warehouse stock pool per day, prioritized by product unit margin.
3. **Overlapping Events**: Capacity percentages combine by bottleneck (`min(capacity_pct)`); cost and demand multipliers combine multiplicatively.
4. **Risk Thresholds**:
   - `Critical`: unfulfilled demand within 14 days of horizon start, `>= 30` unfulfilled units, or critical-priority order delayed.
   - `High`: unfulfilled demand later in horizon (`> 14` days) or `< 5` days of stock.
   - `Medium`: safety-stock breach without unfulfilled customer demand.
   - `Low`: no safety breach or shortage through horizon end (`"None projected through [date]"`).
5. **MILP Optimization & Governance**:
   - Integer lot-size constraints (`x_k = lot_size_k * n_lots`) and capacity bounds enforced via `scipy.optimize.milp`.
   - Duplicate candidate plans are collapsed; options are never fabricated when only one plan is feasible.
   - `BALANCED` weights default to `45% cost / 40% service / 15% CO2e`, boundedly adjusted by recorded approvals/rejections (`[0.10, 0.70]`) and resettable anytime.
   - Decisions exceeding **₹1,00,000** incremental cost enforce `manager` or `admin` approval server-side.
6. **Forecasting & Resilience**:
   - Demand model compares Seasonal Fourier-AR(7) + Festival indicator against Seasonal-Naive (`y[t-7]`) on a 28-day time-ordered holdout (`180` synthetic daily points, `seed=42`). Synthetic accuracy is explicitly labeled and never claimed as real-world accuracy.
   - Supplier 0–100 Resilience Index: `35% OTD + 25% Quality + 20% Capacity Headroom + 20% Diversification`. Disruption risk is explicitly labeled as rules-based due to sparse historical disruption labels.
   - Emissions factors are illustrative GLEC/DEFRA-aligned freight factors (`road`, `sea`, `air`).

## Three-Minute Demo Script (Opening Story)

1. **Sign In (0:00–0:20)**: Open `http://127.0.0.1:3000` and click **Enter as Supply Planner** (isolated `org-demo` workspace).
2. **Monday Briefing & Causal Trace (0:20–0:55)**: On **Overview**, observe *"The Pune assembly line runs short of motor controllers on 14 Oct."* Click the headline to open the Inspector and see `SUP-SHEN-MC`, `COMP-CTRL-MC2`, dependent pumps `PUMP-IND-400` & `PUMP-AGR-220` (while `PUMP-VALVE-90` remains healthy), and exposed orders (`ORD-8812`, `ORD-8819`, `ORD-8824`). Click a row in **Stock Runway** to inspect daily opening/closing ledger math.
3. **Scenario Workbench (0:55–1:35)**: Switch to **Scenario Lab**. Drag the Shenzhen strike duration slider from `5` to `12` days. Watch the shortfall and exposed orders recalculate live without mutating inventory. Compare **Baseline Operations** vs **Monday Briefing** side-by-side. Click **Save & Activate**.
4. **Decisions, Modify & Manager Sign-Off (1:35–2:25)**: Open **Decisions**. Compare `FASTEST`, `CHEAPEST`, `BALANCED` (trade-off of cost, margin, and kg CO₂e), and `DO_NOTHING`. Click **Modify qty / mode** on the Coimbatore backup option, adjust quantity or switch `road` vs `air`, and submit. Observe it enters `pending_manager` (`> ₹1,00,000`). Switch demo role in the top bar to **Manager** and approve it, verifying the Stock Runway turns evergreen (`✓`) on recovered days.
5. **Ask Relay, Audit Log & Reports (2:25–3:00)**: Open **Ask Relay** and ask *"What if Supplier B also fails?"* to create a non-destructive scenario branch. Open **Reports** to inspect simulated vs observed totals and download the live PDF and CSV.
