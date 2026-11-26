import React, { useEffect, useState } from "react";
import { useNavigate } from "react-router-dom";
import { apiFetch, setCsrfToken } from "../api/client";
import { useAuth } from "../context/AuthContext";

interface SessionItem {
  id: string;
  created_at: string;
  last_seen_at: string;
  expires_at: string;
  user_agent: string | null;
  ip_address: string | null;
  is_current: boolean;
}

export const SettingsPage: React.FC = () => {
  const { user, logout } = useAuth();
  const navigate = useNavigate();
  const [sessions, setSessions] = useState<SessionItem[]>([]);
  const [currentPassword, setCurrentPassword] = useState("");
  const [newPassword, setNewPassword] = useState("");
  const [msg, setMsg] = useState("");
  const [err, setErr] = useState("");

  const loadSessions = async () => {
    try {
      const data = await apiFetch<SessionItem[]>("/api/auth/sessions");
      setSessions(data);
    } catch (e) {
      setErr(e instanceof Error ? e.message : "Failed to load sessions");
    }
  };

  useEffect(() => {
    void loadSessions();
  }, []);

  const handlePasswordChange = async (e: React.FormEvent) => {
    e.preventDefault();
    setMsg("");
    setErr("");
    try {
      const res = await apiFetch<{ message: string; csrf_token: string }>(
        "/api/auth/change-password",
        {
          method: "POST",
          body: JSON.stringify({
            current_password: currentPassword,
            new_password: newPassword,
          }),
        }
      );
      setCsrfToken(res.csrf_token);
      setCurrentPassword("");
      setNewPassword("");
      setMsg(res.message);
      await loadSessions();
    } catch (e) {
      setErr(e instanceof Error ? e.message : "Failed to update password.");
    }
  };

  const handleRevoke = async (sessionId: string, isCurrent: boolean) => {
    setErr("");
    try {
      await apiFetch(`/api/auth/sessions/${sessionId}`, { method: "DELETE" });
      if (isCurrent) {
        await logout();
        navigate("/login");
        return;
      }
      setMsg("Session revoked.");
      await loadSessions();
    } catch (e) {
      setErr(e instanceof Error ? e.message : "Failed to revoke session.");
    }
  };

  return (
    <div>
      <div className="page-header">
        <div>
          <h1>Account &amp; Session Security</h1>
          <p>Manage Argon2id password credentials, active sessions, and workspace details.</p>
        </div>
        <button
          type="button"
          className="btn btn-danger"
          onClick={async () => {
            await logout();
            navigate("/login");
          }}
        >
          Log Out Everywhere
        </button>
      </div>

      {msg && <div className="alert alert-success">{msg}</div>}
      {err && <div className="alert alert-error" role="alert">{err}</div>}

      <div className="grid-2" style={{ marginBottom: 18 }}>
        <div className="card">
          <h2 style={{ marginTop: 0, fontSize: 16 }}>Workspace Profile</h2>
          <dl style={{ display: "grid", gridTemplateColumns: "140px 1fr", gap: "8px 12px", margin: 0 }}>
            <dt style={{ color: "#64748b" }}>Analyst</dt>
            <dd style={{ margin: 0, fontWeight: 600 }}>{user?.full_name}</dd>
            <dt style={{ color: "#64748b" }}>Email</dt>
            <dd style={{ margin: 0 }}>{user?.email}</dd>
            <dt style={{ color: "#64748b" }}>Workspace</dt>
            <dd style={{ margin: 0 }}>{user?.workspace_name}</dd>
            <dt style={{ color: "#64748b" }}>Workspace ID</dt>
            <dd style={{ margin: 0 }} className="mono">{user?.workspace_id}</dd>
            <dt style={{ color: "#64748b" }}>Business Timezone</dt>
            <dd style={{ margin: 0 }}>{user?.timezone} (INR / Paise Exact)</dd>
          </dl>
        </div>

        <div className="card">
          <h2 style={{ marginTop: 0, fontSize: 16 }}>Change Password</h2>
          <form onSubmit={handlePasswordChange}>
            <div className="form-group">
              <label htmlFor="cp-current">Current Password</label>
              <input
                id="cp-current"
                type="password"
                className="input"
                required
                value={currentPassword}
                onChange={(e) => setCurrentPassword(e.target.value)}
              />
            </div>
            <div className="form-group">
              <label htmlFor="cp-new">New Password</label>
              <input
                id="cp-new"
                type="password"
                className="input"
                required
                minLength={10}
                maxLength={128}
                value={newPassword}
                onChange={(e) => setNewPassword(e.target.value)}
              />
            </div>
            <button type="submit" className="btn btn-primary">
              Update Password &amp; Rotate Sessions
            </button>
          </form>
        </div>
      </div>

      <div className="card">
        <h2 style={{ marginTop: 0, fontSize: 16 }}>Active Server-Side Sessions</h2>
        <div className="table-wrap">
          <table>
            <thead>
              <tr>
                <th>Session ID</th>
                <th>Client</th>
                <th>IP</th>
                <th>Last Seen</th>
                <th>Expires</th>
                <th className="text-right">Action</th>
              </tr>
            </thead>
            <tbody>
              {sessions.map((s) => (
                <tr key={s.id}>
                  <td className="mono">
                    {s.id.slice(0, 8)}…{" "}
                    {s.is_current && <span className="badge badge-info">CURRENT</span>}
                  </td>
                  <td style={{ maxWidth: 280, overflow: "hidden", textOverflow: "ellipsis" }}>
                    {s.user_agent || "Browser / API Client"}
                  </td>
                  <td className="mono">{s.ip_address || "—"}</td>
                  <td className="tabular">{new Date(s.last_seen_at).toLocaleString()}</td>
                  <td className="tabular">{new Date(s.expires_at).toLocaleString()}</td>
                  <td className="text-right">
                    <button
                      type="button"
                      className="btn btn-secondary btn-sm"
                      onClick={() => handleRevoke(s.id, s.is_current)}
                    >
                      Revoke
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
