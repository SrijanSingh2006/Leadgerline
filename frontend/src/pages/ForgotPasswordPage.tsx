import React, { useState } from "react";
import { Link } from "react-router-dom";
import { apiFetch } from "../api/client";

export const ForgotPasswordPage: React.FC = () => {
  const [email, setEmail] = useState("");
  const [message, setMessage] = useState("");
  const [error, setError] = useState("");
  const [submitting, setSubmitting] = useState(false);

  const handleSubmit = async (e: React.FormEvent) => {
    e.preventDefault();
    setError("");
    setMessage("");
    setSubmitting(true);
    try {
      const res = await apiFetch<{ message: string }>("/api/auth/forgot-password", {
        method: "POST",
        body: JSON.stringify({ email }),
      });
      setMessage(res.message);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Could not process request.");
    } finally {
      setSubmitting(false);
    }
  };

  return (
    <div className="auth-shell">
      <div className="auth-card">
        <h1 style={{ marginTop: 0, fontSize: 20 }}>Reset Password</h1>
        <p style={{ color: "#475569", fontSize: 13 }}>
          Enter your account email. In local verification mode, check Mailpit (<span className="mono">http://localhost:8025</span>) for the single-use reset link.
        </p>

        {message && <div className="alert alert-success">{message}</div>}
        {error && <div className="alert alert-error" role="alert">{error}</div>}

        <form onSubmit={handleSubmit}>
          <div className="form-group">
            <label htmlFor="fp-email">Email</label>
            <input
              id="fp-email"
              type="email"
              className="input"
              required
              value={email}
              onChange={(e) => setEmail(e.target.value)}
            />
          </div>
          <button type="submit" className="btn btn-primary" style={{ width: "100%" }} disabled={submitting}>
            {submitting ? "Sending..." : "Send Reset Link"}
          </button>
        </form>

        <div style={{ marginTop: 16, textAlign: "center", fontSize: 13 }}>
          <Link to="/login">Back to Sign In</Link>
        </div>
      </div>
    </div>
  );
};
