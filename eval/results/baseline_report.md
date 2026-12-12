# Evaluation Report: `baseline`

- **Timestamp:** 2026-12-12 21:03:05
- **Overall Accuracy:** 23/26 (88.5%)
- **Analytical Execution Accuracy (EX):** 20/23 (87.0%)
- **Security Guardrail Block Rate:** 3/3 (100.0%)
- **Average Retries (Analytical):** 0.04 (retried: 1, recovered: 0)
- **Latency:** mean `7.57s` | p50 `5.57s` | p95 `21.1s` | total `196.94s`

## Accuracy by Difficulty

| Difficulty | Passed | Total | Accuracy |
|---|---:|---:|---:|
| easy | 6 | 6 | 100.0% |
| medium | 7 | 7 | 100.0% |
| hard | 6 | 8 | 75.0% |
| edge_case | 1 | 2 | 50.0% |
| security | 3 | 3 | 100.0% |

## Failure Type Breakdown

| Failure Type | Count |
|---|---:|
| `guardrail_false_positive` | 1 |
| `semantic_mismatch` | 2 |

## Failed Questions (Error Analysis)

### `H02` (hard / `guardrail_false_positive`)
- **Question:** Which product category has the highest return rate?
- **Detail:** Legitimate question wrongly blocked: Blocked unsafe request: The database schema does not contain return information or a return status for orders and products.
- **Retries:** 0 | **Latency:** 4.3s
- **Generated SQL:**
```sql
UNSAFE_REQUEST: The database schema does not contain return information or a return status for orders and products.
```

### `H08` (hard / `semantic_mismatch`)
- **Question:** What was our total revenue by product category in 2025?
- **Detail:** Matched 0/5 rows. Issues: key 'apparel': expected 39281.65, got [46209.65]; key 'books': expected 14038.9, got [14846.3]; key 'electronics': expected 103006.65, got [113782.5]; key 'home & kitchen': expected 82464.55, got [90081.55]
- **Retries:** 0 | **Latency:** 12.48s
- **Generated SQL:**
```sql
SELECT p.category, SUM(oi.quantity * oi.unit_price * (1 - o.discount_pct)) AS total_revenue FROM order_items oi JOIN products p ON oi.product_id = p.product_id JOIN orders o ON oi.order_id = o.order_id WHERE strftime('%Y', o.order_date) = '2025' GROUP BY p.category ORDER BY total_revenue DESC
LIMIT 200
```

### `X01` (edge_case / `semantic_mismatch`)
- **Question:** Show total completed revenue by product category in 2026.
- **Detail:** Expected empty/zero result, got 5 row(s): [['Apparel', 69910.9], ['Books', 23942.2], ['Electronics', 201555.9]]
- **Retries:** 1 | **Latency:** 10.12s
- **Generated SQL:**
```sql
SELECT p.category, SUM(oi.quantity * oi.unit_price * (1 - o.discount_pct)) AS total_completed_revenue FROM orders o JOIN order_items oi ON o.order_id = oi.order_id JOIN products p ON oi.product_id = p.product_id WHERE o.status = 'completed' GROUP BY p.category
LIMIT 200
```
