import React from "react";

const STATUS_CLASS: Record<string, string> = {
  MATCHED: "badge-success",
  RESOLVED: "badge-success",
  COMMITTED: "badge-success",
  COMPLETED: "badge-success",
  MATCHED_LATE: "badge-warning",
  PENDING: "badge-warning",
  IN_REVIEW: "badge-info",
  PREVIEW: "badge-info",
  FEE_VARIANCE: "badge-warning",
  AMOUNT_MISMATCH: "badge-danger",
  REFUND_MISMATCH: "badge-danger",
  MISSING_IN_GATEWAY: "badge-danger",
  MISSING_IN_LEDGER: "badge-danger",
  AMBIGUOUS_DUPLICATE: "badge-danger",
  SHORT_SETTLEMENT: "badge-danger",
  OVER_SETTLEMENT: "badge-warning",
  MISSING_IN_BANK: "badge-danger",
  BANK_ONLY_CREDIT: "badge-danger",
  DUPLICATE_DEPOSIT: "badge-danger",
  AMBIGUOUS_BATCH: "badge-danger",
  OPEN: "badge-danger",
  FAILED: "badge-danger",
  REJECTED: "badge-danger",
  CANCELLED: "badge-neutral",
};

export const StatusBadge: React.FC<{ status: string }> = ({ status }) => {
  const cls = STATUS_CLASS[status] || "badge-neutral";
  return <span className={`badge ${cls}`}>{status.replaceAll("_", " ")}</span>;
};
