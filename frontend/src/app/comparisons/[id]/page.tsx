"use client";

import React from "react";
import { useParams } from "next/navigation";
import { useAuth } from "@/components/AuthContext";
import { AuthGateCard } from "@/components/AppShell";
import { ComparisonWizard } from "@/components/user-interface/ComparisonWizard";

export default function ComparisonDetailPage() {
  const params = useParams();
  const id = String(params?.id || "");
  const { user, loading } = useAuth();

  if (loading) return <div className="card">Loading...</div>;
  if (!user || user.role === "developer") {
    return (
      <AuthGateCard
        requiredRole="researcher"
        title="Sign in to View Comparison"
        subtitle="Researcher access is required to inspect biological datasets and run analyses."
      />
    );
  }
  return <ComparisonWizard comparisonId={id} />;
}
