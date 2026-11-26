import React from "react";

interface EmptyStateProps {
  title: string;
  description: string;
  action?: React.ReactNode;
}

export const EmptyState: React.FC<EmptyStateProps> = ({
  title,
  description,
  action,
}) => (
  <div
    className="card"
    style={{
      textAlign: "center",
      padding: "40px 24px",
      background: "#f8fafc",
    }}
  >
    <h3 style={{ margin: "0 0 8px", fontSize: 16 }}>{title}</h3>
    <p style={{ margin: "0 auto 16px", maxWidth: 480, color: "#475569" }}>
      {description}
    </p>
    {action}
  </div>
);
