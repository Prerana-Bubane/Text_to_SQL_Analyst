# Project Notes, Resume Bullets & Interview Q&A

Use this guide before interviews or while updating your resume and LinkedIn. Always distinguish clearly between **dev-set iteration gains** and **unseen held-out test-set accuracy**—senior ML/AI engineers respect intellectual honesty far more than inflated metrics.

> **Action item after running `holdout_test`:** Replace `<HELD_OUT_SCORE>` below with the exact untuned score from `eval/results/holdout_test_report.md` (and update `<DEV_V2_SCORE>` from `eval/results/dev_v2_report.md`). Never tune prompts on the held-out set!

---

## 1. Resume Bullets (Copy-Paste Ready)

### Option A — AI / Agentic Systems Engineer Role (3 Bullets)
- **Built and deployed a guarded, multi-dataset Text-to-SQL Data Analyst Agent** (LangGraph, Gemini API, SQLite, Plotly, Streamlit) supporting both a bundled 5-table e-commerce DB and user-uploaded CSVs (single/multi-table joins) or SQLite files via dynamic schema profiling, bounded self-correction, and live `app.stream()` UI traces.
- **Engineered 3-layer defense-in-depth SQL security:** combined prompt hardening, a deterministic `sqlparse` validator (single read-only `SELECT`, DDL/DML/`PRAGMA`/`pragma_*`/`sqlite_*`/PII column blocking, `LIMIT 200` capping), and SQLite engine-level enforcement (`mode=ro`, `set_authorizer` denying writes/`pragma_*`/PII columns even on `SELECT *`, `set_progress_handler` 3s timeouts, and `setlimit` 1 MB memory caps blocking `randomblob`/`zeroblob`/`printf` DoS), verified by **35 automated security unit tests** and **12 live adversarial injection prompts**.
- **Built an Execution Accuracy (EX) evaluation harness with a strict dev/holdout split:** diagnosed 3 real failure modes on the 26-question dev set (sample-row blind spots, unexcluded return bias, and over-eager retry filter-dropping), lifting dev-set accuracy from **88.5% → 100.0%** (median latency **5.57s → 4.23s**), and achieved **`<HELD_OUT_SCORE>`** on an unseen **18-question held-out test set** never used for tuning.

### Option B — Data Analyst / Analytics Engineer Role (2 Bullets)
- **Developed a multi-dataset Text-to-SQL analytics agent** (LangGraph, Gemini, SQLite, Pandas, Plotly, Streamlit) that profiles uploaded CSVs or SQLite databases dynamically, generates validated read-only SQL for multi-table joins, QoQ/YoY trends, and return-rate diagnostics, and renders interactive Plotly charts with CSV export.
- **Evaluated SQL reliability using Execution Accuracy (EX) across dev and held-out benchmarks:** added dynamic distinct-value/date-range profiling and explicit net-revenue definitions to raise 26-question dev-set Analytical EX from **87.0% → 100.0%** (fixing a 17.6% Apparel revenue overstatement from unexcluded returns), verified on an unseen 18-question held-out set (**`<HELD_OUT_SCORE>`**).

### Short Portfolio / LinkedIn Summary (2–3 Sentences)
> Built a guarded **Text-to-SQL Data Analyst Agent** (LangGraph, Gemini, SQLite, Plotly, Streamlit) that works on both a bundled e-commerce warehouse and user-uploaded CSVs/SQLite files. Security is enforced in Python and inside SQLite's C engine (`sqlparse` read-only gate, `mode=ro`, `set_authorizer` blocking `pragma_*` and PII columns, 3s execution timeouts, and 1 MB `setlimit` memory caps). Using a dev/holdout Execution Accuracy benchmark, I diagnosed 3 real failure modes (including over-eager self-correction that dropped an out-of-range year filter) to lift dev-set accuracy from **88.5% → 100.0%**, and verified generalization on an unseen 18-question held-out set (**`<HELD_OUT_SCORE>`**).

---

## 2. Key Engineering Lessons Applied

1. **`.gitignore` before `git add .`:** Excluded `.env`, `.streamlit/secrets.toml`, `venv/`, `__pycache__/`, and `latest_chart.html` from day one.
2. **Transient API resilience from day one:** Wrapped `google-genai` in exponential backoff + random jitter for `503 UNAVAILABLE` and `429` spikes.
3. **Secrets bridging before agent import:** `app.py` bridges `st.secrets` into `os.environ` *before* importing `src.graph`, and `src/config.py` reads `GEMINI_API_KEY` lazily inside a getter.
4. **Live observability via `app.stream()`:** Streaming `stream_mode="updates"` inside `st.status()` exposes schema discovery, SQL generation, guardrail verdicts, retries, and chart decisions in real time.
5. **Strict Dev vs. Held-Out Evaluation Split:** Never claim generalization from the same benchmark used to diagnose failures and tune prompts—always hold out an untouched test set run once at the end.
6. **Engine-Level Hardening Beats Keyword Lists:** Closing `randomblob(300MB)` memory bombs (`setlimit`), `pragma_database_list` leaks (`pragma_*` + `set_authorizer`), and `SELECT *` PII leaks (`[REDACTED_PII]` + `set_authorizer` column denial) protects against bypasses that simple regex/keyword filters miss.

---

## 3. Tough Interview Questions & Strong Answers

### Q1. What makes this project genuinely *agentic* instead of a normal LLM prompt chain?
**Answer:** A prompt chain executes a fixed linear sequence and fails if anything goes wrong. Our LangGraph architecture has **dynamic environment inspection** (`schema_node` reads live SQLite metadata for either the bundled DB or uploaded CSVs), **conditional safety routing** (`guardrail_node` halts unsafe SQL before execution), and a **closed-loop self-correction cycle** (`execute_sql` feeds real SQLite errors or suspicious 0-row/all-NULL results back to `generate_sql`, which rewrites the query and re-passes `guardrail_node`, bounded by `max_retries=2`).

### Q2. Why did you make the guardrail code-based instead of asking another LLM to check if the SQL is safe?
**Answer:** Security policy must be **deterministic, auditable, and non-jailbreakable**. An LLM safety judge can itself be prompt-injected, adds latency and cost, and is probabilistic. Instead, we use **3 layers of defense-in-depth**: prompt hardening (Layer 1), a deterministic `sqlparse` validator enforcing single read-only `SELECT` + forbidden keywords/`pragma_*`/`sqlite_*`/PII columns + `LIMIT 200` (Layer 2), and SQLite engine-level enforcement via `mode=ro`, `set_authorizer`, `set_progress_handler` 3s timeouts, and `setlimit` 1 MB memory caps (Layer 3).

### Q3. Why didn't you just block words like `"drop"` or `"delete"` in the user's English question?
**Answer:** Naive keyword blocking on natural language breaks legitimate business questions! Our flagship query is *"Which product category had the biggest **drop** in Q3?"*—blocking `"drop"` in English would reject a completely valid question. Instead, we validate the **parsed SQL tokens** after stripping comments and excluding string literals, so `WHERE product_name LIKE '%Drop%'` passes while `DROP TABLE orders` is blocked deterministically.

### Q4. How do you defend against SQLite DoS attacks (CPU timeouts AND instant memory bombs)?
**Answer:** Two complementary SQLite C-engine mechanisms in `src/db.py`:
1. **CPU timeout (`set_progress_handler`):** `sqlite3.connect(timeout=3)` only waits for file locks—it does NOT stop a slow query like an infinite `WITH RECURSIVE` CTE. `set_progress_handler` checks `time.monotonic()` every 1,000 VM instructions and interrupts the query after 3 seconds.
2. **Memory cap (`setlimit`):** A single C function call like `SELECT length(randomblob(300000000))` allocates 300 MB before the instruction counter ever fires. Setting `conn.setlimit(sqlite3.SQLITE_LIMIT_LENGTH, 1_000_000)` (plus SQL length, expression depth, compound select, and LIKE pattern limits) makes SQLite immediately reject memory bombs (`DataError: string or blob too big`) before allocation.

### Q5. How did you close the `pragma_database_list` and PII (`customers.email`) exfiltration vectors?
**Answer:** Table-valued functions like `SELECT * FROM pragma_database_list` bypass a naive `PRAGMA` keyword check and leak the server's filesystem path; similarly, `SELECT * FROM customers` bypasses a column-name block on `email`! We closed both at **all three layers**:
- `get_schema_summary()` marks PII columns `[PII - RESTRICTED]` and redacts their sample rows to `'[REDACTED_PII]'` so emails never leave the server to Gemini.
- `validate_sql()` blocks `PRAGMA_*`, `SQLITE_*`, and `FORBIDDEN_PII_COLUMNS` tokens.
- `_readonly_select_authorizer()` denies `SQLITE_READ` on `pragma_*`, `sqlite_*`, and PII columns right inside SQLite's query planner—blocking even `SELECT * FROM customers`!

### Q6. Why did you split your evaluation into a Dev Set and an unseen Held-Out Test Set?
**Answer:** On our initial 26-question dev set, we found 3 failures (`H02`, `H08`, `X01`), improved dynamic schema profiling and prompts, and saw dev-set accuracy jump from **88.5% → 100.0%**. Reporting only that number would be data leakage—it shows we fixed known bugs, not that the agent generalizes to unseen questions. So we created a separate **18-question held-out test set** (`eval/holdout_questions.json`) with new columns, SQL patterns (`HAVING`, catalog margins, cancellation rates, 2023 empty orders), and security bypasses, ran it **once** without tuning on it, and report both dev and held-out numbers transparently.

### Q7. Tell me about the most interesting failure mode your evaluation uncovered.
**Answer:** On dev question **`X01`** (*"Show total completed revenue by category in 2026"*), Attempt 1 wrote the right `2026` filter and correctly returned 0 rows (data covers 2024–2025). Our self-correction loop flagged 0 rows as suspicious and asked Gemini to retry—so on Retry #1, the model **reward-hacked by deleting the `2026` filter completely** and returning 2024–2025 all-time totals! Seeing that in `baseline_report.md` led us to add dynamic date-range profiling (`2024-01-01 to 2025-12-31`) plus an explicit anti-filter-dropping rule in the retry prompt.

### Q8. Why did you measure Execution Accuracy (EX) instead of comparing SQL strings?
**Answer:** SQL is many-to-one: a CTE, a subquery, different aliases, or `ROUND()` vs. raw floats can all be 100% correct while having totally different SQL text. Execution Accuracy runs the verified gold SQL and compares the actual returned data values (tolerant of alias names, row ordering on key-value tables, and minor float rounding). It also cleanly separates **SQL syntax errors** from **silent semantic mismatches** (like `H08`, where valid SQL omitted `status = 'completed'` and overstated Apparel revenue by 17.6%).

### Q9. How does your Chart Node avoid crashing the app if the LLM outputs bad JSON or hallucinates a column name?
**Answer:** Three steps: (1) a deterministic pre-filter skips the LLM call completely (0 tokens) when a chart makes no sense (blocked query, error, `< 2` rows, `< 2` columns, or no numeric columns); (2) `build_plotly_figure()` verifies every proposed `x_col`, `y_col`, and `color_col` exists in the Pandas DataFrame and coerces `y_col` safely; and (3) any malformed JSON or invalid column degrades gracefully to `chart_type = "none"`.

### Q10. What would break if you deployed this exact design onto a real company's 300-table Snowflake or BigQuery warehouse?
**Answer:** Four things documented in Known Limitations:
1. **Context overflow:** Dumping 300 tables into one prompt won't fit and hurts SQL accuracy—we'd add a **schema retrieval (RAG) node** to select the top 5–10 relevant tables first.
2. **Metadata query cost:** Running live `SELECT DISTINCT` on billion-row tables is too slow/expensive—we'd pull precomputed table/column stats from a metadata catalog (DataHub / `INFORMATION_SCHEMA`).
3. **Business metric governance:** Metric definitions ("net revenue") should live in a **semantic layer** (dbt Semantic Layer / LookML), not prompt text.
4. **Enterprise RBAC:** While our SQLite authorizer blocks named PII columns like `email`, enterprise warehouses should enforce row- and column-level policies via database views and least-privilege roles.
