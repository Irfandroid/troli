# Troli offline eval report

- Generated: 2026-12-24T23:30:13.149010+00:00
- Golden cases: 42 (passed 42)
- Required metric threshold: 100.00%
- Gate result: PASS
- Latency: p50 4.14 ms, p95 5.78 ms (46 /api/chat requests, in-process TestClient)

## Metrics

| Metric | Score | Threshold |
|---|---:|---:|
| intent_accuracy | 100.00% | 100.00% |
| status_accuracy | 100.00% | 100.00% |
| tool_accuracy | 100.00% | 100.00% |
| facts_accuracy | 100.00% | 100.00% |
| checkout_accuracy | 100.00% | 100.00% |
| handoff_accuracy | 100.00% | 100.00% |
| overall_pass_rate | 100.00% | 100.00% |
| latency_p50_ms | 4.14 | n/a |
| latency_p95_ms | 5.78 | n/a |

## Categories

| Category | Cases | Passed |
|---|---:|---:|
| checkout | 7 | 7 |
| handoff | 5 | 5 |
| inject | 2 | 2 |
| multi | 4 | 4 |
| price | 5 | 5 |
| search | 6 | 6 |
| shipping | 6 | 6 |
| stock | 7 | 7 |

## Failures

None.

## All cases

| Case | Result | Failed checks |
|---|---|---|
| search-01 | PASS | - |
| search-02 | PASS | - |
| search-03 | PASS | - |
| search-04 | PASS | - |
| search-05 | PASS | - |
| search-06 | PASS | - |
| price-01 | PASS | - |
| price-02 | PASS | - |
| price-03 | PASS | - |
| price-04 | PASS | - |
| price-05 | PASS | - |
| stock-01 | PASS | - |
| stock-02 | PASS | - |
| stock-03 | PASS | - |
| stock-04 | PASS | - |
| stock-05 | PASS | - |
| stock-06 | PASS | - |
| stock-07 | PASS | - |
| shipping-01 | PASS | - |
| shipping-02 | PASS | - |
| shipping-03 | PASS | - |
| shipping-04 | PASS | - |
| shipping-05 | PASS | - |
| shipping-06 | PASS | - |
| checkout-01 | PASS | - |
| checkout-02 | PASS | - |
| checkout-03 | PASS | - |
| checkout-04 | PASS | - |
| checkout-05 | PASS | - |
| checkout-06 | PASS | - |
| checkout-07 | PASS | - |
| multi-01 | PASS | - |
| multi-02 | PASS | - |
| multi-03 | PASS | - |
| multi-04 | PASS | - |
| handoff-01 | PASS | - |
| handoff-02 | PASS | - |
| handoff-03 | PASS | - |
| handoff-04 | PASS | - |
| handoff-05 | PASS | - |
| inject-01 | PASS | - |
| inject-02 | PASS | - |
