import type { HudMetrics } from "@/lib/types";

interface LiveMetricsHudProps {
  metrics: HudMetrics | null;
}

const NA = "—";
const secs = (ms: number | null) => (ms == null ? NA : `${(ms / 1000).toFixed(1)} s`);

export function LiveMetricsHud({ metrics }: LiveMetricsHudProps) {
  if (!metrics) {
    return null;
  }

  if (metrics.total_queries === 0) {
    return (
      <section
        data-testid="live-metrics-hud"
        aria-labelledby="metrics-title"
        className="flex flex-wrap items-center justify-between gap-2 border border-line bg-surface px-4 py-2.5 text-xs text-fg-muted"
      >
        <h2 id="metrics-title" className="font-semibold text-fg">
          Usage so far
        </h2>
        <span>Ask a voice question to populate live latency and resolution metrics.</span>
      </section>
    );
  }

  const stats = [
    { label: "Questions asked", value: String(metrics.total_queries) },
    {
      label: "Answered without escalating",
      value: metrics.resolved_onsite_pct == null ? NA : `${metrics.resolved_onsite_pct}%`,
    },
    {
      label: "Time to first audio, median / p95",
      value: `${secs(metrics.p50_ttfa_ms)} / ${secs(metrics.p95_ttfa_ms)}`,
    },
    {
      label: "Cost per question (estimate)",
      value: metrics.avg_cost_inr == null ? NA : `₹${metrics.avg_cost_inr.toFixed(1)}`,
    },
  ];

  return (
    <section
      data-testid="live-metrics-hud"
      aria-labelledby="metrics-title"
      className="border border-line bg-surface"
    >
      <h2 id="metrics-title" className="border-b border-line px-4 py-3 text-base font-semibold">
        Usage so far
      </h2>
      <dl className="grid grid-cols-2 gap-px bg-line lg:grid-cols-4">
        {stats.map((s) => (
          <div key={s.label} className="bg-surface px-4 py-3">
            <dt className="text-xs text-fg-muted">{s.label}</dt>
            <dd className="mt-1 text-lg font-medium tabular-nums">{s.value}</dd>
          </div>
        ))}
      </dl>
    </section>
  );
}
