"use client";

import React, { useEffect, useState } from "react";
import Link from "next/link";
import { Download, ExternalLink } from "lucide-react";
import { useAuth } from "@/components/AuthContext";
import { AuthGateCard } from "@/components/AppShell";
import { apiRequest, downloadWithAuth } from "@/lib/api";

export default function ReportsPage() {
  const { user, loading } = useAuth();
  const [reports, setReports] = useState<any[]>([]);
  const [selected, setSelected] = useState<any>(null);

  useEffect(() => {
    if (!user || user.role === "developer") return;
    apiRequest("/api/v1/reports").then((res) => setReports(res.reports || [])).catch(() => {});
  }, [user]);

  if (loading) return <div className="card">Loading...</div>;
  if (!user || user.role === "developer") {
    return (
      <AuthGateCard
        requiredRole="researcher"
        title="Sign in to View Reports"
        subtitle="Access 16-section reproducible scientific reports and export PDF/HTML archives."
      />
    );
  }

  return (
    <div className="stack-md">
      <div>
        <h1 className="page-title">Scientific Comparison Reports</h1>
        <p className="page-subtitle">
          Traceable 16-section reports separating observations, statistics, database annotations, literature, and AI hypotheses.
        </p>
      </div>

      <div className="card">
        <div className="table-wrap">
          <table className="data-table">
            <thead>
              <tr>
                <th>Report Title</th>
                <th>Version</th>
                <th>Reproducibility Hash</th>
                <th>Created</th>
                <th>Actions</th>
              </tr>
            </thead>
            <tbody>
              {reports.map((r) => (
                <tr key={r.id}>
                  <td><strong>{r.title}</strong></td>
                  <td className="mono">v{r.version}</td>
                  <td className="mono">{r.reproducibility_hash?.slice(0, 16)}…</td>
                  <td className="mono" style={{ fontSize: 12 }}>{r.created_at?.slice(0, 19)}</td>
                  <td className="row">
                    <button
                      type="button"
                      className="btn btn-secondary btn-sm"
                      onClick={async () => {
                        const full = await apiRequest(`/api/v1/comparisons/${r.comparison_id}/report`);
                        setSelected(full);
                      }}
                    >
                      Inspect JSON
                    </button>
                    <button
                      type="button"
                      className="btn btn-primary btn-sm"
                      onClick={() => downloadWithAuth(`/api/v1/comparisons/${r.comparison_id}/report/pdf`, `UCCA_Report_v${r.version}.pdf`)}
                    >
                      <Download size={13} /> PDF
                    </button>
                    <Link href={`/comparisons/${r.comparison_id}`} className="btn btn-secondary btn-sm">
                      <ExternalLink size={13} /> Workspace
                    </Link>
                  </td>
                </tr>
              ))}
              {reports.length === 0 && (
                <tr>
                  <td colSpan={5} style={{ color: "var(--ink-muted)" }}>No reports generated yet.</td>
                </tr>
              )}
            </tbody>
          </table>
        </div>
      </div>

      {selected?.report && (
        <div className="card stack-sm">
          <h3 className="card-title">{selected.title} — All 16 Sections</h3>
          <div className="diff-block" style={{ maxHeight: 460 }}>
            {JSON.stringify(selected.report, null, 2)}
          </div>
        </div>
      )}
    </div>
  );
}
