"use client";

import React, { useState } from "react";
import { useRouter } from "next/navigation";
import { ArrowRight } from "lucide-react";
import { useAuth } from "@/components/AuthContext";
import { AuthGateCard } from "@/components/AppShell";
import { apiRequest } from "@/lib/api";

export default function NewComparisonPage() {
  const router = useRouter();
  const { user, loading } = useAuth();
  const [title, setTitle] = useState("Fibroblast vs Activated Myofibroblast Transcriptomic Comparison");
  const [objective, setObjective] = useState(
    "Compare quiescent fibroblasts against activated myofibroblasts to identify statistically robust differential gene expression, metabolic reprogramming, ECM pathway enrichment, and single-sample outlier artifacts."
  );
  const [selectionMode, setSelectionMode] = useState("hybrid");
  const [execEnv, setExecEnv] = useState("user_local");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);

  if (loading) return <div className="card">Loading...</div>;
  if (!user || user.role === "developer") {
    return (
      <AuthGateCard
        requiredRole="researcher"
        title="Sign in as Researcher"
        subtitle="Create a new scientific cell comparison task."
      />
    );
  }

  const handleCreate = async (e: React.FormEvent) => {
    e.preventDefault();
    setError(null);
    setBusy(true);
    try {
      const comp = await apiRequest("/api/v1/comparisons", {
        method: "POST",
        body: JSON.stringify({
          title,
          research_objective: objective,
          selection_mode: selectionMode,
          execution_env: execEnv,
        }),
      });
      router.push(`/comparisons/${comp.id}`);
    } catch (err: any) {
      setError(err.message);
    } finally {
      setBusy(false);
    }
  };

  return (
    <div style={{ maxWidth: 780, margin: "0 auto" }} className="stack-md">
      <div>
        <h1 className="page-title">Step 1 — Define Research Objective</h1>
        <p className="page-subtitle">
          State your biological research question in plain language. UCCA will dynamically determine data standardization, target identification, comparability, and appropriate bioinformatics skills.
        </p>
      </div>

      {error && <div className="alert alert-err">{error}</div>}

      <form onSubmit={handleCreate} className="card stack-md">
        <div className="field">
          <label htmlFor="comp-title">Comparison Title</label>
          <input
            id="comp-title"
            className="input"
            value={title}
            onChange={(e) => setTitle(e.target.value)}
            required
          />
        </div>
        <div className="field">
          <label htmlFor="comp-objective">Scientific Research Objective</label>
          <textarea
            id="comp-objective"
            className="textarea"
            rows={4}
            value={objective}
            onChange={(e) => setObjective(e.target.value)}
            required
          />
        </div>
        <div className="grid-2">
          <div className="field">
            <label htmlFor="comp-mode">Cell / Target Selection Mode</label>
            <select
              id="comp-mode"
              className="select"
              value={selectionMode}
              onChange={(e) => setSelectionMode(e.target.value)}
            >
              <option value="hybrid">Hybrid (User labels + Computational Verification)</option>
              <option value="automatic">Automatic (Scanpy Clustering &amp; Marker Ontology)</option>
              <option value="manual">Manual Target Specification</option>
            </select>
          </div>
          <div className="field">
            <label htmlFor="comp-env">Preferred Processing Environment</label>
            <select
              id="comp-env"
              className="select"
              value={execEnv}
              onChange={(e) => setExecEnv(e.target.value)}
            >
              <option value="user_local">User-Side Local CPU (Zero External Egress)</option>
              <option value="institution_server">Institution Server Adapter (Pending Config)</option>
              <option value="private_cloud">Private Cloud GPU Adapter (Pending Config)</option>
            </select>
          </div>
        </div>
        <div className="row-between">
          <span style={{ fontSize: 12.5, color: "var(--ink-muted)" }}>
            Checkpoints CP-1 through CP-4 will pause for confirmation without restarting the pipeline.
          </span>
          <button id="btn-create-comparison" type="submit" className="btn btn-primary" disabled={busy}>
            {busy ? "Creating..." : "Create & Continue to Data Input"} <ArrowRight size={15} />
          </button>
        </div>
      </form>
    </div>
  );
}
