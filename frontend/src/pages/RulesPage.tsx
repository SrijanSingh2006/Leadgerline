import React, { useCallback, useEffect, useState } from "react";
import { Play, Plus, Save, Trash2 } from "lucide-react";
import { apiFetch, formatINR } from "../api/client";
import { StatusBadge } from "../components/StatusBadge";

interface RuleEntry {
  merchant_id: string;
  gateway: string;
  payment_channel: string;
  fee_bps: number;
  fixed_fee_paise: number;
  amount_tolerance_paise: number;
  fee_tolerance_paise: number;
  settlement_window_days: number;
  priority: number;
  notes: string;
}

interface RuleVersion {
  id: string;
  version_number: number;
  name: string;
  description: string;
  is_active: boolean;
  created_by_email: string;
  created_at: string;
  entries: RuleEntry[];
}

interface RunSummary {
  id: string;
  as_of_date: string;
  status: string;
  rule_version_number?: number;
}

interface ReplayResult {
  baseline_run_id: string;
  as_of_date: string;
  deltas: Record<string, number>;
  status_transitions: Array<{
    from_status: string;
    to_status: string;
    record_count: number;
    expected_fee_delta_paise: number;
  }>;
  sample_affected_cases: Array<{
    level: string;
    merchant_id: string;
    gateway: string;
    reference: string;
    payment_channel: string;
    ledger_gross_paise: number;
    actual_fee_paise: number;
    baseline_status: string;
    replay_status: string;
    baseline_expected_fee_paise: number;
    replay_expected_fee_paise: number;
    baseline_variance_paise: number;
    replay_variance_paise: number;
  }>;
  mutated_official_state: boolean;
}

export const RulesPage: React.FC = () => {
  const [versions, setVersions] = useState<RuleVersion[]>([]);
  const [runs, setRuns] = useState<RunSummary[]>([]);
  const [draftEntries, setDraftEntries] = useState<RuleEntry[]>([]);
  const [baselineRunId, setBaselineRunId] = useState("");
  const [replay, setReplay] = useState<ReplayResult | null>(null);

  const [newName, setNewName] = useState("");
  const [newDesc, setNewDesc] = useState("");
  const [activateNew, setActivateNew] = useState(true);

  const [loading, setLoading] = useState(true);
  const [busy, setBusy] = useState(false);
  const [msg, setMsg] = useState("");
  const [err, setErr] = useState("");

  const loadData = useCallback(async () => {
    setLoading(true);
    try {
      const [vList, rList] = await Promise.all([
        apiFetch<RuleVersion[]>("/api/rules"),
        apiFetch<RunSummary[]>("/api/runs"),
      ]);
      setVersions(vList);
      const completed = rList.filter((r) => r.status === "COMPLETED");
      setRuns(completed);
      if (completed.length > 0 && !baselineRunId) {
        setBaselineRunId(completed[0].id);
      }
      const active = vList.find((v) => v.is_active) || vList[0];
      if (active && draftEntries.length === 0) {
        setDraftEntries(active.entries.map((e) => ({ ...e })));
      }
    } catch (e) {
      setErr(e instanceof Error ? e.message : "Failed to load rules.");
    } finally {
      setLoading(false);
    }
  }, [baselineRunId, draftEntries.length]);

  useEffect(() => {
    void loadData();
  }, [loadData]);

  const updateEntry = (idx: number, field: keyof RuleEntry, value: string | number) => {
    setDraftEntries((prev) =>
      prev.map((row, i) => (i === idx ? { ...row, [field]: value } : row))
    );
  };

  const addEntry = () => {
    setDraftEntries((prev) => [
      ...prev,
      {
        merchant_id: "*",
        gateway: "CASHFREE",
        payment_channel: "CARD",
        fee_bps: 250,
        fixed_fee_paise: 0,
        amount_tolerance_paise: 0,
        fee_tolerance_paise: 100,
        settlement_window_days: 2,
        priority: 10,
        notes: "Proposed card MDR override",
      },
    ]);
  };

  const runReplay = async () => {
    if (!baselineRunId) {
      setErr("Complete at least one baseline reconciliation run before running Rule Replay.");
      return;
    }
    setBusy(true);
    setErr("");
    setMsg("");
    try {
      const res = await apiFetch<ReplayResult>("/api/rules/replay", {
        method: "POST",
        body: JSON.stringify({
          baseline_run_id: baselineRunId,
          draft_entries: draftEntries,
        }),
      });
      setReplay(res);
      setMsg(
        "Rule Replay completed inside a rolled-back simulation transaction. Active rules and official run records were NOT modified."
      );
    } catch (e) {
      setErr(e instanceof Error ? e.message : "Rule Replay failed.");
    } finally {
      setBusy(false);
    }
  };

  const saveVersion = async (e: React.FormEvent) => {
    e.preventDefault();
    setBusy(true);
    setErr("");
    setMsg("");
    try {
      const saved = await apiFetch<RuleVersion>("/api/rules", {
        method: "POST",
        body: JSON.stringify({
          name: newName,
          description: newDesc,
          activate: activateNew,
          entries: draftEntries,
        }),
      });
      setNewName("");
      setNewDesc("");
      setMsg(`Saved rule version v${saved.version_number} (${saved.name}).`);
      const vList = await apiFetch<RuleVersion[]>("/api/rules");
      setVersions(vList);
    } catch (e) {
      setErr(e instanceof Error ? e.message : "Failed to save rule version.");
    } finally {
      setBusy(false);
    }
  };

  if (loading) return <div className="card">Loading versioned rules…</div>;

  return (
    <div>
      <div className="page-header">
        <div>
          <h1>Business Rules &amp; Rule Replay Simulator</h1>
          <p>
            Configure contracted fee basis points, tolerances, and settlement windows. Preview draft impact against a fixed snapshot without mutating official results.
          </p>
        </div>
      </div>

      {msg && <div className="alert alert-success">{msg}</div>}
      {err && <div className="alert alert-error" role="alert">{err}</div>}

      <div className="alert alert-info">
        <strong>Rule Precedence:</strong> Specific rules override wildcards (<span className="mono">*</span>) by specificity score:
        Merchant+Gateway+Channel (7) &gt; Gateway+Channel (3) &gt; Gateway (2) &gt; Workspace Default (0), tie-broken by lowest Priority.
      </div>

      {/* Draft Rule Editor + Replay Controls */}
      <div className="card" style={{ marginBottom: 18 }}>
        <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center", flexWrap: "wrap", gap: 10, marginBottom: 12 }}>
          <h2 style={{ margin: 0, fontSize: 16 }}>Draft Rule Schedule</h2>
          <div style={{ display: "flex", gap: 8, flexWrap: "wrap" }}>
            <button type="button" className="btn btn-secondary btn-sm" onClick={addEntry}>
              <Plus size={14} /> Add Rule Row
            </button>
            <select
              aria-label="Baseline run for replay"
              className="select"
              value={baselineRunId}
              onChange={(e) => setBaselineRunId(e.target.value)}
            >
              {runs.length === 0 && <option value="">No completed runs yet</option>}
              {runs.map((r) => (
                <option key={r.id} value={r.id}>
                  Baseline: As-Of {r.as_of_date} (v{r.rule_version_number})
                </option>
              ))}
            </select>
            <button
              type="button"
              className="btn btn-primary"
              disabled={busy || !baselineRunId}
              onClick={runReplay}
            >
              <Play size={14} /> {busy ? "Simulating..." : "Run Rule Replay Preview"}
            </button>
          </div>
        </div>

        <div className="table-wrap">
          <table>
            <thead>
              <tr>
                <th>Merchant</th>
                <th>Gateway</th>
                <th>Channel</th>
                <th>Fee (bps)</th>
                <th>Fixed (p)</th>
                <th>Amt Tol (p)</th>
                <th>Fee Tol (p)</th>
                <th>Window (days)</th>
                <th>Priority</th>
                <th>Notes</th>
                <th></th>
              </tr>
            </thead>
            <tbody>
              {draftEntries.map((row, idx) => (
                <tr key={idx}>
                  <td>
                    <input
                      aria-label={`Merchant ${idx}`}
                      className="input"
                      style={{ minWidth: 95 }}
                      value={row.merchant_id}
                      onChange={(e) => updateEntry(idx, "merchant_id", e.target.value)}
                    />
                  </td>
                  <td>
                    <input
                      aria-label={`Gateway ${idx}`}
                      className="input"
                      style={{ minWidth: 95 }}
                      value={row.gateway}
                      onChange={(e) => updateEntry(idx, "gateway", e.target.value)}
                    />
                  </td>
                  <td>
                    <input
                      aria-label={`Channel ${idx}`}
                      className="input"
                      style={{ minWidth: 75 }}
                      value={row.payment_channel}
                      onChange={(e) => updateEntry(idx, "payment_channel", e.target.value)}
                    />
                  </td>
                  <td>
                    <input
                      aria-label={`Fee bps ${idx}`}
                      type="number"
                      min={0}
                      max={1500}
                      className="input tabular"
                      style={{ width: 82 }}
                      value={row.fee_bps}
                      onChange={(e) => updateEntry(idx, "fee_bps", Number(e.target.value))}
                    />
                  </td>
                  <td>
                    <input
                      aria-label={`Fixed fee ${idx}`}
                      type="number"
                      min={0}
                      max={50000}
                      className="input tabular"
                      style={{ width: 82 }}
                      value={row.fixed_fee_paise}
                      onChange={(e) => updateEntry(idx, "fixed_fee_paise", Number(e.target.value))}
                    />
                  </td>
                  <td>
                    <input
                      aria-label={`Amt tolerance ${idx}`}
                      type="number"
                      min={0}
                      max={10000}
                      className="input tabular"
                      style={{ width: 82 }}
                      value={row.amount_tolerance_paise}
                      onChange={(e) => updateEntry(idx, "amount_tolerance_paise", Number(e.target.value))}
                    />
                  </td>
                  <td>
                    <input
                      aria-label={`Fee tolerance ${idx}`}
                      type="number"
                      min={0}
                      max={10000}
                      className="input tabular"
                      style={{ width: 82 }}
                      value={row.fee_tolerance_paise}
                      onChange={(e) => updateEntry(idx, "fee_tolerance_paise", Number(e.target.value))}
                    />
                  </td>
                  <td>
                    <input
                      aria-label={`Window days ${idx}`}
                      type="number"
                      min={0}
                      max={15}
                      className="input tabular"
                      style={{ width: 70 }}
                      value={row.settlement_window_days}
                      onChange={(e) => updateEntry(idx, "settlement_window_days", Number(e.target.value))}
                    />
                  </td>
                  <td>
                    <input
                      aria-label={`Priority ${idx}`}
                      type="number"
                      min={1}
                      max={1000}
                      className="input tabular"
                      style={{ width: 70 }}
                      value={row.priority}
                      onChange={(e) => updateEntry(idx, "priority", Number(e.target.value))}
                    />
                  </td>
                  <td>
                    <input
                      aria-label={`Notes ${idx}`}
                      className="input"
                      style={{ minWidth: 160 }}
                      value={row.notes}
                      onChange={(e) => updateEntry(idx, "notes", e.target.value)}
                    />
                  </td>
                  <td>
                    {draftEntries.length > 1 && (
                      <button
                        type="button"
                        className="btn btn-secondary btn-sm"
                        onClick={() =>
                          setDraftEntries((prev) => prev.filter((_, i) => i !== idx))
                        }
                        aria-label="Remove row"
                      >
                        <Trash2 size={13} />
                      </button>
                    )}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>

        <form onSubmit={saveVersion} style={{ marginTop: 16, display: "flex", gap: 10, flexWrap: "wrap", alignItems: "flex-end" }}>
          <div className="form-group" style={{ marginBottom: 0, minWidth: 220 }}>
            <label htmlFor="rv-name">New Rule Version Name</label>
            <input
              id="rv-name"
              className="input"
              required
              minLength={2}
              value={newName}
              onChange={(e) => setNewName(e.target.value)}
              placeholder="e.g., Cashfree Card 250 bps Revision"
            />
          </div>
          <div className="form-group" style={{ marginBottom: 0, flex: 1, minWidth: 240 }}>
            <label htmlFor="rv-desc">Description</label>
            <input
              id="rv-desc"
              className="input"
              value={newDesc}
              onChange={(e) => setNewDesc(e.target.value)}
              placeholder="Updated Cashfree card rate per Q4 addendum"
            />
          </div>
          <label style={{ display: "flex", alignItems: "center", gap: 6, fontSize: 13 }}>
            <input
              type="checkbox"
              checked={activateNew}
              onChange={(e) => setActivateNew(e.target.checked)}
            />
            Set as active rule
          </label>
          <button type="submit" className="btn btn-secondary" disabled={busy}>
            <Save size={14} /> Save as New Rule Version
          </button>
        </form>
      </div>

      {/* Replay Results */}
      {replay && (
        <div className="card" style={{ marginBottom: 18, borderColor: "var(--primary)" }}>
          <h2 style={{ marginTop: 0, fontSize: 16 }}>
            Rule Replay Impact Preview (As-Of {replay.as_of_date} • Non-Mutating)
          </h2>
          <div className="kpi-grid">
            <div className="kpi-card">
              <span className="kpi-label">Payment Matches Delta</span>
              <span className="kpi-value">
                {replay.deltas.payment_matched_delta >= 0 ? "+" : ""}
                {replay.deltas.payment_matched_delta}
              </span>
            </div>
            <div className="kpi-card">
              <span className="kpi-label">Payment Exceptions Delta</span>
              <span className="kpi-value">
                {replay.deltas.payment_exceptions_delta >= 0 ? "+" : ""}
                {replay.deltas.payment_exceptions_delta}
              </span>
            </div>
            <div className="kpi-card">
              <span className="kpi-label">Expected Fee Delta</span>
              <span className="kpi-value">{formatINR(replay.deltas.expected_fee_delta_paise)}</span>
            </div>
            <div className="kpi-card">
              <span className="kpi-label">Total Exposure Delta</span>
              <span className="kpi-value">{formatINR(replay.deltas.total_exposure_delta_paise)}</span>
            </div>
          </div>

          <h3 style={{ fontSize: 14 }}>Status Transitions</h3>
          {replay.status_transitions.length === 0 ? (
            <p style={{ color: "#64748b" }}>No payment status or fee changes under this draft rule set.</p>
          ) : (
            <div className="table-wrap" style={{ marginBottom: 14 }}>
              <table>
                <thead>
                  <tr>
                    <th>From Status</th>
                    <th>To Status</th>
                    <th className="text-right">Affected Records</th>
                    <th className="text-right">Expected Fee Impact</th>
                  </tr>
                </thead>
                <tbody>
                  {replay.status_transitions.map((t, idx) => (
                    <tr key={idx}>
                      <td><StatusBadge status={t.from_status} /></td>
                      <td><StatusBadge status={t.to_status} /></td>
                      <td className="text-right tabular">{t.record_count}</td>
                      <td className="text-right tabular">{formatINR(t.expected_fee_delta_paise)}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          )}

          <h3 style={{ fontSize: 14 }}>Sample Affected Cases</h3>
          <div className="table-wrap">
            <table>
              <thead>
                <tr>
                  <th>Level</th>
                  <th>Reference</th>
                  <th>Gateway / Channel</th>
                  <th>Baseline Status</th>
                  <th>Replay Status</th>
                  <th className="text-right">Old Exp Fee</th>
                  <th className="text-right">New Exp Fee</th>
                  <th className="text-right">Actual Fee</th>
                </tr>
              </thead>
              <tbody>
                {replay.sample_affected_cases.map((c, idx) => (
                  <tr key={idx}>
                    <td><StatusBadge status={c.level} /></td>
                    <td className="mono">{c.reference}</td>
                    <td>{c.gateway} • {c.payment_channel}</td>
                    <td><StatusBadge status={c.baseline_status} /></td>
                    <td><StatusBadge status={c.replay_status} /></td>
                    <td className="text-right tabular">{formatINR(c.baseline_expected_fee_paise)}</td>
                    <td className="text-right tabular">{formatINR(c.replay_expected_fee_paise)}</td>
                    <td className="text-right tabular">{formatINR(c.actual_fee_paise)}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </div>
      )}

      {/* Historical Versions */}
      <div className="card">
        <h2 style={{ marginTop: 0, fontSize: 16 }}>Saved Rule Versions</h2>
        <div className="table-wrap">
          <table>
            <thead>
              <tr>
                <th>Version</th>
                <th>Name &amp; Description</th>
                <th>Status</th>
                <th>Rules Count</th>
                <th>Author</th>
                <th className="text-right">Action</th>
              </tr>
            </thead>
            <tbody>
              {versions.map((v) => (
                <tr key={v.id}>
                  <td className="tabular"><strong>v{v.version_number}</strong></td>
                  <td>
                    <div style={{ fontWeight: 600 }}>{v.name}</div>
                    <div style={{ fontSize: 12, color: "#64748b" }}>{v.description}</div>
                  </td>
                  <td>
                    {v.is_active ? (
                      <span className="badge badge-success">ACTIVE</span>
                    ) : (
                      <span className="badge badge-neutral">HISTORICAL</span>
                    )}
                  </td>
                  <td className="tabular">{v.entries.length}</td>
                  <td>{v.created_by_email}</td>
                  <td className="text-right">
                    <button
                      type="button"
                      className="btn btn-secondary btn-sm"
                      onClick={() => {
                        setDraftEntries(v.entries.map((e) => ({ ...e })));
                        setMsg(`Loaded v${v.version_number} into draft editor.`);
                      }}
                    >
                      Load Into Draft
                    </button>
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      </div>
    </div>
  );
};
