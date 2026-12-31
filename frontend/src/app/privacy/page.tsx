"use client";

import React, { useCallback, useEffect, useState } from "react";
import { ShieldCheck, Trash2 } from "lucide-react";
import { useAuth } from "@/components/AuthContext";
import { AuthGateCard } from "@/components/AppShell";
import { apiRequest } from "@/lib/api";

export default function PrivacySettingsPage() {
  const { user, loading } = useAuth();
  const [auths, setAuths] = useState<any[]>([]);
  const [provider, setProvider] = useState("europepmc");
  const [serviceId, setServiceId] = useState("europepmc-rest-v6");
  const [level, setLevel] = useState("service");
  const [categories, setCategories] = useState("public_biological_identifiers");
  const [fields, setFields] = useState("public_gene_symbols, canonical_cell_types");
  const [purpose, setPurpose] = useState("Retrieve peer-reviewed PMID/DOI literature context using public gene symbols only.");
  const [noTraining, setNoTraining] = useState(true);
  const [zeroRetention, setZeroRetention] = useState(true);
  const [msg, setMsg] = useState<string | null>(null);

  const refresh = useCallback(() => {
    if (!user || user.role === "developer") return;
    apiRequest("/api/v1/privacy/authorizations").then((r) => setAuths(r.authorizations || [])).catch(() => {});
  }, [user]);

  useEffect(() => {
    refresh();
  }, [refresh]);

  if (loading) return <div className="card">Loading...</div>;
  if (!user || user.role === "developer") {
    return (
      <AuthGateCard
        requiredRole="researcher"
        title="Sign in to Configure Privacy Settings"
        subtitle="Manage fail-closed 3-level external service authorizations."
      />
    );
  }

  const grantAll3ForLiterature = async () => {
    for (const lvl of ["service", "data", "task"]) {
      await apiRequest("/api/v1/privacy/authorizations", {
        method: "POST",
        body: JSON.stringify({
          authorization_level: lvl,
          approved_provider: "europepmc",
          service_or_model_id: "europepmc-rest-v6",
          allowed_data_categories: ["public_biological_identifiers"],
          allowed_fields: ["public_gene_symbols", "canonical_cell_types"],
          purpose: "Public literature retrieval via Europe PMC using non-sensitive gene symbols only.",
          no_training_verified: true,
          zero_retention_verified: true,
          retention_policy_notes: "Public read-only REST query; zero private matrices transmitted.",
          expires_in_hours: 168,
        }),
      });
    }
    setMsg("Granted all 3 authorization levels (service + data + task) for Europe PMC public gene symbol queries.");
    refresh();
  };

  const handleSubmit = async (e: React.FormEvent) => {
    e.preventDefault();
    await apiRequest("/api/v1/privacy/authorizations", {
      method: "POST",
      body: JSON.stringify({
        authorization_level: level,
        approved_provider: provider,
        service_or_model_id: serviceId,
        allowed_data_categories: categories.split(",").map((s) => s.trim()).filter(Boolean),
        allowed_fields: fields.split(",").map((s) => s.trim()).filter(Boolean),
        purpose,
        no_training_verified: noTraining,
        zero_retention_verified: zeroRetention,
        expires_in_hours: 168,
      }),
    });
    setMsg(`Created ${level}-level authorization for ${provider}.`);
    refresh();
  };

  return (
    <div className="stack-md">
      <div className="page-header">
        <div>
          <h1 className="page-title">Hybrid Privacy &amp; 3-Level External Whitelist</h1>
          <p className="page-subtitle">
            UCCA fails closed by default: external calls require active Service-Level, Data-Level, and Task-Level authorizations. Raw matrices are never sent externally for non-PUBLIC datasets.
          </p>
        </div>
        <button type="button" className="btn btn-primary btn-sm" onClick={grantAll3ForLiterature}>
          <ShieldCheck size={15} /> Grant 3-Level Auth for Europe PMC (Public Symbols Only)
        </button>
      </div>

      {msg && <div className="alert alert-ok">{msg}</div>}

      <div className="grid-2">
        <form onSubmit={handleSubmit} className="card stack-sm">
          <h3 className="card-title">Add External Authorization Record</h3>
          <div className="grid-2">
            <div className="field">
              <label>Authorization Level</label>
              <select className="select" value={level} onChange={(e) => setLevel(e.target.value)}>
                <option value="service">1. Service-Level</option>
                <option value="data">2. Data-Level</option>
                <option value="task">3. Task-Level</option>
              </select>
            </div>
            <div className="field">
              <label>Approved Provider</label>
              <input className="input" value={provider} onChange={(e) => setProvider(e.target.value)} required />
            </div>
          </div>
          <div className="field">
            <label>Exact Service / Model Identifier</label>
            <input className="input" value={serviceId} onChange={(e) => setServiceId(e.target.value)} required />
          </div>
          <div className="field">
            <label>Allowed Data Categories (comma-separated)</label>
            <input className="input" value={categories} onChange={(e) => setCategories(e.target.value)} />
          </div>
          <div className="field">
            <label>Allowed Fields (comma-separated; never raw_expression_matrix)</label>
            <input className="input" value={fields} onChange={(e) => setFields(e.target.value)} />
          </div>
          <div className="field">
            <label>Purpose</label>
            <input className="input" value={purpose} onChange={(e) => setPurpose(e.target.value)} required />
          </div>
          <div className="row">
            <label className="row" style={{ fontSize: 13 }}>
              <input type="checkbox" checked={noTraining} onChange={(e) => setNoTraining(e.target.checked)} />
              No-Training Policy Verified
            </label>
            <label className="row" style={{ fontSize: 13 }}>
              <input type="checkbox" checked={zeroRetention} onChange={(e) => setZeroRetention(e.target.checked)} />
              Zero-Retention Policy Verified
            </label>
          </div>
          <button type="submit" className="btn btn-primary">Save Authorization</button>
        </form>

        <div className="card stack-sm">
          <h3 className="card-title">Active &amp; Historical Authorizations ({auths.length})</h3>
          <div className="table-wrap">
            <table className="data-table">
              <thead>
                <tr>
                  <th>Level</th>
                  <th>Provider / Model</th>
                  <th>Policies</th>
                  <th>Status</th>
                  <th></th>
                </tr>
              </thead>
              <tbody>
                {auths.map((a) => (
                  <tr key={a.id}>
                    <td className="mono"><strong>{a.authorization_level}</strong></td>
                    <td className="mono" style={{ fontSize: 12 }}>
                      {a.approved_provider}
                      <br />
                      {a.service_or_model_id}
                    </td>
                    <td style={{ fontSize: 12 }}>
                      no_train: {String(a.no_training_verified)}
                      <br />
                      zero_ret: {String(a.zero_retention_verified)}
                    </td>
                    <td>
                      <span className={`badge ${a.revoked ? "badge-err" : "badge-ok"}`}>
                        {a.revoked ? "REVOKED" : "ACTIVE"}
                      </span>
                    </td>
                    <td>
                      {!a.revoked && (
                        <button
                          type="button"
                          className="btn btn-danger btn-sm"
                          onClick={async () => {
                            await apiRequest(`/api/v1/privacy/authorizations/${a.id}/revoke`, { method: "POST" });
                            refresh();
                          }}
                        >
                          <Trash2 size={13} />
                        </button>
                      )}
                    </td>
                  </tr>
                ))}
                {auths.length === 0 && (
                  <tr>
                    <td colSpan={5} style={{ color: "var(--ink-muted)" }}>No external authorizations granted (all external calls fail closed).</td>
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
