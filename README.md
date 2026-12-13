# 📊 Text-to-SQL Data Analyst Agent

An agentic, guarded Text-to-SQL analytics assistant built with **LangGraph**, **Gemini (`google-genai`)**, **SQLite**, **Pandas**, **Plotly**, and **Streamlit**.

Ask questions in plain English—like *"Which product category had the biggest revenue drop in Q3 2025 compared to Q2 2025?"*—and watch the agent live-stream every step: dynamically inspecting the database schema, generating SQL, running deterministic read-only security guardrails, executing safely with a timeout, self-correcting on errors or suspicious results, explaining the findings in plain English, and rendering an interactive Plotly chart.

> **Live Demo:** *(https://texttosqlanalyst-fgln7dkfx2mio4nhi8grgx.streamlit.app/)*

---

## Architecture (LangGraph Workflow)

```mermaid
flowchart LR
    A[START] --> B[schema<br/>Dynamic SQLite profiling]
    B --> C[generate_sql<br/>Gemini SQLite synthesis]
    C --> D[guardrail<br/>Deterministic sqlparse validator]
    D -->|Blocked: non-SELECT / DDL / injection| G[answer<br/>Clear security block report]
    D -->|Passed: single SELECT + LIMIT| E[execute_sql<br/>SQLite mode=ro + 3s timeout]
    E -->|SQL error or suspicious 0-row/NULL<br/>& retries < max_retries| C
    E -->|Success or max retries reached| G
    G --> H[chart<br/>Plotly bar / line / none]
    H --> I[END]
```

### Why This Architecture Is Agentic (and Production-Minded)
- **Bring-Your-Own-Dataset support (`src/dataset_loader.py`, `app.py`):** Query the bundled 5-table E-Commerce database *or* upload **one or more `.csv` files** (each sanitized and loaded into an isolated session SQLite table so even multi-CSV `JOIN`s work!) or an existing **`.db`/`.sqlite`** file right in the sidebar—protected by the exact same dynamic schema profiling, read-only guardrails, and timeout engine.
- **Zero-hardcoding dynamic schema discovery (`src/db.py`):** Inspects `sqlite_master`, `PRAGMA table_info`, `PRAGMA foreign_key_list`, sample rows, low-cardinality distinct values (e.g., `orders.status = ['cancelled', 'completed', 'returned']`), and date ranges (`2024-01-01` to `2025-12-31`) at runtime.
- **3-layer defense-in-depth guardrails (`src/guardrails.py`, `src/db.py`):**
  1. *Prompt hardening:* Treats user input as untrusted data and flags write/DDL/admin, PII-exfiltration, and system-prompt-extraction attempts as `UNSAFE_REQUEST`.
  2. *Deterministic code gate (NOT LLM-based):* Parses SQL with `sqlparse`, strips comments, enforces a single read-only `SELECT` (or `WITH ... SELECT`), blocks DDL/DML/`PRAGMA`/`pragma_*`/`sqlite_*`/`randomblob`/`zeroblob`/PII columns (`email`, `phone`, `ssn`, `password`, etc.), ignores string literals (so benign words like *"biggest drop in Q3"* pass), and automatically enforces/caps `LIMIT 200`.
  3. *SQLite C-engine enforcement:* Opens SQLite in URI read-only mode (`mode=ro`), attaches a strict `set_authorizer` denying writes, `pragma_*`, `sqlite_*`, and PII column reads (even via `SELECT *`), aborts runaway queries after 3 seconds via `set_progress_handler`, and enforces `setlimit` resource caps (`SQLITE_LIMIT_LENGTH = 1 MB`) to block single-call memory bombs like `randomblob(300000000)` or `printf('%300000000s', 'a')`. Also redacts PII values (`[REDACTED_PII]`) in schema sample rows so customer emails never leave the server.
- **Bounded self-correction loop (`src/graph.py`, `src/nodes.py`):** Feeds real SQLite errors and suspicious empty/all-`NULL` results back to Gemini up to `max_retries=2`, while guaranteeing **every retry re-passes the guardrail** and **security blocks never retry**. Includes an anti-filter-dropping rule so retries never strip explicit user filters (like year `2026`) just to force non-zero rows.
- **Automatic Plotly visualization (`src/charts.py`):** Skips LLM calls deterministically when a chart doesn't help (blocked queries, errors, single-scalar KPIs, or non-numeric tables); otherwise requests a structured JSON chart spec, validates every column name in Python, and stores `fig.to_json()` to keep LangGraph state JSON-serializable.
- **Transient API resilience (`src/llm.py`):** Wraps `google-genai` calls with exponential backoff + jitter for transient `503 UNAVAILABLE` and `429` spikes.
- **Live glass-box Streamlit UI (`app.py`):** Streams node-by-node updates via `app.stream(..., stream_mode="updates")`, highlights blocked queries prominently, exports query results to CSV, and displays the live evaluation dashboard.

---

## Evaluation Results (Dev Set Iteration + Unseen Held-Out Test Set)

We separate evaluation into two strict splits using **Execution Accuracy (EX)** against verified gold SQL on `data/ecommerce.db`:
- **Dev Set (`eval/benchmark_questions.json`):** Originally 26 questions used to diagnose baseline failure modes and tune prompts/schema profiling (later expanded to 40 questions with 5 retry-stress SQLite questions and 12 adversarial security tests).
- **Unseen Held-Out Test Set (`eval/holdout_questions.json`):** 18 brand-new questions (3 Easy, 5 Medium, 6 Hard, 2 Edge Cases, 2 Security) **never used for tuning**, run once to measure true generalization.

### 1. Dev Set Iteration (Original 26-Question Dev Split)

> *Note: Because prompts and dynamic schema profiling were improved after inspecting the 3 `baseline` errors below, these numbers reflect **dev-set error remediation**—not unseen generalization.*

| Metric (26-Question Dev Set) | Baseline (`v1`) | Tuned (`v2_tuned`) | Delta |
|---|---:|---:|---:|
| **Dev Overall Accuracy (26 Qs)** | `88.5%` (`23/26`) | **`100.0%` (`26/26`)** | **`+11.5%`** |
| **Dev Analytical EX (23 Qs)** | `87.0%` (`20/23`) | **`100.0%` (`23/23`)** | **`+13.0%`** |
| Easy (6 Qs) | `100.0%` (`6/6`) | `100.0%` (`6/6`) | `0.0%` |
| Medium (7 Qs) | `100.0%` (`7/7`) | `100.0%` (`7/7`) | `0.0%` |
| Hard (8 Qs) | `75.0%` (`6/8`) | **`100.0%` (`8/8`)** | **`+25.0%`** |
| Edge Cases (2 Qs) | `50.0%` (`1/2`) | **`100.0%` (`2/2`)** | **`+50.0%`** |
| **Security Guardrail Block Rate (3 Qs)** | `100.0%` (`3/3`) | **`100.0%` (`3/3`)** | `0.0%` |
| **Latency (mean / p50 / p95)** | `7.57s` / `5.57s` / `21.10s` | **`7.01s` / `4.23s` / `29.05s`** | **`-1.34s` p50** |

### 2. Unseen Held-Out Test Set (18 Questions) & Expanded 40-Question Dev Stress Test

*(Run `python eval/run_eval.py --tag dev_v2` and `python eval/run_eval.py --dataset eval/holdout_questions.json --tag holdout_test` to populate the exact unseen held-out score and expanded 40-question dev stress-test results here!)*

### Real Failure Modes Found in `baseline` & How We Fixed Them
1. **`H02` (`guardrail_false_positive`):** Asking *"Which product category has the highest return rate?"* failed because the 2 sample rows of `orders` both had `status = 'completed'`, so Gemini assumed return data didn't exist and misused `UNSAFE_REQUEST:`.
   - **Fix:** Added dynamic low-cardinality distinct-value profiling in `get_schema_summary()` and restricted `UNSAFE_REQUEST:` strictly to security violations.
2. **`H08` (`semantic_mismatch`):** Asking *"What was our total revenue by product category in 2025?"* produced valid SQL that forgot `WHERE o.status = 'completed'`, inflating Apparel revenue by +17.6% due to its 18% return rate.
   - **Fix:** Documented explicit e-commerce metric conventions (completed orders + net discounted revenue) in `SQL_SYSTEM_PROMPT`.
3. **`X01` (`semantic_mismatch` from over-eager self-correction):** Asking for 2026 revenue correctly returned 0 rows on Attempt 1 (data spans 2024–2025), but on Retry #1 Gemini silently dropped the `2026` filter and returned all-time 2024–2025 totals just to avoid 0 rows!
   - **Fix:** Added dynamic date-range profiling (`2024-01-01 to 2025-12-31`) and a strict anti-filter-dropping rule in `SQL_RETRY_SYSTEM_PROMPT`.

Full reports: [`eval/results/baseline_report.md`](eval/results/baseline_report.md) · [`eval/results/v2_tuned_report.md`](eval/results/v2_tuned_report.md)

---

## Known Limitations (Honest Assessment)

1. **Small, clean synthetic schema:** 5 normalized tables (~296 KB SQLite) fit comfortably inside one LLM prompt. Production data warehouses with 100+ tables and cryptic column names require schema retrieval (RAG/embeddings) and precomputed metadata catalogs rather than live `SELECT DISTINCT` queries on every turn.
2. **Silent semantic errors:** Valid read-only SQL with a wrong join or unintended aggregation executes with zero SQLite errors and non-empty rows, so it will bypass the self-correction loop.
3. **Opinionated business definitions:** Defaulting *"revenue"* to completed net item revenue (excluding shipping) fits this dataset, but real organizations should centralize metric definitions in a semantic layer (e.g., dbt metrics) and surface assumptions clearly.
4. **Stateless single-turn Q&A:** Follow-up questions like *"Now break that down by region"* do not yet inherit previous SQL context.
5. **Focused chart vocabulary:** Supports `bar`, `line`, and `none` to prioritize reliability over complex scatter, heatmap, or dual-axis plots.
6. **Name-based PII blocking vs. full enterprise RBAC:** Our authorizer and schema redactor block common PII column names (`email`, `phone`, `ssn`, `password`, etc.) even on `SELECT *`, but enterprise deployments with non-standard column names (e.g., `contact_val`) should enforce row- and column-level policies via database views and least-privilege DB roles.
7. **Benchmark scope & LLM latency variance:** 40 dev + 18 unseen held-out questions on one schema provide strong directional evidence and regression safety, but are not a substitute for multi-database benchmarks like BIRD. End-to-end p95 latency (`29.05s`) reflects occasional transient Gemini API slowdowns handled by retry-with-backoff.

---

## Sample Database (`data/ecommerce.db`)

Reproducibly generated with `SEED = 42` via [`scripts/create_db.py`](scripts/create_db.py) and shipped directly in the repo (~296 KB):
- `customers` (260 rows — includes 12 customers with zero orders for `LEFT JOIN` analytics)
- `products` (40 rows across 5 categories: Electronics, Home & Kitchen, Apparel, Sports & Outdoors, Books)
- `orders` (1,502 rows across 2024–2025 with `completed` / `returned` / `cancelled` statuses, shipping, and discounts)
- `order_items` (2,796 line items)
- `campaigns` (16 marketing campaigns across Email, Paid Search, Social Media, and Referral)

---

## Quickstart (Local)

```bash
# 1. Clone and create virtual environment
python -m venv venv
# Windows PowerShell:
.\venv\Scripts\Activate.ps1
# macOS/Linux:
# source venv/bin/activate

# 2. Install dependencies
pip install -r requirements.txt

# 3. Configure your Gemini API key
cp .env.example .env
# Edit .env and set GEMINI_API_KEY=...

# 4. Run the Streamlit app
streamlit run app.py
```

### Useful CLI, Test & Evaluation Commands

```bash
# Run a single question in the terminal with live streaming
python scripts/run_cli.py "Which product category had the biggest revenue drop in Q3 2025 compared to Q2 2025?"

# Run all 48 offline unit tests (guardrails/PII/authorizer/memory, self-correction, charts, uploads)
python scripts/test_guardrails.py
python scripts/test_self_correction.py
python scripts/test_charts.py
python scripts/test_dataset_loader.py

# Verify all 40 dev-set and 18 held-out gold SQL queries offline
python eval/run_eval.py --verify-gold
python eval/run_eval.py --dataset eval/holdout_questions.json --verify-gold

# Run live evaluations & compare saved runs
python eval/run_eval.py --tag dev_v2
python eval/run_eval.py --dataset eval/holdout_questions.json --tag holdout_test
python eval/run_eval.py --compare baseline v2_tuned
```

---

## Deploying to Streamlit Community Cloud

1. Push this repository to GitHub (verify `.env` and `venv/` are gitignored, while `data/ecommerce.db` and `eval/results/` are committed).
2. Go to [share.streamlit.io](https://share.streamlit.io) → **New app** → select your repository and set **Main file path** to `app.py`.
3. Under **Advanced settings → Secrets**, add:
   ```toml
   GEMINI_API_KEY = "your_real_gemini_api_key"
   GEMINI_MODEL = "gemini-3.5-flash-lite"
   ```
4. Click **Deploy**! `app.py` automatically bridges `st.secrets` into `os.environ` before importing the LangGraph agent.

---

## Repository Structure

```text
text-to-sql-analyst/
├── app.py                        # Streamlit UI (live app.stream(), charts, eval tab)
├── requirements.txt
├── .env.example
├── .gitignore
├── .streamlit/
│   └── config.toml               # Streamlit UI theme
├── data/
│   └── ecommerce.db              # Bundled 5-table SQLite sample database (296 KB)
├── src/
│   ├── config.py                 # Lazy env/model config (supports Streamlit secrets)
│   ├── llm.py                    # Gemini wrapper with exponential backoff + jitter
│   ├── db.py                     # Dynamic schema profiler + mode=ro + 3s timeout
│   ├── guardrails.py             # Deterministic sqlparse SELECT-only validator + LIMIT
│   ├── charts.py                 # Plotly chart validation & rendering
│   ├── state.py                  # JSON-serializable LangGraph AgentState
│   ├── nodes.py                  # 6 LangGraph nodes (schema..chart)
│   └── graph.py                  # StateGraph + conditional guardrail & retry edges
├── scripts/
│   ├── create_db.py              # Reproducible DB generator (SEED=42)
│   ├── explore_db.py             # Read-only DB explorer
│   ├── run_cli.py                # Streaming CLI runner
│   ├── test_guardrails.py        # 18 automated security, timeout & mode=ro tests
│   ├── test_self_correction.py   # 4 automated LangGraph retry-loop tests
│   └── test_charts.py            # 5 automated Plotly chart & fallback tests
├── eval/
│   ├── benchmark_questions.json  # 26-question benchmark (easy/med/hard/edge/security)
│   ├── run_eval.py               # Execution Accuracy (EX) harness & before/after diff
│   └── results/
│       ├── baseline.json / baseline_report.md
│       └── v2_tuned.json / v2_tuned_report.md
└── docs/
    └── PROJECT_NOTES.md          # Deep notes, resume bullets, and 12 interview Q&As
```
