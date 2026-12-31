"use client";

import React, { useEffect, useState } from "react";
import { Download } from "lucide-react";
import { useAuth } from "@/components/AuthContext";
import { AuthGateCard } from "@/components/AppShell";
import { apiRequest, downloadWithAuth } from "@/lib/api";

export default function DatasetsPage() {
  const { user, loading } = useAuth();
  const [datasets, setDatasets] = useState<any[]>([]);
  const [err, setErr] = useState<string | null>(null);

  useEffect(() => {
    if (!user || user.role === "developer") return;
    apiRequest("/api/v1/datasets")
      .then((res) => setDatasets(res.datasets || []))
      .catch((e: any) => setErr(e.message));
  }, [user]);

  if (loading) return <div className="card">Loading...</div>;
  if (!user || user.role === "developer") {
    return (
      <AuthGateCard
        requiredRole="researcher"
        title="Sign in to Manage Datasets"
        subtitle="Datasets are isolated by owner and blocked from Developer Monitoring accounts."
      />
    );
  }

  return (
    <div className="stack-md">
      <div>
        <h1 className="page-title">Biological Datasets</h1>
        <p className="page-subtitle">
          Every raw file is stored immutably in decoupled object storage with SHA-256 verification; standardized Parquet/H5AD artifacts are tracked separately.
        </p>
      </div>
      {err && <div className="alert alert-err">{err}</div>}
      <div className="card">
        <div className="table-wrap">
          <table className="data-table">
            <thead>
              <tr>
                <th>Filename</th>
                <th>Format</th>
                <th>Modality</th>
                <th>Species</th>
                <th>Scale</th>
                <th>Sensitivity</th>
                <th>QC</th>
                <th>SHA-256</th>
                <th>Raw Source</th>
              </tr>
            </thead>
            <tbody>
              {datasets.map((d) => (
                <tr key={d.id}>
                  <td><strong>{d.original_filename}</strong></td>
                  <td className="mono">{d.file_format}</td>
                  <td className="mono">{d.modality}</td>
                  <td>{d.species || "Unspecified"}</td>
                  <td className="mono" style={{ fontSize: 12 }}>{d.normalization_state || "—"}</td>
                  <td><span className="badge badge-info">{d.sensitivity}</span></td>
                  <td><span className={`badge ${d.qc_status === "PASSED" ? "badge-ok" : d.qc_status === "FAILED" ? "badge-err" : "badge-warn"}`}>{d.qc_status}</span></td>
                  <td className="mono">{(d.sha256_digest || "").slice(0, 12)}…</td>
                  <td>
                    <button
                      type="button"
                      className="btn btn-secondary btn-sm"
                      onClick={() => downloadWithAuth(`/api/v1/datasets/${d.id}/download`, d.original_filename)}
                    >
                      <Download size={13} /> Download
                    </button>
                  </td>
                </tr>
              ))}
              {datasets.length === 0 && (
                <tr>
                  <td colSpan={9} style={{ color: "var(--ink-muted)" }}>No datasets uploaded yet.</td>
                </tr>
              )}
            </tbody>
          </table>
        </div>
      </div>
    </div>
  );
}
