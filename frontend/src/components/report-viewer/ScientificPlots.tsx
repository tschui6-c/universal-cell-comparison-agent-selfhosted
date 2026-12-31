"use client";

import React, { useEffect, useRef } from "react";

interface PlotlyWidgetProps {
  data: any[];
  layout: Record<string, any>;
  height?: number;
}

function PlotlyWidget({ data, layout, height = 370 }: PlotlyWidgetProps) {
  const ref = useRef<HTMLDivElement | null>(null);

  useEffect(() => {
    let active = true;
    let PlotlyLib: any = null;
    (async () => {
      const mod = await import("plotly.js-dist-min");
      PlotlyLib = mod.default || mod;
      if (!active || !ref.current) return;
      PlotlyLib.newPlot(
        ref.current,
        data,
        {
          margin: { l: 56, r: 24, t: 56, b: 50 },
          paper_bgcolor: "#ffffff",
          plot_bgcolor: "#f8fafc",
          font: { family: "Plus Jakarta Sans, sans-serif", size: 12, color: "#0f172a" },
          ...layout,
        },
        { responsive: true, displaylogo: false }
      );
    })();
    return () => {
      active = false;
      if (PlotlyLib && ref.current) {
        try {
          PlotlyLib.purge(ref.current);
        } catch {}
      }
    };
  }, [data, layout]);

  return <div ref={ref} style={{ width: "100%", height }} />;
}

export function VolcanoPlot({ chart }: { chart: any }) {
  const pts: any[] = chart?.points || [];
  const up = pts.filter((p) => p.direction === "upregulated" && p.loo_robust !== false);
  const down = pts.filter((p) => p.direction === "downregulated" && p.loo_robust !== false);
  const fragile = pts.filter((p) => p.loo_robust === false);
  const ns = pts.filter((p) => p.direction === "not_significant" && p.loo_robust !== false);

  const trace = (arr: any[], name: string, color: string, symbol = "circle") => ({
    x: arr.map((p) => p.log2_fold_change),
    y: arr.map((p) => p.neg_log10_fdr ?? -Math.log10(Math.max(p.fdr ?? 1, 1e-300))),
    text: arr.map(
      (p) =>
        `${p.gene || p.protein}<br>log2FC: ${p.log2_fold_change}<br>FDR: ${Number(p.fdr).toExponential(2)}` +
        (p.loo_robust === false ? "<br><b>LOO Fragile (Single-Sample Driven)</b>" : "")
    ),
    hoverinfo: "text",
    mode: "markers",
    type: "scatter",
    name,
    marker: { color, size: symbol === "diamond" ? 10 : 7, symbol, opacity: 0.88 },
  });

  return (
    <PlotlyWidget
      data={[
        trace(ns, "Not Significant", "#94a3b8"),
        trace(up, "Upregulated", "#0f766e"),
        trace(down, "Downregulated", "#1d4ed8"),
        ...(fragile.length ? [trace(fragile, "LOO Fragile Outlier", "#d97706", "diamond")] : []),
      ]}
      layout={{
        title: { text: chart?.title || "Differential Expression Volcano Plot", font: { size: 13 }, x: 0.02, xanchor: "left" },
        xaxis: { title: chart?.x_label || "log2 Fold Change", zeroline: true, zerolinecolor: "#cbd5e1" },
        yaxis: { title: chart?.y_label || "-log10(FDR)", automargin: true },
        legend: { orientation: "h", y: -0.22 },
      }}
    />
  );
}

export function EmbeddingScatterPlot({ chart }: { chart: any }) {
  const pts: any[] = chart?.points || [];
  const groups = Array.from(new Set(pts.map((p) => p.group)));
  const palette = ["#0f766e", "#1d4ed8", "#d97706", "#b91c1c", "#475569"];
  const traces = groups.map((g, i) => {
    const sub = pts.filter((p) => p.group === g);
    return {
      x: sub.map((p) => p.pc1),
      y: sub.map((p) => p.pc2),
      text: sub.map((p) => `${p.sample || p.cell_id || ""} (${p.group})`),
      hoverinfo: "text",
      mode: "markers",
      type: "scatter",
      name: g,
      marker: { size: pts.length > 30 ? 7 : 12, color: palette[i % palette.length], opacity: 0.9 },
    };
  });

  return (
    <PlotlyWidget
      data={traces}
      layout={{
        title: { text: chart?.title || "PCA Embedding", font: { size: 13 }, x: 0.02, xanchor: "left" },
        xaxis: { title: `PC1 (${chart?.pc1_var_pct ?? 0}% var)` },
        yaxis: { title: `PC2 (${chart?.pc2_var_pct ?? 0}% var)`, automargin: true },
        legend: { orientation: "h", y: -0.22 },
      }}
    />
  );
}

export function PathwayEnrichmentChart({ chart }: { chart: any }) {
  const items: any[] = (chart?.items || []).slice(0, 8).reverse();
  return (
    <PlotlyWidget
      data={[
        {
          type: "bar",
          orientation: "h",
          x: items.map((i) => i.gsea_nes),
          y: items.map((i) => (i.pathway.length > 38 ? i.pathway.slice(0, 36) + "…" : i.pathway)),
          text: items.map(
            (i) =>
              `${i.pathway}<br>GSEA NES: ${i.gsea_nes} (p=${i.gsea_p_value})<br>ORA FDR: ${i.ora_fdr}<br>Overlap: ${(i.overlap_genes || []).join(", ")}`
          ),
          hoverinfo: "text",
          marker: {
            color: items.map((i) => (i.gsea_nes >= 0 ? "#0f766e" : "#1d4ed8")),
          },
        },
      ]}
      layout={{
        title: { text: chart?.title || "Pathway Enrichment (GSEA NES)", font: { size: 13 }, x: 0.02, xanchor: "left" },
        margin: { l: 260, r: 24, t: 56, b: 48 },
        xaxis: { title: "Normalized Enrichment Score (NES)", zeroline: true },
        yaxis: { automargin: true },
      }}
      height={370}
    />
  );
}

export function MorphologyComparisonPlot({ chart }: { chart: any }) {
  return (
    <PlotlyWidget
      data={[
        {
          type: "box",
          name: `${chart.group_a_name} (Area px²)`,
          y: chart.group_a_areas || [],
          marker: { color: "#1d4ed8" },
        },
        {
          type: "box",
          name: `${chart.group_b_name} (Area px²)`,
          y: chart.group_b_areas || [],
          marker: { color: "#0f766e" },
        },
      ]}
      layout={{
        title: { text: chart?.title || "Cell Area Distribution", font: { size: 14 } },
        yaxis: { title: "Segmented Cell Area (px²)" },
      }}
      height={340}
    />
  );
}

export function SpatialTissuePlot({ chart }: { chart: any }) {
  const pts: any[] = chart?.points || [];
  const groups = Array.from(new Set(pts.map((p) => p.group)));
  const palette = ["#0f766e", "#1d4ed8", "#d97706", "#b91c1c"];
  return (
    <PlotlyWidget
      data={groups.map((g, idx) => {
        const sub = pts.filter((p) => p.group === g);
        return {
          type: "scatter",
          mode: "markers",
          name: g,
          x: sub.map((p) => p.x),
          y: sub.map((p) => p.y),
          marker: { size: 9, color: palette[idx % palette.length] },
        };
      })}
      layout={{
        title: { text: chart?.title || "Spatial Tissue Coordinates", font: { size: 14 } },
        xaxis: { title: "Spatial X" },
        yaxis: { title: "Spatial Y" },
        legend: { orientation: "h", y: -0.22 },
      }}
    />
  );
}
