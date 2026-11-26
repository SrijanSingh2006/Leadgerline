import React, { useCallback, useEffect, useState } from "react";
import { Download, Eye, Sparkles, Upload } from "lucide-react";
import { apiFetch } from "../api/client";
import { Modal } from "../components/Modal";
import { StatusBadge } from "../components/StatusBadge";

interface ImportBatch {
  id: number;
  source_type: string;
  filename: string;
  file_hash: string;
  status: string;
  total_rows: number;
  accepted_rows: number;
  rejected_rows: number;
  conflict_rows: number;
  duplicate_in_file_rows: number;
  uploaded_by_email: string;
  created_at: string;
  committed_at: string | null;
}

interface PreviewIssue {
  row_number: number;
  source_entry_id: string | null;
  status: string;
  error_code: string;
  message: string;
  raw_payload: Record<string, unknown>;
}

interface PreviewResponse {
  import_batch_id: number;
  source_type: string;
  filename: string;
  file_hash: string;
  status: string;
  already_committed_identical: boolean;
  existing_batch_id: number | null;
  total_rows: number;
  accepted_rows: number;
  rejected_rows: number;
  conflict_rows: number;
  duplicate_existing_rows: number;
  duplicate_in_file_rows: number;
  sample_valid_rows: Array<Record<string, unknown>>;
  issues: PreviewIssue[];
}

interface QuarantineRow {
  id: number;
  row_number: number;
  source_entry_id: string | null;
  error_code: string;
  quarantine_reason: string;
  raw_payload: Record<string, unknown>;
}

export const ImportsPage: React.FC = () => {
  const [batches, setBatches] = useState<ImportBatch[]>([]);
  const [sourceType, setSourceType] = useState<string>("payments_ledger");
  const [file, setFile] = useState<File | null>(null);
  const [preview, setPreview] = useState<PreviewResponse | null>(null);
  const [quarantineModal, setQuarantineModal] = useState<{
    open: boolean;
    batchId: number | null;
    rows: QuarantineRow[];
  }>({ open: false, batchId: null, rows: [] });
  const [loading, setLoading] = useState(true);
  const [busy, setBusy] = useState(false);
  const [msg, setMsg] = useState("");
  const [err, setErr] = useState("");

  const loadHistory = useCallback(async () => {
    setLoading(true);
    try {
      const data = await apiFetch<ImportBatch[]>("/api/imports");
      setBatches(data);
    } catch (e) {
      setErr(e instanceof Error ? e.message : "Failed to load import history.");
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => {
    void loadHistory();
  }, [loadHistory]);

  const handlePreview = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!file) {
      setErr("Choose a CSV file first.");
      return;
    }
    setBusy(true);
    setErr("");
    setMsg("");
    try {
      const form = new FormData();
      form.append("source_type", sourceType);
      form.append("file", file);
      const res = await apiFetch<PreviewResponse>("/api/imports/preview", {
        method: "POST",
        body: form,
      });
      setPreview(res);
    } catch (e) {
      setErr(e instanceof Error ? e.message : "Preview failed.");
    } finally {
      setBusy(false);
    }
  };

  const handleConfirm = async () => {
    if (!preview) return;
    setBusy(true);
    setErr("");
    try {
      const res = await apiFetch<{ accepted_rows: number; quarantined_rows: number }>(
        `/api/imports/${preview.import_batch_id}/confirm`,
        { method: "POST" }
      );
      setMsg(
        `Committed batch #${preview.import_batch_id}: ${res.accepted_rows} valid row(s) ingested, ${res.quarantined_rows} quarantined.`
      );
      setPreview(null);
      setFile(null);
      await loadHistory();
    } catch (e) {
      setErr(e instanceof Error ? e.message : "Failed to commit import.");
    } finally {
      setBusy(false);
    }
  };

  const handleCancelPreview = async () => {
    if (!preview) return;
    setBusy(true);
    try {
      if (!preview.already_committed_identical) {
        await apiFetch(`/api/imports/${preview.import_batch_id}/cancel`, {
          method: "POST",
        });
      }
      setPreview(null);
      await loadHistory();
    } catch (e) {
      setErr(e instanceof Error ? e.message : "Cancel failed.");
    } finally {
      setBusy(false);
    }
  };

  const handleLoadDemo = async () => {
    setBusy(true);
    setErr("");
    setMsg("");
    try {
      await apiFetch("/api/imports/load-demo", { method: "POST" });
      setMsg(
        "Synthetic demo dataset loaded across all 3 feeds (including the ₹5 shortfall, fee leakage, ambiguous duplicate, and pending settlement cases). Go to Runs or Overview to reconcile."
      );
      await loadHistory();
    } catch (e) {
      setErr(e instanceof Error ? e.message : "Failed to load demo data.");
    } finally {
      setBusy(false);
    }
  };

  const openQuarantine = async (batchId: number) => {
    try {
      const rows = await apiFetch<QuarantineRow[]>(`/api/imports/${batchId}/quarantine`);
      setQuarantineModal({ open: true, batchId, rows });
    } catch (e) {
      setErr(e instanceof Error ? e.message : "Failed to fetch quarantine rows.");
    }
  };

  return (
    <div>
      <div className="page-header">
        <div>
          <h1>Data Imports &amp; Quarantine</h1>
          <p>
            Download CSV templates, upload feeds with row-level validation preview, and inspect provenance &amp; quarantined rows.
          </p>
        </div>
        <button
          type="button"
          className="btn btn-primary"
          disabled={busy}
          onClick={handleLoadDemo}
        >
          <Sparkles size={15} />
          Load Synthetic Demo Data
        </button>
      </div>

      {msg && <div className="alert alert-success">{msg}</div>}
      {err && <div className="alert alert-error" role="alert">{err}</div>}

      <div className="grid-2" style={{ marginBottom: 18 }}>
        <div className="card">
          <h2 style={{ marginTop: 0, fontSize: 16 }}>Upload &amp; Validate CSV Feed</h2>
          <form onSubmit={handlePreview}>
            <div className="form-group">
              <label htmlFor="imp-source">Feed Type</label>
              <select
                id="imp-source"
                className="select"
                value={sourceType}
                onChange={(e) => setSourceType(e.target.value)}
              >
                <option value="payments_ledger">1. Internal Payments Ledger</option>
                <option value="gateway_settlements">2. Gateway Settlement Detail</option>
                <option value="bank_statements">3. Bank Statement</option>
              </select>
            </div>
            <div className="form-group">
              <label htmlFor="imp-file">CSV File (UTF-8, INR)</label>
              <input
                id="imp-file"
                type="file"
                accept=".csv,text/csv"
                className="input"
                onChange={(e) => setFile(e.target.files?.[0] || null)}
              />
            </div>
            <button type="submit" className="btn btn-primary" disabled={busy}>
              <Upload size={14} />
              {busy ? "Validating..." : "Validate & Preview Import"}
            </button>
          </form>
        </div>

        <div className="card">
          <h2 style={{ marginTop: 0, fontSize: 16 }}>Download CSV Templates &amp; Demo Late Feed</h2>
          <p style={{ color: "#475569", fontSize: 13 }}>
            Initial reconciliation requires all three feeds. Subsequent uploads (such as a late bank statement) can be uploaded individually.
          </p>
          <div style={{ display: "flex", flexWrap: "wrap", gap: 8 }}>
            <a className="btn btn-secondary btn-sm" href="/api/imports/templates/payments_ledger">
              <Download size={14} /> Ledger Template
            </a>
            <a className="btn btn-secondary btn-sm" href="/api/imports/templates/gateway_settlements">
              <Download size={14} /> Gateway Template
            </a>
            <a className="btn btn-secondary btn-sm" href="/api/imports/templates/bank_statements">
              <Download size={14} /> Bank Statement Template
            </a>
            <a className="btn btn-secondary btn-sm" href="/api/imports/demo-late-statement">
              <Download size={14} /> Late Bank Statement Demo CSV
            </a>
          </div>
        </div>
      </div>

      {preview && (
        <div className="card" style={{ marginBottom: 18, borderColor: "var(--primary)" }}>
          <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center", flexWrap: "wrap", gap: 10 }}>
            <div>
              <h2 style={{ margin: 0, fontSize: 16 }}>
                Import Preview — {preview.filename} ({preview.source_type})
              </h2>
              <span className="mono" style={{ fontSize: 12, color: "#64748b" }}>
                SHA-256: {preview.file_hash.slice(0, 16)}…
              </span>
            </div>
            <div style={{ display: "flex", gap: 8 }}>
              <button type="button" className="btn btn-secondary" disabled={busy} onClick={handleCancelPreview}>
                Cancel
              </button>
              {!preview.already_committed_identical && preview.accepted_rows > 0 && (
                <button type="button" className="btn btn-primary" disabled={busy} onClick={handleConfirm}>
                  Confirm &amp; Commit {preview.accepted_rows} Valid Row(s)
                </button>
              )}
              {!preview.already_committed_identical && preview.accepted_rows === 0 && (
                <button type="button" className="btn btn-secondary" disabled={busy} onClick={handleConfirm}>
                  Record Quarantine Only (0 Valid Rows)
                </button>
              )}
            </div>
          </div>

          <div className="kpi-grid" style={{ marginTop: 14 }}>
            <div className="kpi-card">
              <span className="kpi-label">Total Data Rows</span>
              <span className="kpi-value">{preview.total_rows}</span>
            </div>
            <div className="kpi-card">
              <span className="kpi-label">Accepted (Valid)</span>
              <span className="kpi-value" style={{ color: "var(--success)" }}>{preview.accepted_rows}</span>
            </div>
            <div className="kpi-card">
              <span className="kpi-label">Rejected (Quarantine)</span>
              <span className="kpi-value" style={{ color: "var(--danger)" }}>{preview.rejected_rows}</span>
            </div>
            <div className="kpi-card">
              <span className="kpi-label">ID Conflicts</span>
              <span className="kpi-value" style={{ color: "var(--warning)" }}>{preview.conflict_rows}</span>
            </div>
            <div className="kpi-card">
              <span className="kpi-label">Idempotent Skips</span>
              <span className="kpi-value">{preview.duplicate_existing_rows + preview.duplicate_in_file_rows}</span>
            </div>
          </div>

          {preview.issues.length > 0 && (
            <div style={{ marginTop: 10 }}>
              <h3 style={{ fontSize: 14, marginBottom: 8 }}>Validation, Conflict &amp; Duplicate Diagnostics</h3>
              <div className="table-wrap">
                <table>
                  <thead>
                    <tr>
                      <th>CSV Row</th>
                      <th>Source Entry ID</th>
                      <th>Status</th>
                      <th>Code</th>
                      <th>Message</th>
                    </tr>
                  </thead>
                  <tbody>
                    {preview.issues.map((iss, idx) => (
                      <tr key={`${iss.row_number}-${idx}`}>
                        <td className="tabular">{iss.row_number}</td>
                        <td className="mono">{iss.source_entry_id || "—"}</td>
                        <td><StatusBadge status={iss.status} /></td>
                        <td className="mono">{iss.error_code}</td>
                        <td>{iss.message}</td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            </div>
          )}
        </div>
      )}

      <div className="card">
        <h2 style={{ marginTop: 0, fontSize: 16 }}>Import History &amp; Provenance</h2>
        {loading ? (
          <p>Loading import batches…</p>
        ) : batches.length === 0 ? (
          <p style={{ color: "#64748b" }}>No imports yet. Click “Load Synthetic Demo Data” above or upload a CSV file.</p>
        ) : (
          <div className="table-wrap">
            <table>
              <thead>
                <tr>
                  <th>Batch #</th>
                  <th>Feed</th>
                  <th>Filename &amp; Hash</th>
                  <th>Status</th>
                  <th className="text-right">Total</th>
                  <th className="text-right">Accepted</th>
                  <th className="text-right">Rejected</th>
                  <th className="text-right">Conflicts</th>
                  <th>Actor</th>
                  <th>Committed At</th>
                  <th className="text-right">Quarantine</th>
                </tr>
              </thead>
              <tbody>
                {batches.map((b) => (
                  <tr key={b.id}>
                    <td className="tabular">#{b.id}</td>
                    <td className="mono">{b.source_type}</td>
                    <td>
                      <div>{b.filename}</div>
                      <div className="mono" style={{ fontSize: 11, color: "#64748b" }}>
                        {b.file_hash.slice(0, 14)}…
                      </div>
                    </td>
                    <td><StatusBadge status={b.status} /></td>
                    <td className="text-right tabular">{b.total_rows}</td>
                    <td className="text-right tabular">{b.accepted_rows}</td>
                    <td className="text-right tabular">{b.rejected_rows}</td>
                    <td className="text-right tabular">{b.conflict_rows}</td>
                    <td>{b.uploaded_by_email}</td>
                    <td className="tabular">
                      {b.committed_at ? new Date(b.committed_at).toLocaleString() : "—"}
                    </td>
                    <td className="text-right">
                      {(b.rejected_rows > 0 || b.conflict_rows > 0) ? (
                        <button
                          type="button"
                          className="btn btn-secondary btn-sm"
                          onClick={() => void openQuarantine(b.id)}
                        >
                          <Eye size={13} /> Inspect
                        </button>
                      ) : (
                        <span style={{ color: "#94a3b8", fontSize: 12 }}>Clean</span>
                      )}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </div>

      <Modal
        open={quarantineModal.open}
        title={`Quarantined Rows — Batch #${quarantineModal.batchId ?? ""}`}
        onClose={() => setQuarantineModal({ open: false, batchId: null, rows: [] })}
      >
        <div className="table-wrap">
          <table>
            <thead>
              <tr>
                <th>Row #</th>
                <th>Entry ID</th>
                <th>Error Code</th>
                <th>Reason</th>
                <th>Raw Payload</th>
              </tr>
            </thead>
            <tbody>
              {quarantineModal.rows.map((qr) => (
                <tr key={qr.id}>
                  <td className="tabular">{qr.row_number}</td>
                  <td className="mono">{qr.source_entry_id || "—"}</td>
                  <td className="mono">{qr.error_code}</td>
                  <td>{qr.quarantine_reason}</td>
                  <td className="mono" style={{ fontSize: 11 }}>
                    {JSON.stringify(qr.raw_payload)}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      </Modal>
    </div>
  );
};
