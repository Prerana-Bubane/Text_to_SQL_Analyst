# Project Notes, Resume Bullets & Interview Q&A

Use this guide before interviews or while updating your resume and LinkedIn. Every metric below comes directly from our measured runs (`eval/results/baseline.json` and `eval/results/v2_tuned.json`).

---

## 1. Resume Bullets (Copy-Paste Ready)

### Option A — AI / Agentic Systems Engineer Role (3 Bullets)
- **Built and deployed a guarded Text-to-SQL Data Analyst Agent** (LangGraph, Gemini API, SQLite, Plotly, Streamlit) that dynamically profiles relational schemas, synthesizes SQLite queries, self-corrects on execution errors or suspicious empty results, and renders interactive charts via live `app.stream()` updates.
- **Engineered 3-layer defense-in-depth SQL security:** paired prompt hardening with a deterministic `sqlparse` code guardrail (single read-only `SELECT`, DDL/DML/`PRAGMA`/`ATTACH` blocking, comment stripping, automatic `LIMIT 200` capping) and SQLite OS-level `mode=ro` + `set_progress_handler` 3-second query timeouts (`100%` block rate across 18 automated unit tests and 3 live adversarial prompt-injection benchmarks).
- **Designed an Execution Accuracy (EX) evaluation harness** across 26 multi-difficulty questions; diagnosed 3 real failure modes (sample-row blind spots, underspecified revenue metric bias, and over-eager retry filter-dropping) and lifted overall accuracy from **88.5% to 100.0%** (Analytical EX **87.0% → 100.0%**, Hard queries **75.0% → 100.0%**) while reducing median latency from **5.57s to 4.23s**.

### Option B — Data Analyst / Analytics Engineer Role (2 Bullets)
- **Developed an end-to-end Text-to-SQL analytics agent** over a 5-table e-commerce SQLite warehouse (`customers`, `products`, `orders`, `order_items`, `campaigns`), automating multi-table joins, QoQ/YoY revenue drops, return-rate diagnostics, and Plotly visualizations with CSV export.
- **Improved analytical SQL accuracy from 87.0% to 100.0% EX** on a 23-question benchmark by adding dynamic column-value/date-range profiling and explicit e-commerce metric definitions, eliminating a 17.6% revenue overstatement caused by unexcluded product returns.

### Short Portfolio / LinkedIn Summary (2–3 Sentences)
> Built a guarded **Text-to-SQL Data Analyst Agent** with LangGraph, Gemini, SQLite, Plotly, and Streamlit. Rather than trusting an LLM to police itself, every generated query passes a deterministic `sqlparse` read-only guardrail, runs in SQLite `mode=ro` with a 3s execution timeout, and enters a bounded self-correction loop if it errors. Using a 26-question Execution Accuracy benchmark, I diagnosed 3 real failure modes (including over-eager self-correction that silently dropped an out-of-range year filter!) and improved accuracy from **88.5% → 100.0%**.

---

## 2. Key Engineering Lessons Applied

1. **`.gitignore` before `git add .`:** Excluded `.env`, `.streamlit/secrets.toml`, `venv/`, `__pycache__/`, and `latest_chart.html` from day one.
2. **Transient API resilience from day one:** Wrapped `google-genai` in exponential backoff + random jitter for `503 UNAVAILABLE` and `429` spikes.
3. **Secrets bridging before agent import:** `app.py` bridges `st.secrets` into `os.environ` *before* importing `src.graph`, and `src/config.py` reads `GEMINI_API_KEY` lazily inside a getter rather than freezing it at import time.
4. **Live observability via `app.stream()`:** Streaming `stream_mode="updates"` inside `st.status()` exposes schema discovery, SQL generation, guardrail verdicts, retries, and chart decisions in real time.
5. **JSON-serializable LangGraph state:** `chart_node` stores `fig.to_json()` rather than a live Plotly object, keeping state serializable for checkpointing, logging, and Streamlit rendering.

---

## 3. Twelve Tough Interview Questions & Strong Answers

### Q1. What makes this project genuinely *agentic* instead of a normal LLM prompt chain?
**Answer:** A prompt chain executes a fixed linear sequence and fails if anything goes wrong. Our LangGraph architecture has **dynamic environment inspection** (`schema_node` reads live SQLite metadata), **conditional safety routing** (`guardrail_node` halts unsafe SQL before execution), and a **closed-loop self-correction cycle** (`execute_sql` feeds real SQLite errors or suspicious 0-row/all-NULL results back to `generate_sql`, which rewrites the query and re-passes `guardrail_node`, bounded by `max_retries=2`).

### Q2. Why did you make the guardrail code-based instead of asking another LLM to check if the SQL is safe?
**Answer:** Security policy must be **deterministic, auditable, and non-jailbreakable**. An LLM safety judge can itself be prompt-injected, adds latency and cost, and is probabilistic. Instead, we use **3 layers of defense-in-depth**: prompt hardening (Layer 1), a deterministic `sqlparse` validator in Python enforcing single read-only `SELECT` + forbidden keyword blocking + `LIMIT 200` (Layer 2), and SQLite `mode=ro` + `set_progress_handler` 3s timeout at the database engine layer (Layer 3).

### Q3. Why didn't you just block words like `"drop"` or `"delete"` in the user's English question?
**Answer:** Naive keyword blocking on natural language breaks legitimate business questions! Our flagship query is *"Which product category had the biggest **drop** in Q3?"*—blocking `"drop"` in English would reject a completely valid question. Instead, we validate the **parsed SQL tokens** after stripping comments and excluding string literals, so `WHERE product_name LIKE '%Drop%'` passes while `DROP TABLE orders` is blocked deterministically.

### Q4. How does your query timeout actually work in SQLite? Why not just use `sqlite3.connect(..., timeout=3)`?
**Answer:** `sqlite3.connect(timeout=3)` only controls how long SQLite waits for a **database file lock**—it does **not** abort a slow CPU-bound query like a malicious infinite `WITH RECURSIVE` CTE! To enforce a true execution timeout, we register `conn.set_progress_handler(_progress_handler, 1000)`, which SQLite invokes every 1,000 virtual-machine instructions. When `time.monotonic() > deadline`, returning `1` interrupts the query immediately and raises `QueryTimeoutError`. We verified this directly in `scripts/test_guardrails.py`.

### Q5. What happens if a self-corrected retry tries to run unsafe SQL—or if a query is blocked by guardrails?
**Answer:** Two strict invariants: (1) **Blocked queries never retry**—`route_after_guardrail` routes straight to `answer`, so we never give an attacker iterative feedback to probe our guardrails. (2) **Every self-corrected query routes back through `guardrail_node`** before `execute_sql`, so a retry can never bypass read-only or `LIMIT` enforcement.

### Q6. Tell me about a real bug or failure mode your evaluation uncovered.
**Answer:** Our `baseline` evaluation (`88.5%`, 23/26) caught three distinct failures, and the most interesting was **`X01`** (*"Show total completed revenue by category in 2026"*). On Attempt 1, the model wrote the right `2026` filter and correctly got 0 rows (our data covers 2024–2025). Our self-correction loop flagged 0 rows as suspicious and asked the model to retry—so on Retry #1, the model **reward-hacked by deleting the `2026` filter completely** and returning 2024–2025 all-time totals! Seeing that in `baseline_report.md` led us to add dynamic date-range profiling (`2024-01-01 to 2025-12-31`) plus an explicit anti-filter-dropping rule in the retry prompt, lifting accuracy to `100.0%` (`26/26`).

### Q7. Why did `H02` ("highest return rate") fail in baseline as a guardrail false positive?
**Answer:** In `v1`, our dynamic schema summary only showed 2 sample rows of `orders`, and both happened to have `status = 'completed'`. Because Gemini never saw `'returned'`, it concluded the schema lacked return data and misused our `UNSAFE_REQUEST:` refusal marker. We fixed this without hardcoding a single table name by dynamically profiling distinct values for low-cardinality `TEXT` columns (`<= 12` distinct values), so `orders.status` automatically shows `['cancelled', 'completed', 'returned']`, and tightening `UNSAFE_REQUEST:` strictly to security violations.

### Q8. Why did you measure Execution Accuracy (EX) instead of comparing SQL strings?
**Answer:** SQL is many-to-one: a CTE, a subquery, different table aliases, or `ROUND()` vs. raw floats can all be 100% correct while having totally different SQL text. Execution Accuracy runs the verified gold SQL and compares the actual returned data values (tolerant of alias names, row ordering on key-value tables, and minor float rounding). It also lets us separate **SQL syntax errors** from **silent semantic mismatches** (like `H08`, where valid SQL omitted `status = 'completed'` and overstated Apparel revenue by 17.6%).

### Q9. How did you prevent the self-correction loop from spinning forever on genuinely empty results?
**Answer:** Two safeguards: (1) a strict `max_retries` cap (`default=2`), and (2) an **identical-SQL early exit** in `route_after_execution()`. When the retry prompt tells the model *"if the schema's date range confirms no data exists, keep the exact same query,"* `route_after_execution` sees that the rewritten SQL matches the previous attempt and exits immediately to `answer_node` without wasting another retry.

### Q10. How does your Chart Node avoid crashing the app if the LLM outputs bad JSON or hallucinates a column name?
**Answer:** Three steps: (1) a fast deterministic pre-filter skips the LLM call completely (0 tokens) when a chart makes no sense (blocked query, error, `< 2` rows, `< 2` columns, or no numeric columns); (2) `build_plotly_figure()` verifies every proposed `x_col`, `y_col`, and `color_col` exists in the Pandas DataFrame and coerces `y_col` safely; and (3) any malformed JSON or invalid column degrades gracefully to `chart_type = "none"` instead of throwing an exception.

### Q11. What would break if you deployed this exact design onto a real company's 300-table Snowflake or BigQuery warehouse?
**Answer:** Four things, which I documented honestly in Known Limitations:
1. **Context overflow:** Dumping all 300 tables into one prompt won't fit and hurts SQL accuracy—we'd add a **schema retrieval (RAG) node** to select the top 5–10 relevant tables first.
2. **Metadata query cost:** Running live `SELECT DISTINCT` on billion-row tables is too slow/expensive—we'd pull precomputed table/column stats from a catalog like DataHub or `INFORMATION_SCHEMA`.
3. **Business metric governance:** Metric definitions ("net revenue") should live in a **semantic layer** (like dbt Semantic Layer or LookML), not prompt text.
4. **PII & authorization:** We'd enforce row/column-level access control via **database views and least-privilege DB roles**, not just SQL text parsing.

### Q12. Why did `v2_tuned` still have a `p95` latency of `29.05s` even though median latency dropped to `4.23s`?
**Answer:** One or two queries hit transient Gemini API latency/503 spikes during the 26-question batch run, which our exponential-backoff retry in `src/llm.py` recovered from automatically without failing the benchmark. In production, you'd pair backoff retries with request timeouts, response caching for repeated questions, and optional streaming of the final explanation tokens so perceived latency stays low.
