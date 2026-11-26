import React, { useState } from "react";
import { Link, useNavigate } from "react-router-dom";
import { apiFetch } from "../api/client";
import { AuthUser, useAuth } from "../context/AuthContext";

export const RegisterPage: React.FC = () => {
  const { setUser } = useAuth();
  const navigate = useNavigate();
  const [fullName, setFullName] = useState("");
  const [email, setEmail] = useState("");
  const [workspaceName, setWorkspaceName] = useState("Retail Payments Ops");
  const [password, setPassword] = useState("");
  const [error, setError] = useState("");
  const [submitting, setSubmitting] = useState(false);

  const handleSubmit = async (e: React.FormEvent) => {
    e.preventDefault();
    setError("");
    setSubmitting(true);
    try {
      const user = await apiFetch<AuthUser>("/api/auth/register", {
        method: "POST",
        body: JSON.stringify({
          email,
          full_name: fullName,
          password,
          workspace_name: workspaceName,
        }),
      });
      setUser(user);
      navigate("/");
    } catch (err) {
      setError(err instanceof Error ? err.message : "Registration failed.");
    } finally {
      setSubmitting(false);
    }
  };

  return (
    <div className="auth-shell">
      <div className="auth-card">
        <div className="auth-brand">
          <div className="brand-mark">L</div>
          <div>
            <h1 style={{ margin: 0, fontSize: 20 }}>Create Ledgerline Workspace</h1>
            <p style={{ margin: 0, fontSize: 12, color: "#64748b" }}>
              Synthetic Three-Way Payment Reconciliation Suite
            </p>
          </div>
        </div>

        <div className="alert alert-info" style={{ marginTop: 14 }}>
          Each account provisions an isolated workspace with default MDR fee rules (200 bps) and an INR business-day calendar.
        </div>

        {error && <div className="alert alert-error" role="alert">{error}</div>}

        <form onSubmit={handleSubmit}>
          <div className="form-group">
            <label htmlFor="reg-name">Full Name</label>
            <input
              id="reg-name"
              className="input"
              required
              minLength={2}
              value={fullName}
              onChange={(e) => setFullName(e.target.value)}
              placeholder="Aarav Mehta"
            />
          </div>
          <div className="form-group">
            <label htmlFor="reg-email">Work Email</label>
            <input
              id="reg-email"
              type="email"
              className="input"
              required
              value={email}
              onChange={(e) => setEmail(e.target.value)}
              placeholder="analyst@example.com"
            />
          </div>
          <div className="form-group">
            <label htmlFor="reg-ws">Workspace Name</label>
            <input
              id="reg-ws"
              className="input"
              required
              minLength={2}
              value={workspaceName}
              onChange={(e) => setWorkspaceName(e.target.value)}
            />
          </div>
          <div className="form-group">
            <label htmlFor="reg-pw">Password</label>
            <input
              id="reg-pw"
              type="password"
              className="input"
              required
              minLength={10}
              maxLength={128}
              value={password}
              onChange={(e) => setPassword(e.target.value)}
              placeholder="Min 10 chars, upper, lower & digit"
            />
            <span style={{ fontSize: 11, color: "#64748b" }}>
              Use 10–128 characters including uppercase, lowercase, and a number.
            </span>
          </div>
          <button
            type="submit"
            className="btn btn-primary"
            style={{ width: "100%", marginTop: 6 }}
            disabled={submitting}
          >
            {submitting ? "Provisioning workspace..." : "Create Account & Workspace"}
          </button>
        </form>

        <div style={{ marginTop: 16, textAlign: "center", fontSize: 13 }}>
          Already have an account? <Link to="/login">Sign in</Link>
        </div>
      </div>
    </div>
  );
};
