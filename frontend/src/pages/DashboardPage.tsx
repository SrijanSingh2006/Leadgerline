import React, { useCallback, useEffect, useState } from "react";
import { Link, useNavigate } from "react-router-dom";
import {
  Bar,
  BarChart,
  CartesianGrid,
  Legend,
  Line,
  ComposedChart,
  ResponsiveContainer,
  Tooltip,
  XAxis,
  YAxis,
} from "recharts";
import { Play, Upload } from "lucide-react";
import { apiFetch, formatINR } from "../api/client";
import { EmptyState } from "../components/EmptyState";
import { StatusBadge } from "../components/StatusBadge";

interface RunItem {
  id: string;
  as_of_date: string;
  cutoff_ts: string;
  run_mode: string;
  status: string;
  rule_version_number?: number;
  rule_version_name?: string;
  summary_metrics: Record<string, number>;
  started_at: string;
  duration_ms?: number;
}

interface DashboardResponse {
  run: RunItem | null;
  available_runs: RunItem[];
  trend: Array<{
    payment_date: string;
    gateway: string;
    total_payments: number;
    matched_payments: number;
    ledger_gross_paise: number;
    gw_gross_paise: number;
    expected_fee_paise: number;
    actual_fee_paise: number;
    net_fee_variance_paise: number;
  }>;
  gateway_breakdown: Array<{
    gateway: string;
    payment_total: number;
    payment_matched: number;
    settlement_total: number;
    settlement_matched: number;
    expected_bank_credit_paise: number;
    actual_bank_deposit_paise: number;
    bank_variance_paise: number;
  }>;
  exception_breakdown: Array<{
    level: string;
    exception_code: string;
    item_count: number;
    exposure_paise: number;
  }>;
  feed_counts: Record<string, number>;
  synthetic_notice: string;
}

export const DashboardPage: React.FC = () => {
  const navigate = useNavigate();
  const [data, setData] = useState<DashboardResponse | null>(null);
  const [selectedRunId, setSelectedRunId] = useState<string>("");
  const [loading, setLoading] = useState(true);
  const [runningDemo, setRunningDemo] = useState(false);
  const [error, setError] = useState("");

  const loadDashboard = useCallback(async (runId?: string) => {
    setLoading(true);
    setError("");
    try {
      const qs = runId ? `?run_id=${encodeURIComponent(runId)}` : "";
      const res = await apiFetch<DashboardResponse>(`/api/recon/dashboard${qs}`);
      setData(res);
      if (res.run?.id) {
        setSelectedRunId(res.run.id);
      }
    } catch (e) {
      setError(e instanceof Error ? e.message : "Failed to load dashboard.");
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => {
    void loadDashboard();
  }, [loadDashboard]);

  const handleQuickDemoAndRun = async () => {
    setRunningDemo(true);
    setError("");
    try {
      await apiFetch("/api/imports/load-demo", { method: "POST" });
      const created = await apiFetch<RunItem>("/api/runs", {
        method: "POST",
        body: JSON.stringify({ as_of_date: "2026-11-12" }),
      });
      await loadDashboard(created.id);
    } catch (e) {
      setError(e instanceof Error ? e.message : "Failed to load demo and run.");
    } finally {
      setRunningDemo(false);
    }
  };

  if (loading) {
    return <div className="card">Loading reconciliation dashboard…</div>;
  }

  const run = data?.run;
  const m = run?.summary_metrics || {};
  const pTot = m.payment_total || 0;
  const pMat = m.payment_matched || 0;
  const pRate = pTot ? ((pMat / pTot) * 100).toFixed(1) : "0.0";

  const sElig = m.settlement_eligible_settled || 0;
  const sMat = m.settlement_matched || 0;
  const sPnd = m.settlement_pending || 0;
  const sRate = sElig ? ((sMat / sElig) * 100).toFixed(1) : "0.0";

  const chartData = (data?.gateway_breakdown || []).map((g) => ({
    gateway: g.gateway,
    "Expected Credit (₹)": Number((g.expected_bank_credit_paise / 100).toFixed(2)),
    "Actual Deposit (₹)": Number((g.actual_bank_deposit_paise / 100).toFixed(2)),
  }));

  const dailyMap = new Map<
    string,
    { date: string; "Ledger Gross (₹)": number; "Expected Fee (₹)": number; "Actual Fee (₹)": number }
  >();
  for (const pt of data?.trend || []) {
    const existing = dailyMap.get(pt.payment_date) || {
      date: pt.payment_date,
      "Ledger Gross (₹)": 0,
      "Expected Fee (₹)": 0,
      "Actual Fee (₹)": 0,
    };
    existing["Ledger Gross (₹)"] = Number(
      (existing["Ledger Gross (₹)"] + pt.ledger_gross_paise / 100).toFixed(2)
    );
    existing["Expected Fee (₹)"] = Number(
      (existing["Expected Fee (₹)"] + pt.expected_fee_paise / 100).toFixed(2)
    );
    existing["Actual Fee (₹)"] = Number(
      (existing["Actual Fee (₹)"] + pt.actual_fee_paise / 100).toFixed(2)
    );
    dailyMap.set(pt.payment_date, existing);
  }
  const dailyTrendData = Array.from(dailyMap.values()).sort((a, b) =>
    a.date.localeCompare(b.date)
  );

  return (
    <div>
      <div className="page-header">
        <div>
          <h1>Three-Way Payment Reconciliation Overview</h1>
          <p>
            Answering Finance: “We collected payments via UPI &amp; cards — did we receive the right amount in the bank, and can we explain every rupee of difference?”
          </p>
        </div>
        <div style={{ display: "flex", gap: 10, alignItems: "center", flexWrap: "wrap" }}>
          {data && data.available_runs.length > 0 && (
            <select
              aria-label="Select reconciliation run"
              className="select"
              value={selectedRunId}
              onChange={(e) => {
                setSelectedRunId(e.target.value);
                void loadDashboard(e.target.value);
              }}
            >
              {data.available_runs
                .filter((r) => r.status === "COMPLETED")
                .map((r) => (
                  <option key={r.id} value={r.id}>
                    As-Of {r.as_of_date} • {r.run_mode} • v{r.rule_version_number} ({r.id.slice(0, 6)})
                  </option>
                ))}
            </select>
          )}
          <button
            type="button"
            className="btn btn-primary"
            onClick={() => navigate("/runs")}
          >
            <Play size={14} />
            Run Controls
          </button>
        </div>
      </div>

      {error && <div className="alert alert-error" role="alert">{error}</div>}

      {!run || run.status !== "COMPLETED" ? (
        <EmptyState
          title="No Completed Reconciliation Run Yet"
          description="Load the synthetic three-feed retail dataset (Ledger, Gateway Settlements, Bank Statements) or upload your own CSV feeds to execute Level A & Level B reconciliation."
          action={
            <div style={{ display: "flex", gap: 10, justifyContent: "center", flexWrap: "wrap" }}>
              <button
                type="button"
                className="btn btn-primary"
                disabled={runningDemo}
                onClick={handleQuickDemoAndRun}
              >
                {runningDemo ? "Loading & Reconciling..." : "Load Synthetic Demo & Run As-Of 2026-11-12"}
              </button>
              <Link to="/imports" className="btn btn-secondary">
                <Upload size={14} />
                Go to Data Imports
              </Link>
            </div>
          }
        />
      ) : (
        <>
          <div className="kpi-grid">
            <div className="kpi-card">
              <span className="kpi-label">Transaction Match Rate (Level A)</span>
              <span className="kpi-value" style={{ color: "var(--success)" }}>
                {pRate}%
              </span>
              <span className="kpi-sub tabular">
                <Link to={`/reconciliation?run_id=${run.id}&tab=payments`}>
                  {pMat} matched / {pTot} payment keys
                </Link>
              </span>
            </div>

            <div className="kpi-card">
              <span className="kpi-label">Settlement Match Rate (Level B)</span>
              <span className="kpi-value" style={{ color: "var(--primary)" }}>
                {sRate}%
              </span>
              <span className="kpi-sub tabular">
                <Link to={`/reconciliation?run_id=${run.id}&tab=settlements`}>
                  {sMat} matched / {sElig} due batches
                </Link>{" "}
                ({sPnd} pending)
              </span>
            </div>

            <div className="kpi-card">
              <span className="kpi-label">Pending Within Window</span>
              <span className="kpi-value" style={{ color: "var(--warning)" }}>
                {formatINR(m.pending_bank_credit_paise)}
              </span>
              <span className="kpi-sub tabular">
                <Link to={`/reconciliation?run_id=${run.id}&tab=settlements&status=PENDING`}>
                  {sPnd} batch(es) not yet due as of {run.as_of_date}
                </Link>
              </span>
            </div>

            <div className="kpi-card">
              <span className="kpi-label">Open Exceptions &amp; Exposure</span>
              <span className="kpi-value" style={{ color: "var(--danger)" }}>
                {formatINR(m.total_exception_exposure_paise)}
              </span>
              <span className="kpi-sub tabular">
                <Link to={`/exceptions?run_id=${run.id}`}>
                  {m.total_open_exceptions || 0} open / {m.total_exceptions || 0} total breaks (abs exposure)
                </Link>
              </span>
            </div>

            <div className="kpi-card">
              <span className="kpi-label">Expected vs Received Bank Credit</span>
              <span className="kpi-value">{formatINR(m.actual_bank_deposit_paise)}</span>
              <span className="kpi-sub tabular">
                Expected: {formatINR(m.expected_bank_credit_paise)} | Signed Bank Var:{" "}
                <strong
                  style={{
                    color: (m.bank_signed_variance_paise || 0) < 0 ? "var(--danger)" : "var(--ink)",
                  }}
                >
                  {formatINR(m.bank_signed_variance_paise)}
                </strong>
              </span>
            </div>
          </div>

          {/* Non-Double-Counting Finance Bridge */}
          <div className="card" style={{ marginBottom: 18 }}>
            <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center", flexWrap: "wrap", gap: 8 }}>
              <h2 style={{ margin: 0, fontSize: 16 }}>
                Finance Reconciliation Bridge (Zero Double-Counting)
              </h2>
              <span className="badge badge-info">
                Rule v{run.rule_version_number}: {run.rule_version_name}
              </span>
            </div>
            <p style={{ margin: "6px 0 12px", color: "#475569", fontSize: 13 }}>
              Level A isolates contracted MDR fee leakage (<strong>{formatINR(m.fee_variance_paise)}</strong> signed fee variance) against reported gateway fees, while Level B measures bank settlement variance (<strong>{formatINR(m.bank_signed_variance_paise)}</strong> signed) against expected net bank credit (<span className="mono">GW Gross - GW Fee - GW Refund + Signed Adj</span>).
            </p>
            <div className="table-wrap">
              <table>
                <thead>
                  <tr>
                    <th>Bridge Component</th>
                    <th className="text-right">Amount (INR)</th>
                    <th>Scope / Definition</th>
                  </tr>
                </thead>
                <tbody>
                  <tr>
                    <td>Internal Ledger Gross</td>
                    <td className="text-right tabular">{formatINR(m.ledger_gross_paise)}</td>
                    <td>Captured sales across UPI &amp; Cards</td>
                  </tr>
                  <tr>
                    <td>Gateway Gross Settled</td>
                    <td className="text-right tabular">{formatINR(m.gw_gross_paise)}</td>
                    <td>Reported gross across gateway settlement detail</td>
                  </tr>
                  <tr>
                    <td>Level A Contracted vs Actual Fee Variance</td>
                    <td className="text-right tabular">{formatINR(m.fee_variance_paise)}</td>
                    <td>Reported fee ({formatINR(m.actual_fee_paise)}) vs rule expected ({formatINR(m.expected_fee_paise)})</td>
                  </tr>
                  <tr>
                    <td>Expected Net Bank Credit</td>
                    <td className="text-right tabular">{formatINR(m.expected_bank_credit_paise)}</td>
                    <td>GW Gross − GW Fee − GW Refund + Signed Adjustments</td>
                  </tr>
                  <tr>
                    <td>Pending Settlements (Within Window)</td>
                    <td className="text-right tabular">{formatINR(m.pending_bank_credit_paise)}</td>
                    <td>Excluded from settled bank variance until due date passes</td>
                  </tr>
                  <tr>
                    <td>Actual Bank Statement Deposits</td>
                    <td className="text-right tabular">{formatINR(m.actual_bank_deposit_paise)}</td>
                    <td>Posted credits matched by batch or mapped bank reference</td>
                  </tr>
                  <tr>
                    <td><strong>Net Signed Bank Variance (Excl. Pending)</strong></td>
                    <td className="text-right tabular"><strong>{formatINR(m.bank_signed_variance_paise)}</strong></td>
                    <td>Includes the ₹5.00 shortfall on BATCH-RZP-20261110-01</td>
                  </tr>
                </tbody>
              </table>
            </div>
          </div>

          <div className="grid-2" style={{ marginBottom: 18 }}>
            <div className="card">
              <h2 style={{ marginTop: 0, fontSize: 16 }}>Expected Credit vs Bank Deposit by Gateway</h2>
              <div style={{ width: "100%", height: 270 }}>
                <ResponsiveContainer>
                  <BarChart data={chartData}>
                    <CartesianGrid strokeDasharray="3 3" stroke="#e2e8f0" />
                    <XAxis dataKey="gateway" />
                    <YAxis />
                    <Tooltip />
                    <Legend />
                    <Bar dataKey="Expected Credit (₹)" fill="#1d4ed8" radius={[4, 4, 0, 0]} />
                    <Bar dataKey="Actual Deposit (₹)" fill="#059669" radius={[4, 4, 0, 0]} />
                  </BarChart>
                </ResponsiveContainer>
              </div>
            </div>

            <div className="card">
              <h2 style={{ marginTop: 0, fontSize: 16 }}>Daily Gross Volume &amp; Fee Trend</h2>
              <div style={{ width: "100%", height: 270 }}>
                <ResponsiveContainer>
                  <ComposedChart data={dailyTrendData}>
                    <CartesianGrid strokeDasharray="3 3" stroke="#e2e8f0" />
                    <XAxis dataKey="date" />
                    <YAxis yAxisId="left" />
                    <YAxis yAxisId="right" orientation="right" />
                    <Tooltip />
                    <Legend />
                    <Bar yAxisId="left" dataKey="Ledger Gross (₹)" fill="#1d4ed8" radius={[4, 4, 0, 0]} />
                    <Line yAxisId="right" type="monotone" dataKey="Actual Fee (₹)" stroke="#dc2626" strokeWidth={2} />
                    <Line yAxisId="right" type="monotone" dataKey="Expected Fee (₹)" stroke="#059669" strokeWidth={2} />
                  </ComposedChart>
                </ResponsiveContainer>
              </div>
            </div>
          </div>

          <div className="card">
            <h2 style={{ marginTop: 0, fontSize: 16 }}>Exception Exposure Breakdown</h2>
            <div className="table-wrap">
              <table>
                <thead>
                  <tr>
                    <th>Level</th>
                    <th>Reason Code</th>
                    <th className="text-right">Count</th>
                    <th className="text-right">Abs Exposure</th>
                  </tr>
                </thead>
                <tbody>
                  {(data?.exception_breakdown || []).map((row) => (
                    <tr key={`${row.level}-${row.exception_code}`}>
                      <td><StatusBadge status={row.level} /></td>
                      <td>
                        <Link to={`/exceptions?run_id=${run.id}&level=${row.level}`}>
                          {row.exception_code.replaceAll("_", " ")}
                        </Link>
                      </td>
                      <td className="text-right tabular">{row.item_count}</td>
                      <td className="text-right tabular">{formatINR(row.exposure_paise)}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          </div>
        </>
      )}
    </div>
  );
};
