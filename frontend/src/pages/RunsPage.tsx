import React, { useCallback, useEffect, useState } from "react";
import { Link } from "react-router-dom";
import { Play } from "lucide-react";
import { apiFetch, formatINR } from "../api/client";
import { StatusBadge } from "../components/StatusBadge";

interface RuleVersion {
  id: string;
  version_number: number;
  name: string;
  is_active: boolean;
}

interface RunRecord {
  id: string;
  run_mode: string;
  status: string;
  as_of_date: string;
  cutoff_ts: string;
  rule_version_number?: number;
  rule_version_name?: string;
  snapshot_max_import_id?: number;
  snapshot_manifest: Record<string, unknown>;
  summary_metrics: Record<string, number>;
  triggered_by_email?: string;
  started_at: string;
  duration_ms?: number;
  error_message?: string;
}

export const RunsPage: React.FC = () => {
  const [runs, setRuns] = useState<RunRecord[]>([]);
  const [rules, setRules] = useState<RuleVersion[]>([]);
  const [asOfDate, setAsOfDate] = useState("2026-11-12");
  const [ruleVersionId, setRuleVersionId] = useState("");
  const [loading, setLoading] = useState(true);
  const [running, setRunning] = useState(false);
  const [msg, setMsg] = useState("");
  const [err, setErr] = useState("");

  const loadAll = useCallback(async () => {
    setLoading(true);
    try {
      const [runList, ruleList] = await Promise.all([
        apiFetch<RunRecord[]>("/api/runs"),
        apiFetch<RuleVersion[]>("/api/rules"),
      ]);
      setRuns(runList);
      setRules(ruleList);
      const active = ruleList.find((r) => r.is_active) || ruleList[0];
      if (active && !ruleVersionId) {
        setRuleVersionId(active.id);
      }
    } catch (e) {
      setErr(e instanceof Error ? e.message : "Failed to load run history.");
    } finally {
      setLoading(false);
    }
  }, [ruleVersionId]);

  useEffect(() => {
    void loadAll();
  }, [loadAll]);

  const handleRun = async (e: React.FormEvent) => {
    e.preventDefault();
    setRunning(true);
    setMsg("");
    setErr("");
    try {
      const created = await apiFetch<RunRecord>("/api/runs", {
        method: "POST",
        body: JSON.stringify({
          as_of_date: asOfDate || null,
          rule_version_id: ruleVersionId || null,
        }),
      });
      setMsg(
        `Run ${created.id.slice(0, 8)} completed in ${created.duration_ms ?? 0}ms via PL/pgSQL run_reconciliation.`
      );
      await loadAll();
    } catch (e) {
      setErr(e instanceof Error ? e.message : "Run failed.");
      await loadAll();
    } finally {
      setRunning(false);
    }
  };

  return (
    <div>
      <div className="page-header">
        <div>
          <h1>Reconciliation Runs &amp; Automation</h1>
          <p>
            Execute manual runs with explicit Asia/Kolkata as-of dates, inspect historical snapshots and failed attempts, and monitor CLI scheduler jobs.
          </p>
        </div>
      </div>

      {msg && <div className="alert alert-success">{msg}</div>}
      {err && <div className="alert alert-error" role="alert">{err}</div>}

      <div className="grid-2" style={{ marginBottom: 18 }}>
        <div className="card">
          <h2 style={{ marginTop: 0, fontSize: 16 }}>Trigger Manual Reconciliation Run</h2>
          <form onSubmit={handleRun}>
            <div className="form-group">
              <label htmlFor="run-asof">Business As-Of Date (Asia/Kolkata)</label>
              <input
                id="run-asof"
                type="date"
                className="input"
                value={asOfDate}
                onChange={(e) => setAsOfDate(e.target.value)}
              />
              <span style={{ fontSize: 11, color: "#64748b" }}>
                Use 2026-11-12 for initial demo (keeps 2026-11-11 batch PENDING); use 2026-11-16 after uploading the late bank statement.
              </span>
            </div>
            <div className="form-group">
              <label htmlFor="run-rule">Rule Version</label>
              <select
                id="run-rule"
                className="select"
                value={ruleVersionId}
                onChange={(e) => setRuleVersionId(e.target.value)}
              >
                {rules.map((rv) => (
                  <option key={rv.id} value={rv.id}>
                    v{rv.version_number} — {rv.name} {rv.is_active ? "(Active)" : ""}
                  </option>
                ))}
              </select>
            </div>
            <button type="submit" className="btn btn-primary" disabled={running}>
              <Play size={14} /> {running ? "Executing Stored Procedure..." : "Run Reconciliation"}
            </button>
          </form>
        </div>

        <div className="card">
          <h2 style={{ marginTop: 0, fontSize: 16 }}>Scheduled CLI &amp; Cron Automation</h2>
          <p style={{ color: "#475569", fontSize: 13 }}>
            Both manual UI runs and automated batch runs call the exact same PostgreSQL stored procedure <span className="mono">CALL run_reconciliation(...)</span> serialized with advisory locks.
          </p>
          <pre className="mono" style={{ background: "#0f172a", color: "#e2e8f0", padding: 12, borderRadius: 6, overflowX: "auto" }}>
            {`# CLI one-shot scheduled run\npython -m app.jobs.reconcile_job --as-of-date 2026-11-12\n\n# Docker scheduler daemon\npython -m app.jobs.scheduler`}
          </pre>
        </div>
      </div>

      <div className="card">
        <h2 style={{ marginTop: 0, fontSize: 16 }}>Run Execution History</h2>
        {loading ? (
          <p>Loading run history…</p>
        ) : runs.length === 0 ? (
          <p style={{ color: "#64748b" }}>No reconciliation runs executed yet.</p>
        ) : (
          <div className="table-wrap">
            <table>
              <thead>
                <tr>
                  <th>Run ID</th>
                  <th>Mode</th>
                  <th>Status</th>
                  <th>As-Of Date</th>
                  <th>Rule Version</th>
                  <th>Snapshot</th>
                  <th className="text-right">Duration</th>
                  <th className="text-right">Open Exposure</th>
                  <th>Outcome / Links</th>
                </tr>
              </thead>
              <tbody>
                {runs.map((r) => (
                  <tr key={r.id}>
                    <td className="mono">{r.id.slice(0, 8)}…</td>
                    <td><StatusBadge status={r.run_mode} /></td>
                    <td><StatusBadge status={r.status} /></td>
                    <td className="tabular">{r.as_of_date}</td>
                    <td>v{r.rule_version_number} ({r.rule_version_name})</td>
                    <td className="tabular">
                      {r.snapshot_max_import_id ? `Import ≤ #${r.snapshot_max_import_id}` : "—"}
                    </td>
                    <td className="text-right tabular">{r.duration_ms ? `${r.duration_ms} ms` : "—"}</td>
                    <td className="text-right tabular">
                      {r.status === "COMPLETED"
                        ? formatINR(r.summary_metrics?.total_exception_exposure_paise || 0)
                        : "—"}
                    </td>
                    <td>
                      {r.status === "COMPLETED" ? (
                        <div style={{ display: "flex", gap: 8, fontSize: 12 }}>
                          <Link to={`/?run_id=${r.id}`}>Overview</Link>
                          <Link to={`/exceptions?run_id=${r.id}`}>Exceptions</Link>
                          <Link to={`/reports?run_id=${r.id}`}>Reports</Link>
                        </div>
                      ) : (
                        <span style={{ color: "var(--danger)", fontSize: 12 }}>{r.error_message || "Run failed"}</span>
                      )}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </div>
    </div>
  );
};
