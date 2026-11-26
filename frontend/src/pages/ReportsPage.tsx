import React, { useEffect, useState } from "react";
import { useSearchParams } from "react-router-dom";
import { Download, FileSpreadsheet } from "lucide-react";
import { apiFetch, formatINR } from "../api/client";
import { EmptyState } from "../components/EmptyState";

interface RunItem {
  id: string;
  as_of_date: string;
  run_mode: string;
  status: string;
  rule_version_number?: number;
  summary_metrics: Record<string, number>;
}

export const ReportsPage: React.FC = () => {
  const [searchParams] = useSearchParams();
  const [runs, setRuns] = useState<RunItem[]>([]);
  const [selectedRunId, setSelectedRunId] = useState(searchParams.get("run_id") || "");
  const [loading, setLoading] = useState(true);
  const [err, setErr] = useState("");

  useEffect(() => {
    void (async () => {
      try {
        const data = await apiFetch<RunItem[]>("/api/runs");
        const completed = data.filter((r) => r.status === "COMPLETED");
        setRuns(completed);
        if (!selectedRunId && completed.length > 0) {
          setSelectedRunId(completed[0].id);
        }
      } catch (e) {
        setErr(e instanceof Error ? e.message : "Failed to load runs.");
      } finally {
        setLoading(false);
      }
    })();
  }, [selectedRunId]);

  const activeRun = runs.find((r) => r.id === selectedRunId) || runs[0];
  const m = activeRun?.summary_metrics || {};

  const dlUrl = (reportType: string, fmt: "csv" | "xlsx") =>
    `/api/reports/download?run_id=${encodeURIComponent(activeRun?.id || "")}&report_type=${reportType}&fmt=${fmt}`;

  if (loading) return <div className="card">Loading reports…</div>;

  if (!activeRun) {
    return (
      <EmptyState
        title="No Completed Runs for Reporting"
        description="Complete at least one reconciliation run to download Finance summaries, exception reports, and Excel control workbooks."
      />
    );
  }

  const reportCards = [
    {
      key: "control_workbook",
      title: "Three-Way Finance Control Workbook",
      desc: "Multi-sheet formatted Excel (.xlsx) with source feeds, XLOOKUP + SUMIFS reconciliation sheets, conditional formatting, and independent tie-out formulas.",
      xlsxOnly: true,
    },
    {
      key: "finance_summary",
      title: "Executive Finance Summary",
      desc: "Run KPIs, match rates with explicit denominators, and non-double-counting bridge totals matching the dashboard.",
      xlsxOnly: false,
    },
    {
      key: "payment_results",
      title: "Level A Payment Reconciliation Results",
      desc: "Payment-level Ledger vs Gateway comparison with contracted fee math and variance flags.",
      xlsxOnly: false,
    },
    {
      key: "settlement_results",
      title: "Level B Batch Settlement Results",
      desc: "Batch-level Gateway vs Bank Statement comparison with expected bank credit, SLA due dates, and shortfalls.",
      xlsxOnly: false,
    },
    {
      key: "exceptions",
      title: "Exception Review & Action Report",
      desc: "All Level A & Level B breaks with review status, age, exposure, notes, and resolution ownership.",
      xlsxOnly: false,
    },
  ];

  return (
    <div>
      <div className="page-header">
        <div>
          <h1>Authorized Reports &amp; Excel Exports</h1>
          <p>
            Download CSV and Excel deliverables directly tied to the selected run snapshot. Untrusted uploaded strings are formula-sanitized.
          </p>
        </div>
        <select
          aria-label="Select run for reports"
          className="select"
          value={activeRun.id}
          onChange={(e) => setSelectedRunId(e.target.value)}
        >
          {runs.map((r) => (
            <option key={r.id} value={r.id}>
              As-Of {r.as_of_date} • {r.run_mode} • v{r.rule_version_number}
            </option>
          ))}
        </select>
      </div>

      {err && <div className="alert alert-error" role="alert">{err}</div>}

      <div className="kpi-grid">
        <div className="kpi-card">
          <span className="kpi-label">Payment Scope</span>
          <span className="kpi-value">{m.payment_matched || 0} / {m.payment_total || 0}</span>
          <span className="kpi-sub">Matched / Total Keys</span>
        </div>
        <div className="kpi-card">
          <span className="kpi-label">Expected Bank Credit</span>
          <span className="kpi-value">{formatINR(m.expected_bank_credit_paise)}</span>
        </div>
        <div className="kpi-card">
          <span className="kpi-label">Actual Bank Deposit</span>
          <span className="kpi-value">{formatINR(m.actual_bank_deposit_paise)}</span>
        </div>
        <div className="kpi-card">
          <span className="kpi-label">Total Exposure</span>
          <span className="kpi-value" style={{ color: "var(--danger)" }}>
            {formatINR(m.total_exception_exposure_paise)}
          </span>
          <span className="kpi-sub">{m.total_exceptions || 0} exceptions exported</span>
        </div>
      </div>

      <div className="grid-2">
        {reportCards.map((rc) => (
          <div className="card" key={rc.key}>
            <div style={{ display: "flex", alignItems: "center", gap: 8, marginBottom: 6 }}>
              <FileSpreadsheet size={18} color="#1d4ed8" />
              <h2 style={{ margin: 0, fontSize: 16 }}>{rc.title}</h2>
            </div>
            <p style={{ color: "#475569", fontSize: 13, marginTop: 4 }}>{rc.desc}</p>
            <div style={{ display: "flex", gap: 8, marginTop: 12 }}>
              <a className="btn btn-primary btn-sm" href={dlUrl(rc.key, "xlsx")}>
                <Download size={14} /> Download XLSX
              </a>
              {!rc.xlsxOnly && (
                <a className="btn btn-secondary btn-sm" href={dlUrl(rc.key, "csv")}>
                  <Download size={14} /> Download CSV
                </a>
              )}
            </div>
          </div>
        ))}
      </div>
    </div>
  );
};
