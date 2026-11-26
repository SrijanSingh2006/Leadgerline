import React, { useState } from "react";
import { NavLink, Outlet, useNavigate } from "react-router-dom";
import {
  AlertTriangle,
  FileSpreadsheet,
  GitCompare,
  History,
  LayoutDashboard,
  LogOut,
  Menu,
  Settings,
  Sliders,
  Upload,
} from "lucide-react";
import { useAuth } from "../context/AuthContext";

export const Layout: React.FC = () => {
  const { user, logout } = useAuth();
  const navigate = useNavigate();
  const [mobileOpen, setMobileOpen] = useState(false);

  const handleLogout = async () => {
    await logout();
    navigate("/login");
  };

  const navItems = [
    { to: "/", label: "Overview", icon: LayoutDashboard },
    { to: "/imports", label: "Data Imports", icon: Upload },
    { to: "/reconciliation", label: "Payments & Settlements", icon: GitCompare },
    { to: "/exceptions", label: "Exception Queue", icon: AlertTriangle },
    { to: "/rules", label: "Rules & Replay", icon: Sliders },
    { to: "/runs", label: "Runs & Automation", icon: History },
    { to: "/reports", label: "Reports & Excel", icon: FileSpreadsheet },
    { to: "/settings", label: "Account Settings", icon: Settings },
  ];

  return (
    <div className="app-layout">
      <aside className={`sidebar ${mobileOpen ? "open" : ""}`} aria-label="Main navigation">
        <div className="sidebar-header">
          <div style={{ display: "flex", alignItems: "center", gap: 10 }}>
            <div className="brand-mark">L</div>
            <div>
              <div className="sidebar-title">Ledgerline</div>
              <div className="sidebar-sub">3-Way Reconciliation</div>
            </div>
          </div>
        </div>
        <nav className="sidebar-nav">
          {navItems.map((item) => {
            const Icon = item.icon;
            return (
              <NavLink
                key={item.to}
                to={item.to}
                end={item.to === "/"}
                onClick={() => setMobileOpen(false)}
                className={({ isActive }) => `nav-link ${isActive ? "active" : ""}`}
              >
                <Icon size={17} />
                <span>{item.label}</span>
              </NavLink>
            );
          })}
        </nav>
        <div className="sidebar-footer">
          <div style={{ color: "#e2e8f0", fontWeight: 600 }}>{user?.full_name}</div>
          <div style={{ color: "#94a3b8", marginBottom: 8, wordBreak: "break-all" }}>
            {user?.workspace_name}
          </div>
          <button
            type="button"
            className="btn btn-secondary btn-sm"
            style={{ width: "100%" }}
            onClick={handleLogout}
          >
            <LogOut size={14} />
            Log out
          </button>
        </div>
      </aside>

      <div className="main-area">
        <header className="topbar">
          <div style={{ display: "flex", alignItems: "center", gap: 10 }}>
            <button
              type="button"
              className="btn btn-secondary btn-sm mobile-menu-btn"
              onClick={() => setMobileOpen((prev) => !prev)}
              aria-label="Toggle navigation menu"
            >
              <Menu size={16} />
            </button>
            <span className="synthetic-pill">
              Synthetic Portfolio Data • INR • Asia/Kolkata
            </span>
          </div>
          <div style={{ fontSize: 12, color: "#475569" }}>
            Signed in as <strong>{user?.email}</strong> ({user?.workspace_role})
          </div>
        </header>

        <main className="page-content">
          <Outlet />
        </main>
      </div>
    </div>
  );
};
