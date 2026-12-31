"use client";

import React, { useState } from "react";
import Link from "next/link";
import { usePathname } from "next/navigation";
import {
  Activity,
  Database,
  FileBarChart2,
  FlaskConical,
  LayoutDashboard,
  LogOut,
  PlusCircle,
  ShieldCheck,
  TerminalSquare,
} from "lucide-react";
import { useAuth } from "@/components/AuthContext";

export function AuthGateCard({
  requiredRole,
  title,
  subtitle,
}: {
  requiredRole: "researcher" | "developer";
  title: string;
  subtitle: string;
}) {
  const { login, register } = useAuth();
  const [mode, setMode] = useState<"login" | "register">("login");
  const [email, setEmail] = useState(
    requiredRole === "developer" ? "developer@ucca.local" : "researcher@ucca.local"
  );
  const [password, setPassword] = useState(
    requiredRole === "developer" ? "DeveloperPass123!" : "ResearcherPass123!"
  );
  const [fullName, setFullName] = useState("");
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);

  const handleSubmit = async (e: React.FormEvent) => {
    e.preventDefault();
    setError(null);
    setBusy(true);
    try {
      if (mode === "login") {
        await login(email, password);
      } else {
        await register(email, fullName || "UCCA Member", password, requiredRole);
      }
    } catch (err: any) {
      setError(err.message || "Authentication failed");
    } finally {
      setBusy(false);
    }
  };

  return (
    <div style={{ maxWidth: 460, margin: "44px auto" }} className="card stack-md">
      <div>
        <div className="row" style={{ marginBottom: 6 }}>
          <span className={`badge ${requiredRole === "developer" ? "badge-warn" : "badge-info"}`}>
            {requiredRole === "developer" ? "DEVELOPER RBAC BOUNDARY" : "RESEARCHER WORKSPACE"}
          </span>
        </div>
        <h2 style={{ margin: 0, fontSize: 21 }}>{title}</h2>
        <p className="page-subtitle">{subtitle}</p>
      </div>

      {error && <div className="alert alert-err">{error}</div>}

      <form onSubmit={handleSubmit} className="stack-sm">
        {mode === "register" && (
          <div className="field">
            <label htmlFor="auth-name">Full Name</label>
            <input
              id="auth-name"
              className="input"
              value={fullName}
              onChange={(e) => setFullName(e.target.value)}
              placeholder="Dr. Jane Smith"
              required
            />
          </div>
        )}
        <div className="field">
          <label htmlFor="auth-email">Email</label>
          <input
            id="auth-email"
            type="email"
            className="input"
            value={email}
            onChange={(e) => setEmail(e.target.value)}
            required
          />
        </div>
        <div className="field">
          <label htmlFor="auth-password">Password</label>
          <input
            id="auth-password"
            type="password"
            className="input"
            value={password}
            onChange={(e) => setPassword(e.target.value)}
            required
          />
        </div>
        <button id="auth-submit-btn" type="submit" className="btn btn-primary" disabled={busy}>
          {busy ? "Authenticating..." : mode === "login" ? "Sign In" : "Create Account"}
        </button>
      </form>

      <div className="row-between" style={{ fontSize: 12.5, color: "var(--ink-muted)" }}>
        <button
          type="button"
          className="btn btn-secondary btn-sm"
          onClick={() => setMode(mode === "login" ? "register" : "login")}
        >
          {mode === "login" ? "Register new account" : "Back to Sign In"}
        </button>
        <span className="mono">
          Dev Seed: {requiredRole === "developer" ? "developer@ucca.local" : "researcher@ucca.local"}
        </span>
      </div>
    </div>
  );
}

export function AppShell({ children }: { children: React.ReactNode }) {
  const pathname = usePathname();
  const { user, logout } = useAuth();

  const navItems = [
    { href: "/", label: "Dashboard", icon: LayoutDashboard },
    { href: "/comparisons/new", label: "New Comparison", icon: PlusCircle },
    { href: "/datasets", label: "Datasets", icon: Database },
    { href: "/reports", label: "Reports", icon: FileBarChart2 },
    { href: "/privacy", label: "Privacy Settings", icon: ShieldCheck },
  ];

  return (
    <div>
      <header className="topbar">
        <div className="topbar-inner">
          <Link href="/" className="brand" style={{ whiteSpace: "nowrap" }}>
            <span className="brand-mark">UC</span>
            <span>UCCA</span>
          </Link>

          <nav className="nav-links" aria-label="Primary">
            {navItems.map((item) => {
              const Icon = item.icon;
              const active =
                item.href === "/"
                  ? pathname === "/"
                  : pathname.startsWith(item.href);
              return (
                <Link
                  key={item.href}
                  href={item.href}
                  className={`nav-link ${active ? "active" : ""}`}
                >
                  <Icon size={15} />
                  {item.label}
                </Link>
              );
            })}
            <Link
              href="/developer"
              className={`nav-link dev-link ${pathname.startsWith("/developer") ? "active" : ""}`}
            >
              <TerminalSquare size={15} />
              Developer Console
            </Link>
          </nav>

          <div className="row" style={{ flexWrap: "nowrap" }}>
            {user ? (
              <>
                <span className={`badge ${user.role === "developer" ? "badge-warn" : "badge-ok"}`}>
                  <Activity size={12} />
                  {user.role.toUpperCase()}
                </span>
                <span style={{ fontSize: 12, color: "var(--ink-secondary)", whiteSpace: "nowrap" }}>{user.email}</span>
                <button type="button" className="btn btn-secondary btn-sm" style={{ whiteSpace: "nowrap" }} onClick={logout} title="Sign out">
                  <LogOut size={14} />
                  Sign out
                </button>
              </>
            ) : (
              <span className="badge badge-neutral">
                <FlaskConical size={12} />
                Not Signed In
              </span>
            )}
          </div>
        </div>
      </header>
      <main className="page-container">{children}</main>
    </div>
  );
}
