"use client";

import React, { useEffect, useState } from "react";
import Link from "next/link";
import { ArrowRight, Cpu, Database, FileBarChart2, FlaskConical, PlusCircle } from "lucide-react";
import { useAuth } from "@/components/AuthContext";
import { AuthGateCard } from "@/components/AppShell";
import { apiRequest } from "@/lib/api";

export default function DashboardPage() {
  const { user, loading } = useAuth();
  const [comparisons, setComparisons] = useState<any[]>([]);
  const [datasets, setDatasets] = useState<any[]>([]);
  const [reports, setReports] = useState<any[]>([]);
  const [compute, setCompute] = useState<any[]>([]);
  const [err, setErr] = useState<string | null>(null);

  useEffect(() => {
    if (!user || user.role === "developer") return;
    Promise.all([
      apiRequest("/api/v1/comparisons"),
      apiRequest("/api/v1/datasets"),
      apiRequest("/api/v1/reports"),
      apiRequest("/api/v1/system/compute"),
    ])
      .then(([c, d, r, comp]) => {
        setComparisons(c.comparisons || []);
        setDatasets(d.datasets || []);
        setReports(r.reports || []);
        setCompute(comp.providers || []);
      })
      .catch((e: any) => setErr(e.message));
  }, [user]);

  if (loading) return <div className="card">Loading UCCA workspace...</div>;
  if (!user || user.role === "developer") {
    return (
      <AuthGateCard
        requiredRole="researcher"
        title="Sign in to Researcher Workspace"
        subtitle={
          user?.role === "developer"
            ? "You are currently signed in with a Developer account (Metadata-Only). Sign in as a Researcher to run biological comparisons, or switch to the Developer Console."
            : "Authenticate to upload biological datasets, review scientific checkpoints, and generate reproducible comparison reports."
        }
      />
    );
  }

  return (
    <div className="stack-md">
      <div className="page-header">
        <div>
          <h1 className="page-title">Researcher Dashboard</h1>
          <p className="page-subtitle">
            Dynamic multi-modal cell comparison with traceable evidence tiers, human-in-the-loop checkpoints, and privacy-gated compute routing.
          </p>
        </div>
        <Link href="/comparisons/new" className="btn btn-primary" id="btn-new-comparison">
          <PlusCircle size={16} /> New Cell Comparison
        </Link>
      </div>

      {err && <div className="alert alert-err">{err}</div>}

      {/* KPI Cards */}
      <div className="grid-4">
        <div className="card">
          <div className="kpi-label">Comparison Tasks</div>
          <div className="kpi-value">{comparisons.length}</div>
          <div className="kpi-note">
            {comparisons.filter((c) => c.status === "COMPLETED").length} completed ·{" "}
            {comparisons.filter((c) => c.status === "NEEDS_USER_INPUT").length} awaiting checkpoint
          </div>
        </div>
        <div className="card">
          <div className="kpi-label">Standardized Datasets</div>
          <div className="kpi-value">{datasets.length}</div>
          <div className="kpi-note">Immutable raw files preserved separately</div>
        </div>
        <div className="card">
          <div className="kpi-label">Generated Reports</div>
          <div className="kpi-value">{reports.length}</div>
          <div className="kpi-note">16-section Web, HTML &amp; PDF exports</div>
        </div>
        <div className="card">
          <div className="kpi-label">Active Compute Tier</div>
          <div className="kpi-value">
            {compute.find((p) => p.status === "active")?.cpu_cores ?? "—"} <span style={{ fontSize: 15 }}>vCPU</span>
          </div>
          <div className="kpi-note">Local CPU active · Cloud GPU pending config</div>
        </div>
      </div>

      {/* Main Content Split */}
      <div className="grid-2">
        <div className="card stack-sm">
          <div className="row-between">
            <h3 className="card-title" style={{ margin: 0 }}>
              <span className="row"><FlaskConical size={16} /> Recent Comparison Tasks</span>
            </h3>
            <Link href="/comparisons/new" className="btn btn-secondary btn-sm">Start New</Link>
          </div>
          {comparisons.length === 0 ? (
            <p className="page-subtitle">
              No comparison tasks yet. Click &quot;New Cell Comparison&quot; to upload data or run a built-in Bulk/scRNA-seq benchmark.
            </p>
          ) : (
            <div className="table-wrap">
              <table className="data-table">
                <thead>
                  <tr>
                    <th>Title</th>
                    <th>Status</th>
                    <th>Checkpoint</th>
                    <th></th>
                  </tr>
                </thead>
                <tbody>
                  {comparisons.slice(0, 8).map((c) => (
                    <tr key={c.id}>
                      <td>
                        <strong>{c.title}</strong>
                        <div style={{ fontSize: 12, color: "var(--ink-muted)" }}>{c.research_objective.slice(0, 72)}</div>
                      </td>
                      <td>
                        <span className={`badge ${c.status === "COMPLETED" ? "badge-ok" : c.status === "NEEDS_USER_INPUT" ? "badge-warn" : "badge-info"}`}>
                          {c.status}
                        </span>
                      </td>
                      <td className="mono" style={{ fontSize: 12 }}>{c.current_checkpoint || "—"}</td>
                      <td>
                        <Link href={`/comparisons/${c.id}`} className="btn btn-secondary btn-sm">
                          Open <ArrowRight size={13} />
                        </Link>
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          )}
        </div>

        <div className="stack-md">
          <div className="card stack-sm">
            <h3 className="card-title">
              <span className="row"><Cpu size={16} /> Available Compute Providers</span>
            </h3>
            <div className="table-wrap">
              <table className="data-table">
                <thead>
                  <tr>
                    <th>Provider</th>
                    <th>Env Tier</th>
                    <th>Status</th>
                    <th>Capacity</th>
                  </tr>
                </thead>
                <tbody>
                  {compute.map((p) => (
                    <tr key={p.provider_name}>
                      <td className="mono" style={{ fontSize: 12 }}><strong>{p.provider_name.replace("Provider", "")}</strong></td>
                      <td className="mono" style={{ fontSize: 12 }}>{p.env_type}</td>
                      <td>
                        <span className={`badge ${p.status === "active" ? "badge-ok" : "badge-neutral"}`}>
                          {p.status === "pending_configuration" ? "pending" : p.status}
                        </span>
                      </td>
                      <td className="mono" style={{ fontSize: 11.5 }}>
                        {p.status === "active"
                          ? `${p.cpu_cores} vCPU · ${Math.round(p.available_ram_mb / 1024)} GB`
                          : p.budget_limit_usd
                          ? `USD ${p.budget_limit_usd} cap`
                          : "Adapter ready"}
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          </div>

          <div className="card stack-sm">
            <div className="row-between">
              <h3 className="card-title" style={{ margin: 0 }}>
                <span className="row"><FileBarChart2 size={16} /> Recent Reports</span>
              </h3>
              <Link href="/reports" className="btn btn-secondary btn-sm">All Reports</Link>
            </div>
            {reports.length === 0 ? (
              <p className="page-subtitle">Completed comparisons automatically generate 16-section reproducible reports.</p>
            ) : (
              reports.slice(0, 4).map((r) => (
                <div key={r.id} className="row-between" style={{ padding: "6px 0", borderBottom: "1px solid var(--border-hairline)" }}>
                  <div>
                    <div style={{ fontSize: 13.5, fontWeight: 600 }}>{r.title}</div>
                    <div className="mono" style={{ fontSize: 11.5, color: "var(--ink-muted)" }}>
                      Repro Hash: {r.reproducibility_hash?.slice(0, 14)}…
                    </div>
                  </div>
                  <Link href={`/comparisons/${r.comparison_id}`} className="btn btn-secondary btn-sm">View</Link>
                </div>
              ))
            )}
          </div>
        </div>
      </div>
    </div>
  );
}
