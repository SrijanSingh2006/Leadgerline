# PostgreSQL 16 Performance Optimization & 100k Benchmark

Reproduced via `scripts/benchmark_sql.py --rows 100000 --runs 5` against PostgreSQL 16.16 using a deterministic synthetic dataset (`100,000` `payments_ledger` rows and `99,500` `gateway_settlements` rows).

## 1. Optimization Applied

1. **Composite + Covering (`INCLUDE`) Indexes (`migrations/0005_grants_and_indexes.sql`):**
   - `idx_ledger_ws_key_date ON payments_ledger (workspace_id, merchant_id, gateway, norm_payment_ref, payment_date) INCLUDE (gross_paise, refund_paise, payment_channel, import_batch_id)`
   - `idx_gw_ws_key_date ON gateway_settlements (workspace_id, merchant_id, gateway, norm_payment_ref, payment_date) INCLUDE (gross_paise, fee_paise, refund_paise, adjustment_paise, norm_batch_ref, import_batch_id)`
2. **Pre-Sorted Join Key Alignment & Visibility Map Maintenance (`VACUUM ANALYZE`):**
   - Putting `(workspace_id, merchant_id, gateway, norm_payment_ref)` as the leading index key satisfies the `WindowAgg` (`PARTITION BY merchant_id, gateway, norm_payment_ref`) and `Merge Full Join` ordering directly from the B-tree index without spilling to disk.
   - `INCLUDE (...)` columns allow PostgreSQL to satisfy the entire query via **Index-Only Scan** with `Heap Fetches: 0`.

## 2. Measured Results (5 Warm Runs Each)

| Metric | BEFORE (Unindexed) | AFTER (Covering Indexes + VACUUM ANALYZE) | Improvement |
| --- | --- | --- | --- |
| **Median Query Runtime** | `1,492.33 ms` | `549.90 ms` | **2.71× faster (-63.2%)** |
| **Individual Warm Runs (ms)** | `1451.57, 1607.74, 1443.86, 1492.33, 1519.91` | `549.90, 519.36, 535.58, 585.07, 588.87` | Consistent <600 ms |
| **Scan Operators** | `Seq Scan` on both tables | **`Index Only Scan`** (`Heap Fetches: 0`) on both | Zero table heap reads |
| **External Disk Sorts** | `6,208 kB` + `6,952 kB` (`temp read=1645, written=1649`) | **None (`temp read=0, written=0`)** | 100% disk sort elimination |
| **Result Equivalence Check** | 3 gateway aggregates | 3 gateway aggregates (identical) | **PASSED** |

## 3. Captured `EXPLAIN (ANALYZE, BUFFERS)` Snippets

### Before (Sequential Scans + External Merge Disk Sorts)
```text
Merge Full Join  (cost=33265.40..41577.27 rows=100003 width=88) (actual time=1058.987..1665.287 rows=100000 loops=1)
  Buffers: shared hit=6577 read=153, temp read=1645 written=1649
  ->  WindowAgg  ...
        ->  Sort (Sort Method: external merge  Disk: 6208kB)
              ->  Seq Scan on payments_ledger pl (Buffers: shared hit=2889 read=8)
  ->  Materialize ...
        ->  WindowAgg ...
              ->  Sort (Sort Method: external merge  Disk: 6952kB)
                    ->  Seq Scan on gateway_settlements gs (Buffers: shared hit=3688 read=145)
Execution Time: 1779.798 ms
```

### After (Dual Index-Only Scans, Zero Heap Fetches, Zero Temp Spills)
```text
Merge Full Join  (cost=0.83..25189.81 rows=99997 width=88) (actual time=0.167..651.304 rows=100000 loops=1)
  Buffers: shared hit=2 read=3184
  ->  WindowAgg  (actual time=0.100..222.884 rows=100000 loops=1)
        ->  Index Only Scan using idx_ledger_ws_key_date on payments_ledger pl
              Heap Fetches: 0
  ->  Materialize ...
        ->  WindowAgg  (actual time=0.059..269.677 rows=99500 loops=1)
              ->  Index Only Scan using idx_gw_ws_key_date on gateway_settlements gs
                    Heap Fetches: 0
Execution Time: 756.834 ms
```
