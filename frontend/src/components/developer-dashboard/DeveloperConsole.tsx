"use client";

import React, { useCallback, useEffect, useState } from "react";
import {
  Activity,
  CheckCircle2,
  Cpu,
  GitBranch,
  Lock,
  RefreshCw,
  RotateCcw,
  ShieldCheck,
  Sparkles,
  XCircle,
} from "lucide-react";
import { apiRequest } from "@/lib/api";

export function DeveloperConsole() {
  const [overview, setOverview] = useState<any>(null);
  const [suggestions, setSuggestions] = useState<any[]>([]);
  const [reviewComments, setReviewComments] = useState<Record<string, string>>({});
  const [busy, setBusy] = useState<string | null>(null);
  const [banner, setBanner] = useState<{ type: "ok" | "err"; text: string } | null>(null);

  const loadData = useCallback(async () => {
    try {
      const [ov, sugs] = await Promise.all([
        apiRequest("/api/v1/developer/overview"),
        apiRequest("/api/v1/developer/suggestions"),
      ]);
      setOverview(ov);
      setSuggestions(sugs.suggestions || []);
    } catch (err: any) {
      setBanner({ type: "err", text: err.message });
    }
  }, []);

  useEffect(() => {
    loadData();
  }, [loadData]);

  const act = async (key: string, fn: () => Promise<void>) => {
    setBusy(key);
    setBanner(null);
    try {
      await fn();
      await loadData();
    } catch (err: any) {
      setBanner({ type: "err", text: err.message });
    } finally {
      setBusy(null);
    }
  };

  if (!overview) {
    return <div className="card">Loading Track B Developer Telemetry...</div>;
  }

  const m = overview.metrics || {};
  const cpAnalytics = m.checkpoint_analytics || {};
  const skillPerf = m.skill_performance || {};
  const fb = m.feedback_summary || {};

  return (
    <div className="stack-md">
      {/* Privacy Isolation Shield Banner */}
      <div className="privacy-shield-banner">
        <div className="row">
          <Lock size={18} />
          <div>
            <strong>TRACK B DEVELOPER MONITORING — METADATA-ONLY ISOLATION ENFORCED</strong>
            <div style={{ fontSize: 12.5, color: "#cbd5e1" }}>
              Raw biological files, expression matrices, patient records, emails, private URLs, and hidden chain-of-thought are stripped by MetadataPrivacyFilter. Security &amp; privacy policies cannot be modified by Agent suggestions.
            </div>
          </div>
        </div>
        <div className="row">
          <button
            id="btn-detect-suggestions"
            type="button"
            className="btn btn-primary btn-sm"
            disabled={Boolean(busy)}
            onClick={() =>
              act("detect", async () => {
                const res = await apiRequest("/api/v1/developer/suggestions/detect", { method: "POST" });
                setBanner({
                  type: "ok",
                  text: `Issue detector scan finished: ${res.generated_count} new optimization proposal(s) generated.`,
                });
              })
            }
          >
            <Sparkles size={14} /> Scan for Optimization Proposals
          </button>
          <button type="button" className="btn btn-secondary btn-sm" onClick={loadData}>
            <RefreshCw size={14} /> Refresh
          </button>
        </div>
      </div>

      {banner && <div className={`alert ${banner.type === "err" ? "alert-err" : "alert-ok"}`}>{banner.text}</div>}

      {/* KPI Row */}
      <div className="grid-4">
        <div className="card">
          <div className="kpi-label">Total Monitored Tasks</div>
          <div className="kpi-value">{m.total_tasks ?? 0}</div>
          <div className="kpi-note mono">{JSON.stringify(m.task_status_breakdown || {})}</div>
        </div>
        <div className="card">
          <div className="kpi-label">Skill Job Error Rate</div>
          <div className="kpi-value">{((m.overall_job_error_rate || 0) * 100).toFixed(1)}%</div>
          <div className="kpi-note">{m.total_skill_jobs ?? 0} total skill executions</div>
        </div>
        <div className="card">
          <div className="kpi-label">Avg Researcher Rating</div>
          <div className="kpi-value">{fb.average_rating ?? "—"} / 5</div>
          <div className="kpi-note">{fb.total_feedbacks ?? 0} sanitized feedback record(s)</div>
        </div>
        <div className="card">
          <div className="kpi-label">Pending Proposals</div>
          <div className="kpi-value">
            {suggestions.filter((s) => ["PENDING_REVIEW", "UNDER_REVIEW"].includes(s.status)).length}
          </div>
          <div className="kpi-note">Human approval required (never auto-published)</div>
        </div>
      </div>

      {/* Checkpoint Override Friction & Skill Performance */}
      <div className="grid-2">
        <div className="card stack-sm">
          <h3 className="card-title">
            <span>Checkpoint Friction &amp; Override Rates (CP-1 .. CP-4)</span>
            <Activity size={16} />
          </h3>
          {Object.keys(cpAnalytics).length === 0 ? (
            <p className="page-subtitle">No checkpoints recorded yet.</p>
          ) : (
            <div className="table-wrap">
              <table className="data-table">
                <thead>
                  <tr>
                    <th>Checkpoint</th>
                    <th>Total</th>
                    <th>Overridden</th>
                    <th>Override Rate</th>
                    <th>Awaiting</th>
                  </tr>
                </thead>
                <tbody>
                  {Object.entries(cpAnalytics).map(([cpName, data]: [string, any]) => (
                    <tr key={cpName}>
                      <td className="mono"><strong>{cpName}</strong></td>
                      <td className="mono">{data.total}</td>
                      <td className="mono">{data.overridden}</td>
                      <td>
                        <span className={`badge ${data.override_rate >= 0.3 ? "badge-warn" : "badge-ok"}`}>
                          {(data.override_rate * 100).toFixed(0)}%
                        </span>
                      </td>
                      <td className="mono">{data.awaiting}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          )}
        </div>

        <div className="card stack-sm">
          <h3 className="card-title">
            <span>Skill Performance &amp; Compute Providers</span>
            <Cpu size={16} />
          </h3>
          <div className="table-wrap">
            <table className="data-table">
              <thead>
                <tr>
                  <th>Skill</th>
                  <th>Runs</th>
                  <th>Avg Latency</th>
                  <th>Error Rate</th>
                </tr>
              </thead>
              <tbody>
                {Object.entries(skillPerf).map(([sname, sdata]: [string, any]) => (
                  <tr key={sname}>
                    <td className="mono"><strong>{sname}</strong></td>
                    <td className="mono">{sdata.executions}</td>
                    <td className="mono">{sdata.avg_duration_ms} ms</td>
                    <td>
                      <span className={`badge ${sdata.error_rate > 0.1 ? "badge-err" : "badge-ok"}`}>
                        {(sdata.error_rate * 100).toFixed(0)}%
                      </span>
                    </td>
                  </tr>
                ))}
                {Object.keys(skillPerf).length === 0 && (
                  <tr>
                    <td colSpan={4} style={{ color: "var(--ink-muted)" }}>No skill executions recorded yet.</td>
                  </tr>
                )}
              </tbody>
            </table>
          </div>
          <div className="row" style={{ marginTop: 6 }}>
            {(overview.compute_providers || []).map((p: any) => (
              <span key={p.provider_name} className={`badge ${p.status === "active" ? "badge-ok" : "badge-neutral"}`}>
                {p.provider_name}: {p.status} {p.cpu_cores ? `(${p.cpu_cores} CPU)` : ""}
              </span>
            ))}
          </div>
        </div>
      </div>

      {/* Agent Optimization Suggestion Queue */}
      <div className="card stack-md">
        <div className="row-between">
          <div>
            <h3 className="card-title" style={{ margin: 0 }}>
              Agent Optimization Suggestions (Monitoring → Proposal → Staging Tests → Approval → Versioned Release)
            </h3>
            <p className="page-subtitle">
              All proposals target configuration/rules YAML only. Privacy, auth, and security policies are strictly immutable.
            </p>
          </div>
        </div>

        {suggestions.length === 0 ? (
          <p className="page-subtitle">
            No optimization proposals yet. Submit researcher feedback or override a checkpoint, then click &quot;Scan for Optimization Proposals&quot;.
          </p>
        ) : (
          suggestions.map((s) => (
            <div key={s.id} style={{ border: "1px solid var(--border-strong)", borderRadius: 10, padding: 16 }} className="stack-sm">
              <div className="row-between">
                <div className="row">
                  <span className="mono" style={{ fontWeight: 700 }}>{s.proposal_code}</span>
                  <span className="badge badge-info">{s.affected_component}</span>
                  <span className={`badge ${s.status === "APPROVED_RELEASED" ? "badge-ok" : s.status === "REJECTED" ? "badge-err" : "badge-warn"}`}>
                    {s.status}
                  </span>
                  {s.staging_test_results?.passed && (
                    <span className="badge badge-ok">
                      <ShieldCheck size={12} /> STAGING TESTS PASSED
                    </span>
                  )}
                </div>
                {s.released_version_tag && <span className="mono" style={{ fontSize: 12 }}>Released: {s.released_version_tag}</span>}
              </div>

              <div style={{ fontSize: 14, fontWeight: 600 }}>{s.issue_description}</div>
              <div className="grid-3" style={{ fontSize: 12.5 }}>
                <div><strong>Rationale:</strong> {s.rationale}</div>
                <div><strong>Expected Impact:</strong> {s.expected_impact}</div>
                <div><strong>Risks:</strong> {s.risks}</div>
              </div>

              <div>
                <div className="kpi-label" style={{ marginBottom: 4 }}>Proposed Configuration Diff</div>
                <div className="diff-block">{s.unified_diff}</div>
              </div>

              {["PENDING_REVIEW", "UNDER_REVIEW"].includes(s.status) && (
                <div className="row-between">
                  <input
                    className="input"
                    style={{ maxWidth: 420 }}
                    placeholder="Developer review note..."
                    value={reviewComments[s.id] || ""}
                    onChange={(e) => setReviewComments((prev) => ({ ...prev, [s.id]: e.target.value }))}
                  />
                  <div className="row">
                    <button
                      type="button"
                      className="btn btn-primary btn-sm"
                      disabled={Boolean(busy)}
                      onClick={() =>
                        act(`approve-${s.id}`, async () => {
                          const res = await apiRequest(`/api/v1/developer/suggestions/${s.id}/approve`, {
                            method: "POST",
                            body: JSON.stringify({ comment: reviewComments[s.id] || "Approved after staging validation" }),
                          });
                          setBanner({ type: "ok", text: `Approved & released configuration version ${res.released_version.version_tag}.` });
                        })
                      }
                    >
                      <CheckCircle2 size={14} /> Approve &amp; Release Version
                    </button>
                    <button
                      type="button"
                      className="btn btn-danger btn-sm"
                      disabled={Boolean(busy)}
                      onClick={() =>
                        act(`reject-${s.id}`, async () => {
                          await apiRequest(`/api/v1/developer/suggestions/${s.id}/reject`, {
                            method: "POST",
                            body: JSON.stringify({ comment: reviewComments[s.id] || "Rejected by developer" }),
                          });
                          setBanner({ type: "ok", text: `Rejected proposal ${s.proposal_code}.` });
                        })
                      }
                    >
                      <XCircle size={14} /> Reject
                    </button>
                  </div>
                </div>
              )}
            </div>
          ))
        )}
      </div>

      {/* Configuration Version History & One-Click Rollback */}
      <div className="card stack-sm">
        <h3 className="card-title">
          <span>Configuration Version History &amp; Rollback</span>
          <GitBranch size={16} />
        </h3>
        <div className="table-wrap">
          <table className="data-table">
            <thead>
              <tr>
                <th>Version Tag</th>
                <th>Component</th>
                <th>Status</th>
                <th>Git SHA</th>
                <th>Notes</th>
                <th>Action</th>
              </tr>
            </thead>
            <tbody>
              {(overview.configuration_versions || []).map((v: any) => (
                <tr key={v.id}>
                  <td className="mono"><strong>{v.version_tag}</strong></td>
                  <td className="mono">{v.component}</td>
                  <td><span className={`badge ${v.is_active ? "badge-ok" : "badge-neutral"}`}>{v.is_active ? "ACTIVE" : "ARCHIVED"}</span></td>
                  <td className="mono">{v.git_commit_sha || "uncommitted"}</td>
                  <td style={{ fontSize: 12.5 }}>{v.notes}</td>
                  <td>
                    {!v.is_active && (
                      <button
                        type="button"
                        className="btn btn-secondary btn-sm"
                        disabled={Boolean(busy)}
                        onClick={() =>
                          act(`rb-${v.version_tag}`, async () => {
                            const out = await apiRequest("/api/v1/developer/configurations/rollback", {
                              method: "POST",
                              body: JSON.stringify({ target_version_tag: v.version_tag, reason: "Developer rollback via console" }),
                            });
                            setBanner({ type: "ok", text: `Rolled back active configuration to ${v.version_tag} (new tag: ${out.version_tag}).` });
                          })
                        }
                      >
                        <RotateCcw size={13} /> Rollback Here
                      </button>
                    )}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      </div>

      {/* Sanitized Decision Event Stream & Feedback Stream */}
      <div className="grid-2">
        <div className="card stack-sm">
          <h3 className="card-title">Sanitized Agent Decision Events (Anonymized IDs)</h3>
          <div className="table-wrap" style={{ maxHeight: 300 }}>
            <table className="data-table">
              <thead>
                <tr>
                  <th>Anon Task</th>
                  <th>Stage</th>
                  <th>Summary</th>
                  <th>Latency</th>
                </tr>
              </thead>
              <tbody>
                {(overview.recent_decision_events || []).slice(0, 15).map((e: any) => (
                  <tr key={e.id}>
                    <td className="mono">{(e.anonymous_task_id || "").slice(0, 8)}</td>
                    <td className="mono">{e.stage}</td>
                    <td style={{ fontSize: 12 }}>{e.decision_summary}</td>
                    <td className="mono">{e.duration_ms != null ? `${e.duration_ms}ms` : "—"}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </div>

        <div className="card stack-sm">
          <h3 className="card-title">Sanitized Researcher Feedback Stream</h3>
          <div className="table-wrap" style={{ maxHeight: 300 }}>
            <table className="data-table">
              <thead>
                <tr>
                  <th>Anon Task</th>
                  <th>Checkpoint</th>
                  <th>Rating</th>
                  <th>Issue / Comment</th>
                </tr>
              </thead>
              <tbody>
                {(overview.sanitized_feedback_stream || []).map((f: any) => (
                  <tr key={f.id}>
                    <td className="mono">{(f.anonymous_task_id || "").slice(0, 8)}</td>
                    <td className="mono">{f.checkpoint_type}</td>
                    <td><span className={`badge ${f.rating >= 4 ? "badge-ok" : "badge-warn"}`}>{f.rating}/5</span></td>
                    <td style={{ fontSize: 12 }}>
                      <strong className="mono">{f.issue_category}</strong>: {f.sanitized_comment || "(no note)"}
                    </td>
                  </tr>
                ))}
                {!(overview.sanitized_feedback_stream || []).length && (
                  <tr>
                    <td colSpan={4} style={{ color: "var(--ink-muted)" }}>No researcher feedback submitted yet.</td>
                  </tr>
                )}
              </tbody>
            </table>
          </div>
        </div>
      </div>
    </div>
  );
}
