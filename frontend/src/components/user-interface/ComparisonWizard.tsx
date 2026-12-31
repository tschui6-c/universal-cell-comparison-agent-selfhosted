"use client";

import React, { useCallback, useEffect, useState } from "react";
import {
  AlertTriangle,
  CheckCircle2,
  Database,
  Download,
  FileUp,
  Globe,
  MessageSquarePlus,
  Play,
  RefreshCw,
  ShieldAlert,
  Sparkles,
} from "lucide-react";
import { apiRequest, downloadWithAuth } from "@/lib/api";
import {
  EmbeddingScatterPlot,
  MorphologyComparisonPlot,
  PathwayEnrichmentChart,
  SpatialTissuePlot,
  VolcanoPlot,
} from "@/components/report-viewer/ScientificPlots";

const STEPS = [
  { id: 1, title: "Objective" },
  { id: 2, title: "Data Input" },
  { id: 3, title: "Verify & CP-1" },
  { id: 4, title: "Cell ID & CP-2" },
  { id: 5, title: "Plan & CP-3" },
  { id: 6, title: "Execution" },
  { id: 7, title: "Results & CP-4" },
];

const ENTITY_LEVELS = [
  "individual_cell",
  "cell_type",
  "cell_population",
  "cell_cluster",
  "cell_line",
  "cell_state",
  "experimental_group",
];

function badgeForStatus(status: string): string {
  const s = (status || "").toUpperCase();
  if (["COMPLETED", "PASSED", "AVAILABLE", "DIRECTLY_COMPARABLE", "SELECTED", "APPROVED", "CONFIRMED", "SUCCESS"].includes(s)) return "badge-ok";
  if (["NEEDS_USER_INPUT", "WARNING", "COMPARABLE_WITH_ADJUSTMENT", "LIMITED_COMPARABILITY", "OPTIONAL", "AWAITING_REVIEW", "PARTIALLY_COMPLETED"].includes(s)) return "badge-warn";
  if (["FAILED", "NOT_COMPARABLE", "BLOCKED", "INVALID", "REJECTED", "CANCELLED"].includes(s)) return "badge-err";
  return "badge-neutral";
}

export function ComparisonWizard({ comparisonId }: { comparisonId: string }) {
  const [step, setStep] = useState<number>(2);
  const [statusData, setStatusData] = useState<any>(null);
  const [optReport, setOptReport] = useState<any>(null);
  const [candidates, setCandidates] = useState<any[]>([]);
  const [candidateDecisions, setCandidateDecisions] = useState<Record<string, any>>({});
  const [planData, setPlanData] = useState<any>(null);
  const [skillEdits, setSkillEdits] = useState<Record<string, boolean>>({});
  const [resultsData, setResultsData] = useState<any>(null);
  const [reportData, setReportData] = useState<any>(null);

  // Ingestion form states
  const [uploadFile, setUploadFile] = useState<File | null>(null);
  const [uploadSensitivity, setUploadSensitivity] = useState("INTERNAL");
  const [uploadSpecies, setUploadSpecies] = useState("Homo sapiens");
  const [uploadProtocol, setUploadProtocol] = useState("Bulk RNA-seq");
  const [urlInput, setUrlInput] = useState("");
  const [connectorId, setConnectorId] = useState("ncbi_geo");
  const [connectorQuery, setConnectorQuery] = useState("GSE157994");
  const [connectorRes, setConnectorRes] = useState<any>(null);

  // CP-1 & CP-2 & CP-4 states
  const [cp1Overrides, setCp1Overrides] = useState<Record<string, Record<string, string>>>({});
  const [cp1Comment, setCp1Comment] = useState("");
  const [selectionMode, setSelectionMode] = useState("hybrid");
  const [manualLabelA, setManualLabelA] = useState("");
  const [manualLabelB, setManualLabelB] = useState("");
  const [fbRating, setFbRating] = useState(5);
  const [fbCategory, setFbCategory] = useState("none");
  const [fbSkill, setFbSkill] = useState("gene_expression");
  const [fbComment, setFbComment] = useState("");

  const [busy, setBusy] = useState<string | null>(null);
  const [message, setMessage] = useState<{ type: "ok" | "err" | "info"; text: string } | null>(null);

  const refreshAll = useCallback(async () => {
    try {
      const st = await apiRequest(`/api/v1/comparisons/${comparisonId}/status`);
      setStatusData(st);

      const opt = await apiRequest(`/api/v1/comparisons/${comparisonId}/optimization-report`).catch(() => null);
      if (opt) setOptReport(opt);

      const cand = await apiRequest(`/api/v1/comparisons/${comparisonId}/candidates`).catch(() => null);
      if (cand?.candidates) {
        setCandidates(cand.candidates);
        setCandidateDecisions((prev) => {
          const next = { ...prev };
          for (const c of cand.candidates) {
            if (!next[c.id]) {
              next[c.id] = {
                candidate_id: c.id,
                action: "confirm",
                selected_label: c.proposed_label,
                entity_level: c.entity_level,
                rationale: "",
              };
            }
          }
          return next;
        });
      }

      const pl = await apiRequest(`/api/v1/comparisons/${comparisonId}/plan`).catch(() => null);
      if (pl) {
        setPlanData(pl);
        const toggles: Record<string, boolean> = {};
        for (const a of pl.assignments || []) toggles[a.skill_name] = Boolean(a.user_enabled);
        setSkillEdits(toggles);
      }

      const res = await apiRequest(`/api/v1/comparisons/${comparisonId}/results`).catch(() => null);
      if (res?.results?.length) setResultsData(res);

      const rpt = await apiRequest(`/api/v1/comparisons/${comparisonId}/report`).catch(() => null);
      if (rpt) setReportData(rpt);
    } catch (err: any) {
      setMessage({ type: "err", text: err.message });
    }
  }, [comparisonId]);

  useEffect(() => {
    refreshAll();
  }, [refreshAll]);

  const runAction = async (label: string, fn: () => Promise<void>) => {
    setBusy(label);
    setMessage(null);
    try {
      await fn();
      await refreshAll();
    } catch (err: any) {
      setMessage({ type: "err", text: err.message || "Operation failed" });
    } finally {
      setBusy(null);
    }
  };

  if (!statusData) {
    return <div className="card">Loading comparison workspace...</div>;
  }

  const comp = statusData.comparison;
  const datasets: any[] = statusData.datasets || [];
  const checkpoints: any[] = statusData.checkpoints || [];
  const jobs: any[] = statusData.jobs || [];

  return (
    <div className="stack-md">
      {/* Header */}
      <div className="page-header" style={{ marginBottom: 4 }}>
        <div>
          <div className="row" style={{ marginBottom: 6 }}>
            <span className={`badge ${badgeForStatus(comp.status)}`}>{comp.status}</span>
            {comp.current_checkpoint && (
              <span className="badge badge-warn">CHECKPOINT: {comp.current_checkpoint}</span>
            )}
            <span className="badge badge-neutral">ENV: {comp.execution_env}</span>
            <span className="badge badge-neutral">CFG: v{comp.config_version}</span>
          </div>
          <h1 className="page-title">{comp.title}</h1>
          <p className="page-subtitle">{comp.research_objective}</p>
        </div>
        <button className="btn btn-secondary btn-sm" onClick={refreshAll} disabled={Boolean(busy)}>
          <RefreshCw size={14} /> Refresh State
        </button>
      </div>

      {/* 7-Step Stepper */}
      <div className="stepper">
        {STEPS.map((s) => (
          <button
            key={s.id}
            type="button"
            className={`step-pill ${step === s.id ? "active" : ""}`}
            onClick={() => setStep(s.id)}
          >
            <div className="step-num">STEP {s.id}</div>
            <div className="step-name">{s.title}</div>
          </button>
        ))}
      </div>

      {message && (
        <div className={`alert ${message.type === "err" ? "alert-err" : message.type === "ok" ? "alert-ok" : "alert-info"}`}>
          {message.text}
        </div>
      )}

      {/* STEP 1: Research Objective & Checkpoint Timeline */}
      {step === 1 && (
        <div className="grid-2">
          <div className="card stack-sm">
            <h3 className="card-title">Research Objective & Provenance</h3>
            <p style={{ margin: 0 }}>{comp.research_objective}</p>
            <div className="mono" style={{ fontSize: 12, color: "var(--ink-muted)" }}>
              Comparison ID: {comp.id}
              <br />
              Anonymized Task ID (Track B): {comp.anonymous_task_id}
            </div>
            <button className="btn btn-primary" onClick={() => setStep(2)}>
              Proceed to Data Input →
            </button>
          </div>
          <div className="card stack-sm">
            <h3 className="card-title">Checkpoint Audit History</h3>
            {checkpoints.length === 0 ? (
              <p className="page-subtitle">No checkpoints triggered yet. Attach data and run Data Optimization to trigger CP-1.</p>
            ) : (
              checkpoints.map((cp) => (
                <div key={cp.id} className="row-between" style={{ padding: "8px 0", borderBottom: "1px solid var(--border-hairline)" }}>
                  <div>
                    <div className="mono" style={{ fontSize: 12.5, fontWeight: 600 }}>{cp.checkpoint_type}</div>
                    <div style={{ fontSize: 12.5, color: "var(--ink-muted)" }}>{cp.summary_for_user}</div>
                  </div>
                  <div className="row">
                    {cp.was_overridden && <span className="badge badge-warn">OVERRIDDEN</span>}
                    <span className={`badge ${badgeForStatus(cp.status)}`}>{cp.status}</span>
                  </div>
                </div>
              ))
            )}
          </div>
        </div>
      )}

      {/* STEP 2: Multi-Source Data Input */}
      {step === 2 && (
        <div className="stack-md">
          {/* Quick Scientific Benchmarks */}
          <div className="card stack-sm">
            <h3 className="card-title">
              <span>Built-In Ground-Truth Scientific Benchmarks (Real Computations)</span>
              <span className="badge badge-info">ZERO MOCK DATA</span>
            </h3>
            <p className="page-subtitle" style={{ marginTop: 0 }}>
              Load a deterministic biological reference dataset with known ground truth to run real Scanpy, SciPy, Statsmodels, ORA/GSEA, Morphology, or Spatial analyses immediately:
            </p>
            <div className="row">
              {[
                { key: "bulk_rnaseq", label: "Bulk RNA-seq (Fibroblast vs Myofibroblast + LOO Outlier)" },
                { key: "scrnaseq", label: "scRNA-seq H5AD (120 PBMC T / B / Monocyte Cells)" },
                { key: "morphology_pair", label: "Microscopy Image Pair (Morphology Segmentation)" },
                { key: "spatial", label: "Spatial Transcriptomics (X/Y Microenvironment)" },
                { key: "proteomics", label: "LC-MS Proteomics Abundance Table" },
              ].map((b) => (
                <button
                  key={b.key}
                  type="button"
                  className="btn btn-secondary btn-sm"
                  disabled={Boolean(busy)}
                  onClick={() =>
                    runAction(`benchmark-${b.key}`, async () => {
                      await apiRequest(`/api/v1/comparisons/${comparisonId}/datasets/benchmark`, {
                        method: "POST",
                        body: JSON.stringify({ benchmark_key: b.key, sensitivity: "PUBLIC" }),
                      });
                      setMessage({ type: "ok", text: `Loaded reference benchmark '${b.key}' into immutable object storage.` });
                    })
                  }
                >
                  <Sparkles size={14} /> {b.label}
                </button>
              ))}
            </div>
          </div>

          <div className="grid-3">
            {/* A. File Upload */}
            <div className="card stack-sm">
              <h3 className="card-title">
                <span>A. Upload Biological Dataset</span>
                <FileUp size={16} />
              </h3>
              <div className="field">
                <label>File (CSV, TSV, XLSX, H5AD, HDF5, JSON, FASTA, PNG/TIFF)</label>
                <input
                  type="file"
                  className="input"
                  onChange={(e) => setUploadFile(e.target.files?.[0] || null)}
                />
              </div>
              <div className="field">
                <label>Data Sensitivity</label>
                <select className="select" value={uploadSensitivity} onChange={(e) => setUploadSensitivity(e.target.value)}>
                  <option value="PUBLIC">PUBLIC</option>
                  <option value="INTERNAL">INTERNAL</option>
                  <option value="CONFIDENTIAL">CONFIDENTIAL</option>
                  <option value="RESTRICTED_CLINICAL">RESTRICTED_CLINICAL (No External Egress)</option>
                </select>
              </div>
              <div className="field">
                <label>Species</label>
                <input className="input" value={uploadSpecies} onChange={(e) => setUploadSpecies(e.target.value)} />
              </div>
              <div className="field">
                <label>Assay Protocol</label>
                <input className="input" value={uploadProtocol} onChange={(e) => setUploadProtocol(e.target.value)} />
              </div>
              <button
                type="button"
                className="btn btn-primary"
                disabled={!uploadFile || Boolean(busy)}
                onClick={() =>
                  runAction("upload", async () => {
                    if (!uploadFile) return;
                    const fd = new FormData();
                    fd.append("file", uploadFile);
                    fd.append("sensitivity", uploadSensitivity);
                    fd.append("species", uploadSpecies);
                    fd.append("assay_protocol", uploadProtocol);
                    await apiRequest(`/api/v1/comparisons/${comparisonId}/datasets`, { method: "POST", body: fd });
                    setUploadFile(null);
                    setMessage({ type: "ok", text: "Uploaded file safely to immutable raw storage." });
                  })
                }
              >
                Upload File
              </button>
            </div>

            {/* B. Secure URL Ingestion */}
            <div className="card stack-sm">
              <h3 className="card-title">
                <span>B. Secure URL Ingestion</span>
                <Globe size={16} />
              </h3>
              <p className="page-subtitle" style={{ marginTop: 0 }}>
                Protected by HTTPS allowlist, SSRF private-IP/localhost blocking, DNS-rebinding checks, redirect &amp; size limits, and MIME validation.
              </p>
              <div className="field">
                <label>Dataset HTTPS URL</label>
                <input
                  className="input"
                  value={urlInput}
                  onChange={(e) => setUrlInput(e.target.value)}
                  placeholder="https://example.org/expression.tsv"
                />
              </div>
              <button
                type="button"
                className="btn btn-secondary"
                disabled={!urlInput.trim() || Boolean(busy)}
                onClick={() =>
                  runAction("url-ingest", async () => {
                    await apiRequest(`/api/v1/comparisons/${comparisonId}/datasets/url`, {
                      method: "POST",
                      body: JSON.stringify({ url: urlInput.trim(), sensitivity: "PUBLIC", species: uploadSpecies }),
                    });
                    setUrlInput("");
                    setMessage({ type: "ok", text: "Remote URL passed SSRF guard and was ingested." });
                  })
                }
              >
                Fetch &amp; Verify URL
              </button>
            </div>

            {/* C. Public Database Connector Lookup */}
            <div className="card stack-sm">
              <h3 className="card-title">
                <span>C. Public Database Connectors</span>
                <Database size={16} />
              </h3>
              <div className="field">
                <label>Database</label>
                <select className="select" value={connectorId} onChange={(e) => setConnectorId(e.target.value)}>
                  <option value="ncbi_geo">NCBI GEO / E-utilities</option>
                  <option value="uniprot">UniProtKB REST</option>
                  <option value="ensembl">Ensembl REST</option>
                  <option value="reactome">Reactome Pathways</option>
                </select>
              </div>
              <div className="field">
                <label>Accession / Symbol Query</label>
                <input className="input" value={connectorQuery} onChange={(e) => setConnectorQuery(e.target.value)} />
              </div>
              <button
                type="button"
                className="btn btn-secondary"
                disabled={Boolean(busy)}
                onClick={() =>
                  runAction("db-lookup", async () => {
                    const out = await apiRequest(
                      `/api/v1/connectors/${connectorId}/lookup?query=${encodeURIComponent(connectorQuery)}`
                    );
                    setConnectorRes(out);
                  })
                }
              >
                Query Public Database
              </button>
              {connectorRes && (
                <div style={{ fontSize: 12, maxHeight: 140, overflowY: "auto", background: "var(--bg-subtle)", padding: 8, borderRadius: 6 }}>
                  <div className="mono">
                    {connectorRes.live ? `Live records: ${connectorRes.records?.length || 0}` : connectorRes.error || "Offline"}
                  </div>
                  {(connectorRes.records || []).slice(0, 3).map((rec: any, i: number) => (
                    <div key={i} style={{ marginTop: 4 }}>{JSON.stringify(rec).slice(0, 140)}</div>
                  ))}
                </div>
              )}
            </div>
          </div>

          {/* Attached Datasets Table */}
          <div className="card stack-sm">
            <div className="row-between">
              <h3 className="card-title" style={{ margin: 0 }}>Attached Datasets ({datasets.length})</h3>
              <button
                id="btn-run-optimize"
                type="button"
                className="btn btn-primary"
                disabled={datasets.length === 0 || Boolean(busy)}
                onClick={() =>
                  runAction("optimize", async () => {
                    await apiRequest(`/api/v1/comparisons/${comparisonId}/optimize-data`, {
                      method: "POST",
                      body: JSON.stringify({ mapping_overrides: {} }),
                    });
                    setMessage({ type: "ok", text: "Data Optimization & QC complete. Inspect Checkpoint 1 below." });
                    setStep(3);
                  })
                }
              >
                {busy === "optimize" ? "Inspecting & Optimizing..." : "Run Data Optimization & QC →"}
              </button>
            </div>
            {datasets.length === 0 ? (
              <p className="page-subtitle">No datasets attached yet. Upload a file or load a built-in scientific benchmark above.</p>
            ) : (
              <div className="table-wrap">
                <table className="data-table">
                  <thead>
                    <tr>
                      <th>Name</th>
                      <th>Format</th>
                      <th>Detected Modality</th>
                      <th>Species</th>
                      <th>Sensitivity</th>
                      <th>QC Status</th>
                      <th>SHA-256</th>
                    </tr>
                  </thead>
                  <tbody>
                    {datasets.map((d) => (
                      <tr key={d.id}>
                        <td><strong>{d.original_filename}</strong></td>
                        <td className="mono">{d.file_format}</td>
                        <td className="mono">{d.modality}</td>
                        <td>{d.species || "Unspecified"}</td>
                        <td><span className="badge badge-info">{d.sensitivity}</span></td>
                        <td><span className={`badge ${badgeForStatus(d.qc_status)}`}>{d.qc_status}</span></td>
                        <td className="mono">{(d.sha256_digest || "").slice(0, 12)}…</td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            )}
          </div>
        </div>
      )}

      {/* STEP 3: Data Verification & Checkpoint 1 */}
      {step === 3 && (
        <div className="stack-md">
          {optReport?.checkpoint && (
            <div className={`checkpoint-box ${optReport.checkpoint.status !== "AWAITING_REVIEW" ? "resolved" : ""}`}>
              <div className="row-between">
                <div>
                  <div className="row">
                    <AlertTriangle size={16} />
                    <strong>CHECKPOINT 1 — Data Optimization &amp; Semantic Mapping Gate</strong>
                    <span className={`badge ${badgeForStatus(optReport.checkpoint.status)}`}>{optReport.checkpoint.status}</span>
                  </div>
                  <p style={{ margin: "6px 0 0", fontSize: 13.5 }}>{optReport.checkpoint.summary}</p>
                </div>
                <div className="row">
                  <button
                    id="btn-cp1-approve"
                    type="button"
                    className="btn btn-primary btn-sm"
                    disabled={Boolean(busy)}
                    onClick={() =>
                      runAction("cp1-approve", async () => {
                        await apiRequest(`/api/v1/comparisons/${comparisonId}/checkpoints/cp1/resolve`, {
                          method: "POST",
                          body: JSON.stringify({
                            approved: true,
                            mapping_overrides: cp1Overrides,
                            comment: cp1Comment,
                          }),
                        });
                        setMessage({ type: "ok", text: "Checkpoint 1 approved & workflow resumed without restarting ingestion." });
                        setStep(4);
                      })
                    }
                  >
                    <CheckCircle2 size={14} /> Confirm &amp; Continue to Cell Selection
                  </button>
                </div>
              </div>
              <div className="field" style={{ marginTop: 10 }}>
                <label>Optional CP-1 Reviewer Note (recorded to checkpoint provenance)</label>
                <input
                  className="input"
                  value={cp1Comment}
                  onChange={(e) => setCp1Comment(e.target.value)}
                  placeholder="e.g. Verified gene_symbol mapping and library sizes."
                />
              </div>
            </div>
          )}

          {(optReport?.reports || []).map((rep: any) => (
            <div key={rep.dataset_id} className="card stack-sm">
              <div className="row-between">
                <h3 className="card-title" style={{ margin: 0 }}>
                  {rep.original_file_info?.filename} — Detected: <span className="mono">{rep.detected_data_type}</span>
                </h3>
                <div className="row">
                  <span className="badge badge-ok">RAW IMMUTABLE PRESERVED</span>
                  <span className={`badge ${badgeForStatus(rep.quality_control?.qc_status)}`}>
                    QC: {rep.quality_control?.qc_status}
                  </span>
                </div>
              </div>
              <div className="grid-3">
                <div>
                  <div className="kpi-label">Schema &amp; Matrix Structure</div>
                  <div className="mono" style={{ fontSize: 12.5, marginTop: 4 }}>
                    Structure: {rep.identified_schema?.matrix_structure}
                    <br />
                    Scale: {rep.identified_schema?.normalization_state}
                    <br />
                    Dimensions: {JSON.stringify(rep.identified_schema?.dimensions)}
                  </div>
                </div>
                <div>
                  <div className="kpi-label">QC Metrics</div>
                  <div className="mono" style={{ fontSize: 12, marginTop: 4 }}>
                    {Object.entries(rep.quality_control?.metrics || {})
                      .slice(0, 6)
                      .map(([k, v]) => (
                        <div key={k}>
                          {k}: {typeof v === "object" ? JSON.stringify(v).slice(0, 60) : String(v)}
                        </div>
                      ))}
                  </div>
                </div>
                <div>
                  <div className="kpi-label">Warnings &amp; Missing Info</div>
                  <ul style={{ margin: "4px 0 0", paddingLeft: 18, fontSize: 12.5 }}>
                    {[...(rep.warnings || []), ...(rep.missing_information || [])].map((w: string, i: number) => (
                      <li key={i}>{w}</li>
                    ))}
                    {!(rep.warnings?.length || rep.missing_information?.length) && <li>No warnings detected.</li>}
                  </ul>
                </div>
              </div>

              {(rep.uncertain_mappings || []).length > 0 && (
                <div>
                  <div className="kpi-label" style={{ marginBottom: 6 }}>Uncertain Semantic Mappings (Confirm or Override)</div>
                  <div className="table-wrap">
                    <table className="data-table">
                      <thead>
                        <tr>
                          <th>Source Column</th>
                          <th>Proposed Canonical Field</th>
                          <th>Confidence</th>
                          <th>Override Target</th>
                        </tr>
                      </thead>
                      <tbody>
                        {rep.uncertain_mappings.map((u: any) => (
                          <tr key={u.source_column}>
                            <td className="mono">{u.source_column}</td>
                            <td className="mono">{u.canonical_field} ({u.ontology})</td>
                            <td className="mono">{u.confidence}</td>
                            <td>
                              <select
                                className="select"
                                value={cp1Overrides[rep.dataset_id]?.[u.source_column] || u.canonical_field}
                                onChange={(e) =>
                                  setCp1Overrides((prev) => ({
                                    ...prev,
                                    [rep.dataset_id]: {
                                      ...(prev[rep.dataset_id] || {}),
                                      [u.source_column]: e.target.value,
                                    },
                                  }))
                                }
                              >
                                {["gene_symbol", "cell_id", "sample_id", "cell_type", "condition", "batch", "species", "protein_id", "metabolite_id"].map(
                                  (f) => (
                                    <option key={f} value={f}>{f}</option>
                                  )
                                )}
                              </select>
                            </td>
                          </tr>
                        ))}
                      </tbody>
                    </table>
                  </div>
                </div>
              )}
            </div>
          ))}
        </div>
      )}

      {/* STEP 4: Flexible Hybrid Cell Selection & Checkpoint 2 */}
      {step === 4 && (
        <div className="stack-md">
          <div className="card stack-sm">
            <h3 className="card-title">Flexible Hybrid Cell &amp; Population Identification</h3>
            <div className="grid-3">
              <div className="field">
                <label>Selection Mode</label>
                <select className="select" value={selectionMode} onChange={(e) => setSelectionMode(e.target.value)}>
                  <option value="automatic">Automatic (Scanpy Clustering &amp; Marker Ontology)</option>
                  <option value="hybrid">Hybrid (User Priors + Computational Verification)</option>
                  <option value="manual">Manual Specification</option>
                </select>
              </div>
              <div className="field">
                <label>Optional Target 1 Label (Manual/Hybrid)</label>
                <input
                  className="input"
                  value={manualLabelA}
                  onChange={(e) => setManualLabelA(e.target.value)}
                  placeholder="e.g. Control_Fibroblast or T_cell"
                />
              </div>
              <div className="field">
                <label>Optional Target 2 Label (Manual/Hybrid)</label>
                <input
                  className="input"
                  value={manualLabelB}
                  onChange={(e) => setManualLabelB(e.target.value)}
                  placeholder="e.g. Activated_Myofibroblast or B_cell"
                />
              </div>
            </div>
            <div className="row">
              <button
                id="btn-identify-targets"
                type="button"
                className="btn btn-primary"
                disabled={Boolean(busy)}
                onClick={() =>
                  runAction("identify", async () => {
                    const manual_targets = [];
                    if (manualLabelA.trim()) manual_targets.push({ label: manualLabelA.trim(), group_value: manualLabelA.trim(), entity_level: "experimental_group" });
                    if (manualLabelB.trim()) manual_targets.push({ label: manualLabelB.trim(), group_value: manualLabelB.trim(), entity_level: "experimental_group" });
                    await apiRequest(`/api/v1/comparisons/${comparisonId}/identify`, {
                      method: "POST",
                      body: JSON.stringify({ selection_mode: selectionMode, manual_targets }),
                    });
                    setMessage({ type: "ok", text: "Candidate cell populations identified with marker evidence. Review Checkpoint 2 below." });
                  })
                }
              >
                {busy === "identify" ? "Identifying Populations..." : "Run Cell / Target Identification"}
              </button>
            </div>
          </div>

          {candidates.length > 0 && (
            <div className="checkpoint-box stack-sm">
              <div className="row-between">
                <div>
                  <strong>CHECKPOINT 2 — Cell Identity Evidence &amp; Confirmation</strong>
                  <p style={{ margin: "4px 0 0", fontSize: 13 }}>
                    Review computational marker evidence and entity levels (never conflated). Confirm, reject, choose an alternative, or mark as Unknown.
                  </p>
                </div>
                <button
                  id="btn-confirm-targets"
                  type="button"
                  className="btn btn-primary btn-sm"
                  disabled={Boolean(busy)}
                  onClick={() =>
                    runAction("confirm-targets", async () => {
                      await apiRequest(`/api/v1/comparisons/${comparisonId}/confirm-targets`, {
                        method: "POST",
                        body: JSON.stringify({ decisions: Object.values(candidateDecisions), save_cell_profiles: true }),
                      });
                      await apiRequest(`/api/v1/comparisons/${comparisonId}/plan`, { method: "POST" });
                      setMessage({ type: "ok", text: "Targets confirmed at CP-2 and Comparison Plan generated for CP-3." });
                      setStep(5);
                    })
                  }
                >
                  <CheckCircle2 size={14} /> Confirm Targets &amp; Generate Plan →
                </button>
              </div>

              <div className="table-wrap">
                <table className="data-table" style={{ background: "#ffffff" }}>
                  <thead>
                    <tr>
                      <th>Detected Group</th>
                      <th>Proposed Label &amp; Ontology</th>
                      <th>Entity Level</th>
                      <th>Confidence &amp; Marker Evidence</th>
                      <th>Decision</th>
                    </tr>
                  </thead>
                  <tbody>
                    {candidates.map((c) => {
                      const dec = candidateDecisions[c.id] || {
                        candidate_id: c.id,
                        action: "confirm",
                        selected_label: c.proposed_label,
                        entity_level: c.entity_level,
                      };
                      return (
                        <tr key={c.id}>
                          <td className="mono">
                            {c.cluster_or_group_key}
                            {c.conflicts_with_user_label && (
                              <div className="badge badge-err" style={{ marginTop: 4 }}>CONFLICT WITH USER LABEL</div>
                            )}
                          </td>
                          <td>
                            <input
                              className="input"
                              value={dec.selected_label}
                              onChange={(e) =>
                                setCandidateDecisions((prev) => ({
                                  ...prev,
                                  [c.id]: { ...dec, selected_label: e.target.value },
                                }))
                              }
                            />
                            {c.ontology_id && <div className="mono" style={{ fontSize: 11.5, color: "var(--ink-muted)", marginTop: 3 }}>{c.ontology_id}</div>}
                          </td>
                          <td>
                            <select
                              className="select"
                              value={dec.entity_level}
                              onChange={(e) =>
                                setCandidateDecisions((prev) => ({
                                  ...prev,
                                  [c.id]: { ...dec, entity_level: e.target.value },
                                }))
                              }
                            >
                              {ENTITY_LEVELS.map((lvl) => (
                                <option key={lvl} value={lvl}>{lvl}</option>
                              ))}
                            </select>
                          </td>
                          <td style={{ fontSize: 12 }}>
                            <span className="badge badge-info">conf: {c.confidence_score}</span>
                            <div className="mono" style={{ marginTop: 4 }}>
                              {(c.evidence?.matched_markers || []).slice(0, 4).map((m: any) => `${m.gene}(${m.fold_over_bg}x)`).join(", ") ||
                                c.evidence?.method}
                            </div>
                          </td>
                          <td>
                            <select
                              className="select"
                              value={dec.action}
                              onChange={(e) =>
                                setCandidateDecisions((prev) => ({
                                  ...prev,
                                  [c.id]: { ...dec, action: e.target.value },
                                }))
                              }
                            >
                              <option value="confirm">Confirm</option>
                              <option value="select_alternative">Select Alternative</option>
                              <option value="mark_unknown">Mark Unknown</option>
                              <option value="reject">Reject / Exclude</option>
                            </select>
                          </td>
                        </tr>
                      );
                    })}
                  </tbody>
                </table>
              </div>
            </div>
          )}
        </div>
      )}

      {/* STEP 5: Comparison Planning & Checkpoint 3 */}
      {step === 5 && (
        <div className="stack-md">
          {!planData ? (
            <div className="card stack-sm">
              <p>No comparison plan generated yet. Confirm targets in Step 4 or generate plan now.</p>
              <button
                className="btn btn-primary"
                onClick={() => runAction("gen-plan", async () => { await apiRequest(`/api/v1/comparisons/${comparisonId}/plan`, { method: "POST" }); })}
              >
                Generate Comparison Plan
              </button>
            </div>
          ) : (
            <>
              <div className={`checkpoint-box ${planData.status === "CONFIRMED" ? "resolved" : ""}`}>
                <div className="row-between">
                  <div>
                    <div className="row">
                      <strong>CHECKPOINT 3 — Comparison Plan &amp; Scientific Comparability Gate (v{planData.version})</strong>
                      <span className={`badge ${badgeForStatus(planData.status)}`}>{planData.status}</span>
                    </div>
                    <p style={{ margin: "4px 0 0", fontSize: 13 }}>
                      Toggle optional compatible skills before execution. Blocked/unavailable skills cannot bypass scientific comparability or privacy restrictions.
                    </p>
                  </div>
                  <button
                    id="btn-confirm-execute"
                    type="button"
                    className="btn btn-primary"
                    disabled={Boolean(busy)}
                    onClick={() =>
                      runAction("confirm-and-run", async () => {
                        const edits = Object.entries(skillEdits).map(([skill_name, user_enabled]) => ({
                          skill_name,
                          user_enabled,
                        }));
                        await apiRequest(`/api/v1/comparisons/${comparisonId}/plan/confirm`, {
                          method: "POST",
                          body: JSON.stringify({ skill_edits: edits }),
                        });
                        await apiRequest(`/api/v1/comparisons/${comparisonId}/execute`, { method: "POST" });
                        setMessage({ type: "ok", text: "Plan approved at CP-3, real scientific skills executed, and 16-section report generated!" });
                        setStep(7);
                      })
                    }
                  >
                    <Play size={14} /> {busy === "confirm-and-run" ? "Executing Scientific Skills..." : "Approve Plan & Execute Analysis →"}
                  </button>
                </div>
              </div>

              {/* Comparability Matrix */}
              <div className="card stack-sm">
                <h3 className="card-title">Per-Dimension Comparability Assessment (Biological &amp; Technical Factors)</h3>
                <div className="table-wrap">
                  <table className="data-table">
                    <thead>
                      <tr>
                        <th>Dimension</th>
                        <th>Classification</th>
                        <th>Required Adjustments / Limitations</th>
                        <th>Rationale</th>
                      </tr>
                    </thead>
                    <tbody>
                      {(planData.plan_summary?.comparability || planData.comparability || []).map((c: any) => (
                        <tr key={c.analysis_dimension}>
                          <td className="mono"><strong>{c.analysis_dimension}</strong></td>
                          <td><span className={`badge ${badgeForStatus(c.classification)}`}>{c.classification}</span></td>
                          <td style={{ fontSize: 12.5 }}>
                            {[...(c.required_adjustments || []), ...(c.limitations || [])].join(" • ") || "None"}
                          </td>
                          <td style={{ fontSize: 12.5 }}>{c.rationale}</td>
                        </tr>
                      ))}
                    </tbody>
                  </table>
                </div>
              </div>

              {/* Skill Assignments */}
              <div className="card stack-sm">
                <h3 className="card-title">Dynamic Skill Selection &amp; Compute/Privacy Routing</h3>
                <div className="table-wrap">
                  <table className="data-table">
                    <thead>
                      <tr>
                        <th>Run?</th>
                        <th>Skill</th>
                        <th>Status</th>
                        <th>Compute / Env</th>
                        <th>Privacy</th>
                        <th>Selection Rationale &amp; Limitations</th>
                      </tr>
                    </thead>
                    <tbody>
                      {(planData.assignments || []).map((a: any) => {
                        const locked = a.selection_status === "BLOCKED" || a.selection_status === "UNAVAILABLE";
                        return (
                          <tr key={a.skill_name}>
                            <td>
                              <input
                                type="checkbox"
                                checked={Boolean(skillEdits[a.skill_name])}
                                disabled={locked}
                                onChange={(e) =>
                                  setSkillEdits((prev) => ({ ...prev, [a.skill_name]: e.target.checked }))
                                }
                              />
                            </td>
                            <td className="mono"><strong>{a.skill_name}</strong></td>
                            <td><span className={`badge ${badgeForStatus(a.selection_status)}`}>{a.selection_status}</span></td>
                            <td className="mono" style={{ fontSize: 12 }}>
                              {a.compute_requirements?.device || "cpu"} / {a.execution_environment}
                            </td>
                            <td style={{ fontSize: 12 }}>
                              {a.privacy_requirements?.requires_external_network ? (
                                <span className="badge badge-warn">3-Level Whitelist Req</span>
                              ) : (
                                <span className="badge badge-ok">Local / Zero Egress</span>
                              )}
                            </td>
                            <td style={{ fontSize: 12.5 }}>{a.selection_rationale}</td>
                          </tr>
                        );
                      })}
                    </tbody>
                  </table>
                </div>
              </div>
            </>
          )}
        </div>
      )}

      {/* STEP 6: Execution Telemetry */}
      {step === 6 && (
        <div className="card stack-sm">
          <div className="row-between">
            <h3 className="card-title" style={{ margin: 0 }}>Scientific Job Execution Log</h3>
            <button className="btn btn-secondary btn-sm" onClick={() => setStep(7)}>View Results &amp; Report →</button>
          </div>
          {jobs.length === 0 ? (
            <p className="page-subtitle">No jobs executed yet. Approve and execute your Comparison Plan in Step 5.</p>
          ) : (
            <div className="table-wrap">
              <table className="data-table">
                <thead>
                  <tr>
                    <th>Skill</th>
                    <th>Status</th>
                    <th>Provider</th>
                    <th>Env</th>
                    <th>Duration (ms)</th>
                    <th>Memory / Telemetry</th>
                    <th>Notes</th>
                  </tr>
                </thead>
                <tbody>
                  {jobs.map((j) => (
                    <tr key={j.id}>
                      <td className="mono"><strong>{j.skill_name}</strong></td>
                      <td><span className={`badge ${badgeForStatus(j.status)}`}>{j.status}</span></td>
                      <td className="mono">{j.compute_provider}</td>
                      <td className="mono">{j.execution_environment}</td>
                      <td className="mono">{j.duration_ms ?? "-"}</td>
                      <td className="mono" style={{ fontSize: 12 }}>{JSON.stringify(j.resource_usage)}</td>
                      <td style={{ fontSize: 12 }}>{j.error_message || "Verified"}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          )}
        </div>
      )}

      {/* STEP 7: Scientific Results, Interactive Plotly Charts, 16-Section Report & CP-4 Feedback */}
      {step === 7 && (
        <div className="stack-md">
          {!resultsData ? (
            <div className="card">No execution results yet. Complete Step 5 to run scientific computations.</div>
          ) : (
            <>
              <div className="row-between card">
                <div>
                  <h3 style={{ margin: 0 }}>Reproducible Scientific Results &amp; 16-Section Report</h3>
                  <p className="page-subtitle">
                    Every output is tagged by evidence provenance (Direct Observation, Statistical Result, Database Annotation, Literature, or Indirect/AI Hypothesis).
                  </p>
                </div>
                <div className="row">
                  <button
                    type="button"
                    className="btn btn-primary btn-sm"
                    onClick={() => downloadWithAuth(`/api/v1/comparisons/${comparisonId}/report/pdf`, `UCCA_Report_${comparisonId.slice(0, 8)}.pdf`)}
                  >
                    <Download size={14} /> Export PDF Report
                  </button>
                  <button
                    type="button"
                    className="btn btn-secondary btn-sm"
                    onClick={() => downloadWithAuth(`/api/v1/comparisons/${comparisonId}/report/html`, `UCCA_Report_${comparisonId.slice(0, 8)}.html`)}
                  >
                    <Download size={14} /> Export HTML
                  </button>
                </div>
              </div>

              {(resultsData.results || []).map((r: any) => (
                <div key={r.id} className="card stack-md">
                  <div className="row-between">
                    <div>
                      <h3 style={{ margin: 0 }} className="mono">
                        {r.skill_name} <span style={{ fontWeight: 400, color: "var(--ink-muted)" }}>v{r.skill_version}</span>
                      </h3>
                    </div>
                    <div className="row">
                      <span className="badge badge-info">EVIDENCE: {r.evidence_level}</span>
                      <span className={`badge ${badgeForStatus(r.status)}`}>{r.status}</span>
                    </div>
                  </div>

                  {/* Summary Metrics */}
                  <div
                    style={{
                      background: "var(--bg-subtle)",
                      padding: 12,
                      borderRadius: 8,
                      fontSize: 12.5,
                      overflowWrap: "anywhere",
                      wordBreak: "break-word",
                    }}
                  >
                    <strong>Summary:</strong>{" "}
                    <span className="mono">{JSON.stringify(r.summary, null, 0).replace(/,/g, ", ")}</span>
                  </div>

                  {/* Interactive Plotly Charts */}
                  {r.charts?.volcano && (
                    <div className="grid-2">
                      <VolcanoPlot chart={r.charts.volcano} />
                      {(r.charts.pca || r.charts.embedding) && (
                        <EmbeddingScatterPlot chart={r.charts.pca || r.charts.embedding} />
                      )}
                    </div>
                  )}
                  {r.charts?.pathway_bar && <PathwayEnrichmentChart chart={r.charts.pathway_bar} />}
                  {r.charts?.morphology_box && <MorphologyComparisonPlot chart={r.charts.morphology_box} />}
                  {r.charts?.spatial_map && <SpatialTissuePlot chart={r.charts.spatial_map} />}

                  {/* Top Statistical Table */}
                  {r.tables?.differential_expression && (
                    <div className="table-wrap">
                      <table className="data-table">
                        <thead>
                          <tr>
                            <th>Gene</th>
                            <th>log2FC</th>
                            <th>p-value</th>
                            <th>FDR (BH)</th>
                            <th>Direction</th>
                            <th>LOO Robust?</th>
                          </tr>
                        </thead>
                        <tbody>
                          {r.tables.differential_expression.slice(0, 15).map((g: any) => (
                            <tr key={g.gene}>
                              <td className="mono"><strong>{g.gene}</strong></td>
                              <td className="mono">{g.log2_fold_change}</td>
                              <td className="mono">{Number(g.p_value).toExponential(2)}</td>
                              <td className="mono">{Number(g.fdr).toExponential(2)}</td>
                              <td><span className={`badge ${g.direction === "upregulated" ? "badge-ok" : g.direction === "downregulated" ? "badge-info" : "badge-neutral"}`}>{g.direction}</span></td>
                              <td>
                                {g.loo_robust === false ? (
                                  <span className="badge badge-warn">FRAGILE (Single-Sample)</span>
                                ) : (
                                  <span className="badge badge-ok">Robust</span>
                                )}
                              </td>
                            </tr>
                          ))}
                        </tbody>
                      </table>
                    </div>
                  )}

                  {r.tables?.pathway_enrichment && (
                    <div className="table-wrap">
                      <table className="data-table">
                        <thead>
                          <tr>
                            <th>Pathway</th>
                            <th>Source</th>
                            <th>GSEA NES</th>
                            <th>ORA FDR</th>
                            <th>Overlap Genes</th>
                          </tr>
                        </thead>
                        <tbody>
                          {r.tables.pathway_enrichment.slice(0, 10).map((pw: any) => (
                            <tr key={pw.pathway}>
                              <td><strong>{pw.pathway}</strong></td>
                              <td className="mono">{pw.database_source}</td>
                              <td className="mono">{pw.gsea_nes}</td>
                              <td className="mono">{pw.ora_fdr}</td>
                              <td className="mono" style={{ fontSize: 12 }}>{(pw.overlap_genes || []).join(", ") || "-"}</td>
                            </tr>
                          ))}
                        </tbody>
                      </table>
                    </div>
                  )}

                  {/* Statistical Assumptions & Limitations */}
                  <div className="grid-2" style={{ fontSize: 12.5 }}>
                    <div>
                      <div className="kpi-label">Statistical Assumptions</div>
                      <ul style={{ margin: "4px 0 0", paddingLeft: 18 }}>
                        {(r.statistical_assumptions || []).map((a: string, i: number) => <li key={i}>{a}</li>)}
                      </ul>
                    </div>
                    <div>
                      <div className="kpi-label">Scientific Limitations</div>
                      <ul style={{ margin: "4px 0 0", paddingLeft: 18 }}>
                        {(r.limitations || []).map((l: string, i: number) => <li key={i}>{l}</li>)}
                        {!r.limitations?.length && <li>None reported.</li>}
                      </ul>
                    </div>
                  </div>
                </div>
              ))}

              {/* CHECKPOINT 4: Structured Researcher Feedback -> Feeds Track B Developer Suggestion Engine */}
              <div className="checkpoint-box stack-sm">
                <div className="row">
                  <MessageSquarePlus size={18} />
                  <strong>CHECKPOINT 4 — Result Validation &amp; Agent Optimization Feedback</strong>
                </div>
                <p style={{ margin: 0, fontSize: 13 }}>
                  Your structured feedback is privacy-filtered (no matrices or PII) and streamed to Track B Developer Monitoring to propose configuration/rule optimizations for developer review.
                </p>
                <div className="grid-3">
                  <div className="field">
                    <label>Scientific Utility Rating (1–5)</label>
                    <select className="select" value={fbRating} onChange={(e) => setFbRating(Number(e.target.value))}>
                      <option value={5}>5 — Scientifically rigorous &amp; accurate</option>
                      <option value={4}>4 — Good, minor refinements helpful</option>
                      <option value={3}>3 — Adequate, noticeable friction</option>
                      <option value={2}>2 — Needs rule/statistical tuning</option>
                      <option value={1}>1 — Unsatisfactory</option>
                    </select>
                  </div>
                  <div className="field">
                    <label>Primary Issue Category (if any)</label>
                    <select className="select" value={fbCategory} onChange={(e) => setFbCategory(e.target.value)}>
                      <option value="none">None / Satisfied</option>
                      <option value="mapping_accuracy">Column / Ontology Mapping Accuracy</option>
                      <option value="cell_identification">Cell Identity / Marker Annotation</option>
                      <option value="comparability_logic">Comparability Assessment Logic</option>
                      <option value="statistical_method">Statistical Thresholds / Method</option>
                      <option value="report_clarity">Report Clarity &amp; Provenance</option>
                    </select>
                  </div>
                  <div className="field">
                    <label>Affected Skill</label>
                    <input className="input" value={fbSkill} onChange={(e) => setFbSkill(e.target.value)} />
                  </div>
                </div>
                <div className="field">
                  <label>Feedback Details (automatically sanitized of emails/paths/URLs before developer view)</label>
                  <textarea
                    className="textarea"
                    rows={2}
                    value={fbComment}
                    onChange={(e) => setFbComment(e.target.value)}
                    placeholder="e.g. Increase GSEA permutation depth or surface uncertain column mappings more aggressively."
                  />
                </div>
                <div>
                  <button
                    id="btn-submit-feedback"
                    type="button"
                    className="btn btn-primary btn-sm"
                    disabled={Boolean(busy)}
                    onClick={() =>
                      runAction("feedback", async () => {
                        const out = await apiRequest(`/api/v1/comparisons/${comparisonId}/feedback`, {
                          method: "POST",
                          body: JSON.stringify({
                            checkpoint_type: "CP4_RESULT_FEEDBACK",
                            rating: fbRating,
                            issue_category: fbCategory,
                            affected_skill: fbSkill,
                            comment: fbComment,
                          }),
                        });
                        setFbComment("");
                        setMessage({
                          type: "ok",
                          text: `Feedback recorded (Track B generated ${out.new_developer_suggestions_generated} new optimization proposal(s)).`,
                        });
                      })
                    }
                  >
                    Submit Feedback to Track B
                  </button>
                </div>
              </div>

              {/* Reproducibility Footer */}
              {reportData?.report && (
                <div className="card stack-sm">
                  <h3 className="card-title">
                    <span>Section 16 — Reproducibility &amp; Provenance Hash</span>
                    <span className="mono" style={{ fontSize: 12 }}>SHA-256: {reportData.reproducibility_hash?.slice(0, 16)}…</span>
                  </h3>
                  <div className="diff-block" style={{ maxHeight: 220 }}>
                    {JSON.stringify(reportData.report.sections?.["16_reproducibility_information"], null, 2)}
                  </div>
                </div>
              )}
            </>
          )}
        </div>
      )}
    </div>
  );
}
