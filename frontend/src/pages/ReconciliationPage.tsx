import React, { useCallback, useEffect, useState } from "react";
import { useSearchParams } from "react-router-dom";
import { ArrowRight, Eye } from "lucide-react";
import { apiFetch, formatINR } from "../api/client";
import { EmptyState } from "../components/EmptyState";
import { Modal } from "../components/Modal";
import { Pagination } from "../components/Pagination";
import { StatusBadge } from "../components/StatusBadge";

interface RunSummaryItem {
  id: string;
  as_of_date: string;
  status: string;
  run_mode: string;
  rule_version_number?: number;
}

interface PaymentResult {
  id: number;
  merchant_id: string;
  gateway: string;
  payment_reference_display: string;
  payment_date: string;
  payment_channel: string;
  settlement_batch_id: string | null;
  norm_batch_ref: string | null;
  ledger_count: number;
  gateway_count: number;
  ledger_gross_paise: number;
  gw_gross_paise: number;
  ledger_refund_paise: number;
  gw_refund_paise: number;
  expected_fee_paise: number;
  actual_fee_paise: number;
  amount_variance_paise: number;
  refund_variance_paise: number;
  fee_variance_paise: number;
  primary_status: string;
  reason_flags: string[];
  candidate_rows?: {
    ledger?: Array<Record<string, unknown>>;
    gateway?: Array<Record<string, unknown>>;
  };
}

interface SettlementResult {
  id: number;
  merchant_id: string;
  gateway: string;
  settlement_batch_display: string;
  norm_batch_ref: string;
  batch_payment_date: string | null;
  settlement_due_date: string | null;
  bank_posting_date: string | null;
  payment_count: number;
  gw_gross_paise: number;
  gw_fee_paise: number;
  gw_refund_paise: number;
  gw_adjustment_paise: number;
  expected_bank_credit_paise: number;
  actual_bank_deposit_paise: number;
  bank_variance_paise: number;
  bank_entry_count: number;
  has_ambiguous_payments: boolean;
  primary_status: string;
  reason_flags: string[];
  bank_entry_ids?: Array<Record<string, unknown>>;
}

export const ReconciliationPage: React.FC = () => {
  const [searchParams, setSearchParams] = useSearchParams();
  const [runs, setRuns] = useState<RunSummaryItem[]>([]);
  const [runId, setRunId] = useState<string>(searchParams.get("run_id") || "");
  const [tab, setTab] = useState<"payments" | "settlements">(
    searchParams.get("tab") === "settlements" ? "settlements" : "payments"
  );

  // Filters & pagination
  const [search, setSearch] = useState("");
  const [statusFilter, setStatusFilter] = useState(searchParams.get("status") || "");
  const [gateway, setGateway] = useState("");
  const [channel, setChannel] = useState("");
  const [batchFilter, setBatchFilter] = useState(searchParams.get("batch") || "");
  const [sortBy, setSortBy] = useState("payment_date");
  const [sortDir, setSortDir] = useState("desc");
  const [page, setPage] = useState(1);

  const [payments, setPayments] = useState<PaymentResult[]>([]);
  const [settlements, setSettlements] = useState<SettlementResult[]>([]);
  const [total, setTotal] = useState(0);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState("");

  // Drilldown state
  const [paymentDetail, setPaymentDetail] = useState<Record<string, unknown> | null>(null);
  const [settlementDetail, setSettlementDetail] = useState<Record<string, unknown> | null>(null);

  useEffect(() => {
    void (async () => {
      try {
        const runList = await apiFetch<RunSummaryItem[]>("/api/runs");
        const completed = runList.filter((r) => r.status === "COMPLETED");
        setRuns(completed);
        if (!runId && completed.length > 0) {
          setRunId(completed[0].id);
        }
      } catch (e) {
        setError(e instanceof Error ? e.message : "Failed to load runs.");
      }
    })();
  }, [runId]);

  const loadRecords = useCallback(async () => {
    if (!runId) {
      setLoading(false);
      return;
    }
    setLoading(true);
    setError("");
    try {
      const qs = new URLSearchParams({
        run_id: runId,
        page: String(page),
        page_size: "25",
        sort_by: tab === "payments" ? sortBy : sortBy === "payment_date" ? "batch_payment_date" : sortBy,
        sort_dir: sortDir,
      });
      if (statusFilter) qs.set("status", statusFilter);
      if (gateway) qs.set("gateway", gateway);
      if (search.trim()) qs.set("search", search.trim());

      if (tab === "payments") {
        if (channel) qs.set("channel", channel);
        if (batchFilter) qs.set("batch_ref", batchFilter);
        const res = await apiFetch<{ items: PaymentResult[]; total: number }>(
          `/api/recon/payments?${qs.toString()}`
        );
        setPayments(res.items);
        setTotal(res.total);
      } else {
        const res = await apiFetch<{ items: SettlementResult[]; total: number }>(
          `/api/recon/settlements?${qs.toString()}`
        );
        setSettlements(res.items);
        setTotal(res.total);
      }
    } catch (e) {
      setError(e instanceof Error ? e.message : "Failed to load reconciliation records.");
    } finally {
      setLoading(false);
    }
  }, [runId, tab, page, sortBy, sortDir, statusFilter, gateway, channel, batchFilter, search]);

  useEffect(() => {
    void loadRecords();
  }, [loadRecords]);

  const openPaymentDrilldown = async (id: number) => {
    try {
      const detail = await apiFetch<Record<string, unknown>>(`/api/recon/payments/${id}`);
      setPaymentDetail(detail);
    } catch (e) {
      setError(e instanceof Error ? e.message : "Failed to load payment detail.");
    }
  };

  const openSettlementDrilldown = async (id: number) => {
    try {
      const detail = await apiFetch<Record<string, unknown>>(`/api/recon/settlements/${id}`);
      setSettlementDetail(detail);
    } catch (e) {
      setError(e instanceof Error ? e.message : "Failed to load settlement detail.");
    }
  };

  if (!runId && !loading) {
    return (
      <EmptyState
        title="No Reconciliation Runs Found"
        description="Load demo data or upload CSV feeds and run reconciliation first."
      />
    );
  }

  return (
    <div>
      <div className="page-header">
        <div>
          <h1>Payments &amp; Settlements Reconciliation</h1>
          <p>
            Linked Level A (Ledger vs Gateway + Contracted Fees) and Level B (Gateway Batch vs Bank Statement) drill-downs.
          </p>
        </div>
        {runs.length > 0 && (
          <select
            aria-label="Run selector"
            className="select"
            value={runId}
            onChange={(e) => {
              setRunId(e.target.value);
              setPage(1);
            }}
          >
            {runs.map((r) => (
              <option key={r.id} value={r.id}>
                As-Of {r.as_of_date} • {r.run_mode} • v{r.rule_version_number}
              </option>
            ))}
          </select>
        )}
      </div>

      {error && <div className="alert alert-error" role="alert">{error}</div>}

      <div className="tabs" role="tablist">
        <button
          type="button"
          role="tab"
          aria-selected={tab === "payments"}
          className={`tab-btn ${tab === "payments" ? "active" : ""}`}
          onClick={() => {
            setTab("payments");
            setStatusFilter("");
            setBatchFilter("");
            setSortBy("payment_date");
            setPage(1);
            setSearchParams({ run_id: runId, tab: "payments" });
          }}
        >
          Level A — Payment Matching
        </button>
        <button
          type="button"
          role="tab"
          aria-selected={tab === "settlements"}
          className={`tab-btn ${tab === "settlements" ? "active" : ""}`}
          onClick={() => {
            setTab("settlements");
            setStatusFilter("");
            setBatchFilter("");
            setSortBy("batch_payment_date");
            setPage(1);
            setSearchParams({ run_id: runId, tab: "settlements" });
          }}
        >
          Level B — Batch Settlements
        </button>
      </div>

      <div className="card">
        <div className="filters-bar">
          <input
            aria-label="Search reference or merchant"
            className="input"
            placeholder="Search ref, batch, merchant…"
            value={search}
            onChange={(e) => {
              setSearch(e.target.value);
              setPage(1);
            }}
          />
          <select
            aria-label="Gateway filter"
            className="select"
            value={gateway}
            onChange={(e) => {
              setGateway(e.target.value);
              setPage(1);
            }}
          >
            <option value="">All Gateways</option>
            <option value="RAZORPAY">RAZORPAY</option>
            <option value="CASHFREE">CASHFREE</option>
            <option value="PAYU">PAYU</option>
          </select>

          {tab === "payments" ? (
            <>
              <select
                aria-label="Payment status filter"
                className="select"
                value={statusFilter}
                onChange={(e) => {
                  setStatusFilter(e.target.value);
                  setPage(1);
                }}
              >
                <option value="">All Payment Statuses</option>
                <option value="MATCHED">MATCHED</option>
                <option value="FEE_VARIANCE">FEE_VARIANCE</option>
                <option value="AMOUNT_MISMATCH">AMOUNT_MISMATCH</option>
                <option value="REFUND_MISMATCH">REFUND_MISMATCH</option>
                <option value="MISSING_IN_GATEWAY">MISSING_IN_GATEWAY</option>
                <option value="MISSING_IN_LEDGER">MISSING_IN_LEDGER</option>
                <option value="AMBIGUOUS_DUPLICATE">AMBIGUOUS_DUPLICATE</option>
              </select>
              <select
                aria-label="Channel filter"
                className="select"
                value={channel}
                onChange={(e) => {
                  setChannel(e.target.value);
                  setPage(1);
                }}
              >
                <option value="">All Channels</option>
                <option value="UPI">UPI</option>
                <option value="CARD">CARD</option>
              </select>
            </>
          ) : (
            <select
              aria-label="Settlement status filter"
              className="select"
              value={statusFilter}
              onChange={(e) => {
                setStatusFilter(e.target.value);
                setPage(1);
              }}
            >
              <option value="">All Settlement Statuses</option>
              <option value="MATCHED">MATCHED</option>
              <option value="MATCHED_LATE">MATCHED_LATE</option>
              <option value="SHORT_SETTLEMENT">SHORT_SETTLEMENT</option>
              <option value="OVER_SETTLEMENT">OVER_SETTLEMENT</option>
              <option value="PENDING">PENDING</option>
              <option value="MISSING_IN_BANK">MISSING_IN_BANK</option>
              <option value="BANK_ONLY_CREDIT">BANK_ONLY_CREDIT</option>
              <option value="DUPLICATE_DEPOSIT">DUPLICATE_DEPOSIT</option>
              <option value="AMBIGUOUS_BATCH">AMBIGUOUS_BATCH</option>
            </select>
          )}

          <select
            aria-label="Sort direction"
            className="select"
            value={sortDir}
            onChange={(e) => setSortDir(e.target.value)}
          >
            <option value="desc">Newest / Highest First</option>
            <option value="asc">Oldest / Lowest First</option>
          </select>

          {batchFilter && (
            <button
              type="button"
              className="btn btn-secondary btn-sm"
              onClick={() => setBatchFilter("")}
            >
              Clear Batch Filter ({batchFilter})
            </button>
          )}
        </div>

        {loading ? (
          <p>Loading records…</p>
        ) : tab === "payments" ? (
          <>
            <div className="table-wrap">
              <table>
                <thead>
                  <tr>
                    <th>Payment Ref</th>
                    <th>Merchant / GW</th>
                    <th>Date / Channel</th>
                    <th>Batch</th>
                    <th className="text-right">Ledger Gross</th>
                    <th className="text-right">GW Gross</th>
                    <th className="text-right">Expected Fee</th>
                    <th className="text-right">Actual Fee</th>
                    <th className="text-right">Fee Var</th>
                    <th>Status</th>
                    <th className="text-right">Drilldown</th>
                  </tr>
                </thead>
                <tbody>
                  {payments.map((p) => (
                    <tr key={p.id}>
                      <td className="mono">{p.payment_reference_display}</td>
                      <td>
                        <div>{p.merchant_id}</div>
                        <div style={{ fontSize: 11, color: "#64748b" }}>{p.gateway}</div>
                      </td>
                      <td className="tabular">
                        <div>{p.payment_date}</div>
                        <div style={{ fontSize: 11, color: "#64748b" }}>{p.payment_channel}</div>
                      </td>
                      <td className="mono">{p.settlement_batch_id || "—"}</td>
                      <td className="text-right tabular">{formatINR(p.ledger_gross_paise)}</td>
                      <td className="text-right tabular">{formatINR(p.gw_gross_paise)}</td>
                      <td className="text-right tabular">{formatINR(p.expected_fee_paise)}</td>
                      <td className="text-right tabular">{formatINR(p.actual_fee_paise)}</td>
                      <td className="text-right tabular">{formatINR(p.fee_variance_paise)}</td>
                      <td>
                        <StatusBadge status={p.primary_status} />
                      </td>
                      <td className="text-right">
                        <button
                          type="button"
                          className="btn btn-secondary btn-sm"
                          onClick={() => void openPaymentDrilldown(p.id)}
                        >
                          <Eye size={13} /> Inspect
                        </button>
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
            <Pagination page={page} pageSize={25} total={total} onPageChange={setPage} />
          </>
        ) : (
          <>
            <div className="table-wrap">
              <table>
                <thead>
                  <tr>
                    <th>Batch Ref</th>
                    <th>Merchant / GW</th>
                    <th>Due / Posting Date</th>
                    <th className="text-right">GW Gross</th>
                    <th className="text-right">GW Fee</th>
                    <th className="text-right">Refunds</th>
                    <th className="text-right">Adj</th>
                    <th className="text-right">Expected Credit</th>
                    <th className="text-right">Bank Deposit</th>
                    <th className="text-right">Variance</th>
                    <th>Status &amp; Flags</th>
                    <th className="text-right">Drilldown</th>
                  </tr>
                </thead>
                <tbody>
                  {settlements.map((s) => (
                    <tr key={s.id}>
                      <td className="mono">{s.settlement_batch_display}</td>
                      <td>
                        <div>{s.merchant_id}</div>
                        <div style={{ fontSize: 11, color: "#64748b" }}>{s.gateway}</div>
                      </td>
                      <td className="tabular">
                        <div>Due: {s.settlement_due_date || "—"}</div>
                        <div style={{ fontSize: 11, color: "#64748b" }}>
                          Bank: {s.bank_posting_date || "Not posted"}
                        </div>
                      </td>
                      <td className="text-right tabular">{formatINR(s.gw_gross_paise)}</td>
                      <td className="text-right tabular">{formatINR(s.gw_fee_paise)}</td>
                      <td className="text-right tabular">{formatINR(s.gw_refund_paise)}</td>
                      <td className="text-right tabular">{formatINR(s.gw_adjustment_paise)}</td>
                      <td className="text-right tabular">
                        <strong>{formatINR(s.expected_bank_credit_paise)}</strong>
                      </td>
                      <td className="text-right tabular">{formatINR(s.actual_bank_deposit_paise)}</td>
                      <td
                        className="text-right tabular"
                        style={{
                          color: s.bank_variance_paise < 0 ? "var(--danger)" : "inherit",
                          fontWeight: s.bank_variance_paise !== 0 ? 700 : 400,
                        }}
                      >
                        {formatINR(s.bank_variance_paise)}
                      </td>
                      <td>
                        <StatusBadge status={s.primary_status} />
                        <div style={{ marginTop: 4, display: "flex", gap: 4, flexWrap: "wrap" }}>
                          {(s.reason_flags || []).map((f) => (
                            <span key={f} className="badge badge-neutral">
                              {f}
                            </span>
                          ))}
                        </div>
                      </td>
                      <td className="text-right">
                        <button
                          type="button"
                          className="btn btn-secondary btn-sm"
                          onClick={() => void openSettlementDrilldown(s.id)}
                        >
                          <Eye size={13} /> Trace
                        </button>
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
            <Pagination page={page} pageSize={25} total={total} onPageChange={setPage} />
          </>
        )}
      </div>

      {/* Payment Drilldown Modal */}
      <Modal
        open={Boolean(paymentDetail)}
        title="Level A Payment Source Drill-Down"
        onClose={() => setPaymentDetail(null)}
      >
        {paymentDetail && (() => {
          const p = paymentDetail.payment as PaymentResult & {
            rule_version_number?: number;
            rule_version_name?: string;
            rule_fee_bps?: number;
            rule_fixed_fee_paise?: number;
          };
          const linked = paymentDetail.linked_settlement as SettlementResult | null;
          return (
            <div>
              <div style={{ display: "flex", gap: 10, alignItems: "center", marginBottom: 12 }}>
                <span className="mono" style={{ fontWeight: 700 }}>{p.payment_reference_display}</span>
                <StatusBadge status={p.primary_status} />
              </div>
              <div className="alert alert-info">
                <strong>Contracted Fee Calculation (Rule v{p.rule_version_number}):</strong>{" "}
                {p.rule_fee_bps ?? 200} bps + {formatINR(p.rule_fixed_fee_paise ?? 0)} fixed ={" "}
                <strong>{formatINR(p.expected_fee_paise)}</strong> expected vs{" "}
                <strong>{formatINR(p.actual_fee_paise)}</strong> actual.
              </div>
              <h3 style={{ fontSize: 14 }}>Candidate Ledger Rows ({p.ledger_count})</h3>
              <pre className="mono" style={{ background: "#f8fafc", padding: 10, borderRadius: 6, overflowX: "auto" }}>
                {JSON.stringify(p.candidate_rows?.ledger || [], null, 2)}
              </pre>
              <h3 style={{ fontSize: 14 }}>Candidate Gateway Rows ({p.gateway_count})</h3>
              <pre className="mono" style={{ background: "#f8fafc", padding: 10, borderRadius: 6, overflowX: "auto" }}>
                {JSON.stringify(p.candidate_rows?.gateway || [], null, 2)}
              </pre>
              {linked && (
                <div style={{ marginTop: 12 }}>
                  <button
                    type="button"
                    className="btn btn-primary btn-sm"
                    onClick={() => {
                      setPaymentDetail(null);
                      setTab("settlements");
                      setSearch(linked.settlement_batch_display);
                    }}
                  >
                    Jump to Settlement Batch {linked.settlement_batch_display} <ArrowRight size={14} />
                  </button>
                </div>
              )}
            </div>
          );
        })()}
      </Modal>

      {/* Settlement Drilldown Modal */}
      <Modal
        open={Boolean(settlementDetail)}
        title="Level B Settlement Batch Traceability"
        onClose={() => setSettlementDetail(null)}
      >
        {settlementDetail && (() => {
          const s = settlementDetail.settlement as SettlementResult & {
            rule_version_number?: number;
            rule_version_name?: string;
          };
          const cp = (settlementDetail.constituent_payments || []) as PaymentResult[];
          return (
            <div>
              <div style={{ display: "flex", gap: 10, alignItems: "center", marginBottom: 12 }}>
                <span className="mono" style={{ fontWeight: 700 }}>{s.settlement_batch_display}</span>
                <StatusBadge status={s.primary_status} />
              </div>
              <div className="alert alert-info">
                <strong>Expected Bank Credit Math (Rule v{s.rule_version_number}):</strong>{" "}
                GW Gross {formatINR(s.gw_gross_paise)} − GW Fee {formatINR(s.gw_fee_paise)} − GW Refund{" "}
                {formatINR(s.gw_refund_paise)} + Signed Adj {formatINR(s.gw_adjustment_paise)} ={" "}
                <strong>{formatINR(s.expected_bank_credit_paise)}</strong>. Bank posted{" "}
                <strong>{formatINR(s.actual_bank_deposit_paise)}</strong> (Variance:{" "}
                <strong>{formatINR(s.bank_variance_paise)}</strong>).
              </div>
              <h3 style={{ fontSize: 14 }}>Constituent Payments ({cp.length})</h3>
              <div className="table-wrap" style={{ marginBottom: 12 }}>
                <table>
                  <thead>
                    <tr>
                      <th>Payment Ref</th>
                      <th>Channel</th>
                      <th className="text-right">Gross</th>
                      <th className="text-right">GW Fee</th>
                      <th className="text-right">Refund</th>
                      <th>Status</th>
                    </tr>
                  </thead>
                  <tbody>
                    {cp.map((p) => (
                      <tr key={p.id}>
                        <td className="mono">{p.payment_reference_display}</td>
                        <td>{p.payment_channel}</td>
                        <td className="text-right tabular">{formatINR(p.gw_gross_paise)}</td>
                        <td className="text-right tabular">{formatINR(p.actual_fee_paise)}</td>
                        <td className="text-right tabular">{formatINR(p.gw_refund_paise)}</td>
                        <td><StatusBadge status={p.primary_status} /></td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
              <h3 style={{ fontSize: 14 }}>Bank Statement Deposit Rows ({s.bank_entry_count})</h3>
              <pre className="mono" style={{ background: "#f8fafc", padding: 10, borderRadius: 6, overflowX: "auto" }}>
                {JSON.stringify(s.bank_entry_ids || [], null, 2)}
              </pre>
              <div style={{ marginTop: 12 }}>
                <button
                  type="button"
                  className="btn btn-primary btn-sm"
                  onClick={() => {
                    setSettlementDetail(null);
                    setTab("payments");
                    setBatchFilter(s.settlement_batch_display);
                    setPage(1);
                  }}
                >
                  Filter Level A Payments for Batch {s.settlement_batch_display} <ArrowRight size={14} />
                </button>
              </div>
            </div>
          );
        })()}
      </Modal>
    </div>
  );
};
