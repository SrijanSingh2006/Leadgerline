import React, { useCallback, useEffect, useState } from "react";
import { useSearchParams } from "react-router-dom";
import { CheckCircle, RotateCcw } from "lucide-react";
import { apiFetch, formatINR } from "../api/client";
import { EmptyState } from "../components/EmptyState";
import { Modal } from "../components/Modal";
import { Pagination } from "../components/Pagination";
import { StatusBadge } from "../components/StatusBadge";

interface ExceptionItem {
  id: string;
  run_id: string;
  level: string;
  merchant_id: string;
  gateway: string;
  reference_key: string;
  exception_code: string;
  reason_summary: string;
  signed_variance_paise: number;
  exposure_paise: number;
  age_days: number;
  recommendation: string;
  review_status: string;
  latest_reason: string;
  latest_note: string;
  resolved_by_email: string | null;
  resolved_at: string | null;
}

interface AuditEvent {
  id: number;
  actor_email: string;
  old_status: string | null;
  new_status: string;
  action_type: string;
  reason: string;
  note: string;
  created_at: string;
}

export const ExceptionsPage: React.FC = () => {
  const [searchParams] = useSearchParams();
  const [items, setItems] = useState<ExceptionItem[]>([]);
  const [total, setTotal] = useState(0);
  const [page, setPage] = useState(1);
  const [runIdFilter] = useState(searchParams.get("run_id") || "");
  const [reviewStatus, setReviewStatus] = useState("");
  const [level, setLevel] = useState(searchParams.get("level") || "");
  const [search, setSearch] = useState("");
  const [loading, setLoading] = useState(true);
  const [err, setErr] = useState("");

  // Detail modal
  const [selectedId, setSelectedId] = useState<string | null>(null);
  const [detail, setDetail] = useState<{
    exception: ExceptionItem;
    evidence: Record<string, unknown>;
    audit_events: AuditEvent[];
  } | null>(null);
  const [reason, setReason] = useState("");
  const [note, setNote] = useState("");
  const [saving, setSaving] = useState(false);
  const [modalErr, setModalErr] = useState("");

  const loadList = useCallback(async () => {
    setLoading(true);
    setErr("");
    try {
      const qs = new URLSearchParams({
        page: String(page),
        page_size: "25",
      });
      if (runIdFilter) qs.set("run_id", runIdFilter);
      if (reviewStatus) qs.set("review_status", reviewStatus);
      if (level) qs.set("level", level);
      if (search.trim()) qs.set("search", search.trim());

      const res = await apiFetch<{ items: ExceptionItem[]; total: number }>(
        `/api/exceptions?${qs.toString()}`
      );
      setItems(res.items);
      setTotal(res.total);
    } catch (e) {
      setErr(e instanceof Error ? e.message : "Failed to load exceptions.");
    } finally {
      setLoading(false);
    }
  }, [page, runIdFilter, reviewStatus, level, search]);

  useEffect(() => {
    void loadList();
  }, [loadList]);

  const openDetail = async (id: string) => {
    setSelectedId(id);
    setModalErr("");
    try {
      const res = await apiFetch<{
        exception: ExceptionItem;
        evidence: Record<string, unknown>;
        audit_events: AuditEvent[];
      }>(`/api/exceptions/${id}`);
      setDetail(res);
      setReason("");
      setNote(res.exception.latest_note || "");
    } catch (e) {
      setErr(e instanceof Error ? e.message : "Failed to load exception detail.");
    }
  };

  const updateStatus = async (nextStatus: "OPEN" | "IN_REVIEW" | "RESOLVED") => {
    if (!detail) return;
    setSaving(true);
    setModalErr("");
    try {
      const res = await apiFetch<{
        exception: ExceptionItem;
        evidence: Record<string, unknown>;
        audit_events: AuditEvent[];
      }>(`/api/exceptions/${detail.exception.id}/review`, {
        method: "PATCH",
        body: JSON.stringify({
          review_status: nextStatus,
          reason,
          note,
        }),
      });
      setDetail(res);
      setReason("");
      await loadList();
    } catch (e) {
      setModalErr(e instanceof Error ? e.message : "Failed to update exception status.");
    } finally {
      setSaving(false);
    }
  };

  return (
    <div>
      <div className="page-header">
        <div>
          <h1>Exception Queue &amp; Audit Timeline</h1>
          <p>
            Investigate breaks, review source evidence, and resolve or reopen items with mandatory reasons captured by PostgreSQL audit triggers.
          </p>
        </div>
      </div>

      {err && <div className="alert alert-error" role="alert">{err}</div>}

      <div className="card">
        <div className="filters-bar">
          <input
            aria-label="Search exception reference"
            className="input"
            placeholder="Search reference or reason…"
            value={search}
            onChange={(e) => {
              setSearch(e.target.value);
              setPage(1);
            }}
          />
          <select
            aria-label="Review status filter"
            className="select"
            value={reviewStatus}
            onChange={(e) => {
              setReviewStatus(e.target.value);
              setPage(1);
            }}
          >
            <option value="">All Review Statuses</option>
            <option value="OPEN">OPEN</option>
            <option value="IN_REVIEW">IN_REVIEW</option>
            <option value="RESOLVED">RESOLVED</option>
          </select>
          <select
            aria-label="Level filter"
            className="select"
            value={level}
            onChange={(e) => {
              setLevel(e.target.value);
              setPage(1);
            }}
          >
            <option value="">All Levels</option>
            <option value="PAYMENT">PAYMENT (Level A)</option>
            <option value="SETTLEMENT">SETTLEMENT (Level B)</option>
          </select>
        </div>

        {loading ? (
          <p>Loading exceptions…</p>
        ) : items.length === 0 ? (
          <EmptyState
            title="No Exceptions Matching Filters"
            description="No breaks matched the current criteria or no reconciliation run has completed yet."
          />
        ) : (
          <>
            <div className="table-wrap">
              <table>
                <thead>
                  <tr>
                    <th>Level</th>
                    <th>Reference</th>
                    <th>Merchant / GW</th>
                    <th>Reason Code</th>
                    <th className="text-right">Age</th>
                    <th className="text-right">Signed Var</th>
                    <th className="text-right">Abs Exposure</th>
                    <th>Review Status</th>
                    <th className="text-right">Action</th>
                  </tr>
                </thead>
                <tbody>
                  {items.map((ex) => (
                    <tr key={ex.id}>
                      <td><StatusBadge status={ex.level} /></td>
                      <td className="mono">{ex.reference_key}</td>
                      <td>
                        <div>{ex.merchant_id}</div>
                        <div style={{ fontSize: 11, color: "#64748b" }}>{ex.gateway}</div>
                      </td>
                      <td>
                        <div style={{ fontWeight: 600 }}>{ex.exception_code.replaceAll("_", " ")}</div>
                        <div style={{ fontSize: 12, color: "#475569", maxWidth: 320 }}>
                          {ex.reason_summary}
                        </div>
                      </td>
                      <td className="text-right tabular">{ex.age_days}d</td>
                      <td
                        className="text-right tabular"
                        style={{ color: ex.signed_variance_paise < 0 ? "var(--danger)" : "inherit" }}
                      >
                        {formatINR(ex.signed_variance_paise)}
                      </td>
                      <td className="text-right tabular">
                        <strong>{formatINR(ex.exposure_paise)}</strong>
                      </td>
                      <td><StatusBadge status={ex.review_status} /></td>
                      <td className="text-right">
                        <button
                          type="button"
                          className="btn btn-secondary btn-sm"
                          onClick={() => void openDetail(ex.id)}
                        >
                          Review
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

      <Modal
        open={Boolean(selectedId && detail)}
        title={`Exception Detail — ${detail?.exception.reference_key || ""}`}
        onClose={() => {
          setSelectedId(null);
          setDetail(null);
        }}
      >
        {detail && (
          <div>
            <div style={{ display: "flex", gap: 8, alignItems: "center", flexWrap: "wrap", marginBottom: 12 }}>
              <StatusBadge status={detail.exception.level} />
              <StatusBadge status={detail.exception.exception_code} />
              <StatusBadge status={detail.exception.review_status} />
              <span className="tabular" style={{ fontSize: 13 }}>
                Exposure: <strong>{formatINR(detail.exception.exposure_paise)}</strong> | Signed Variance:{" "}
                <strong>{formatINR(detail.exception.signed_variance_paise)}</strong>
              </span>
            </div>

            <div className="alert alert-info">
              <div><strong>Reason:</strong> {detail.exception.reason_summary}</div>
              <div style={{ marginTop: 4 }}><strong>Next Step:</strong> {detail.exception.recommendation}</div>
              <div style={{ marginTop: 4, fontSize: 12 }}>
                Note: Resolving an exception updates review state only; underlying calculated financial variance stays immutable for Finance auditability.
              </div>
            </div>

            {modalErr && <div className="alert alert-error" role="alert">{modalErr}</div>}

            <div className="form-group">
              <label htmlFor="ex-reason">Action Reason (mandatory for Resolve / Reopen)</label>
              <input
                id="ex-reason"
                className="input"
                value={reason}
                onChange={(e) => setReason(e.target.value)}
                placeholder="e.g., Raised gateway dispute ticket #RZP-9182 for ₹5 bank shortfall"
              />
            </div>

            <div className="form-group">
              <label htmlFor="ex-note">Investigation Notes</label>
              <textarea
                id="ex-note"
                className="textarea"
                rows={3}
                value={note}
                onChange={(e) => setNote(e.target.value)}
                placeholder="Add evidence references or Finance follow-up details…"
              />
            </div>

            <div style={{ display: "flex", gap: 8, flexWrap: "wrap", marginBottom: 16 }}>
              {detail.exception.review_status === "OPEN" && (
                <button
                  type="button"
                  className="btn btn-secondary"
                  disabled={saving}
                  onClick={() => void updateStatus("IN_REVIEW")}
                >
                  Mark In Review
                </button>
              )}
              {detail.exception.review_status !== "RESOLVED" ? (
                <button
                  type="button"
                  className="btn btn-primary"
                  disabled={saving}
                  onClick={() => void updateStatus("RESOLVED")}
                >
                  <CheckCircle size={14} /> Resolve Exception
                </button>
              ) : (
                <button
                  type="button"
                  className="btn btn-danger"
                  disabled={saving}
                  onClick={() => void updateStatus("OPEN")}
                >
                  <RotateCcw size={14} /> Reopen Exception
                </button>
              )}
            </div>

            <h3 style={{ fontSize: 14, marginBottom: 6 }}>Source Evidence</h3>
            <pre className="mono" style={{ background: "#f8fafc", padding: 10, borderRadius: 6, overflowX: "auto", maxHeight: 125 }}>
              {JSON.stringify(detail.evidence, null, 2)}
            </pre>

            <h3 style={{ fontSize: 14, marginTop: 14, marginBottom: 6 }}>
              Database Trigger Audit Timeline ({detail.audit_events.length})
            </h3>
            <div className="table-wrap">
              <table>
                <thead>
                  <tr>
                    <th>Timestamp</th>
                    <th>Actor</th>
                    <th>Transition</th>
                    <th>Reason</th>
                    <th>Note</th>
                  </tr>
                </thead>
                <tbody>
                  {detail.audit_events.map((ev) => (
                    <tr key={ev.id}>
                      <td className="tabular">{new Date(ev.created_at).toLocaleString()}</td>
                      <td>{ev.actor_email}</td>
                      <td>
                        <span className="mono">{ev.old_status || "NEW"} → {ev.new_status}</span>
                      </td>
                      <td>{ev.reason}</td>
                      <td>{ev.note || "—"}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          </div>
        )}
      </Modal>
    </div>
  );
};
