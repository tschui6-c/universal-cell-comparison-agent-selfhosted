"use client";

import React from "react";
import { useAuth } from "@/components/AuthContext";
import { AuthGateCard } from "@/components/AppShell";
import { DeveloperConsole } from "@/components/developer-dashboard/DeveloperConsole";

export default function DeveloperDashboardPage() {
  const { user, loading } = useAuth();

  if (loading) return <div className="card">Loading...</div>;
  if (!user || (user.role !== "developer" && user.role !== "sysadmin")) {
    return (
      <AuthGateCard
        requiredRole="developer"
        title="Developer Monitoring & Optimization Console"
        subtitle={
          user
            ? `Signed in as '${user.role}'. Developer Monitoring requires a separate Developer or SysAdmin account to enforce metadata-only privacy boundaries.`
            : "Sign in with a Developer account to monitor anonymized Track B telemetry, inspect Checkpoint friction, and review Agent configuration optimization diffs."
        }
      />
    );
  }

  return (
    <div className="stack-md">
      <div>
        <h1 className="page-title">Developer Monitoring &amp; Agent Optimization</h1>
        <p className="page-subtitle">
          Parallel non-blocking Track B observability, Checkpoint override diagnostics, Agent-proposed configuration diffs, staging tests, and Git-backed version rollback.
        </p>
      </div>
      <DeveloperConsole />
    </div>
  );
}
