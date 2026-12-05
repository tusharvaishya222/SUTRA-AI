import type { HudMetrics } from "@/lib/types";

interface LiveMetricsHudProps {
  metrics: HudMetrics | null;
}

const NA = "—";
const secs = (ms: number | null) => (ms == null ? NA : `${(ms / 1000).toFixed(2)}s`);

export function LiveMetricsHud({ metrics }: LiveMetricsHudProps) {
  if (!metrics) {
    return null;
  }

  return (
    <section
      data-testid="live-metrics-hud"
      className="rounded-xl border border-slate-800 bg-slate-900/70 p-4"
    >
      <div className="flex flex-wrap items-center justify-between gap-4 text-xs text-slate-300">
        <div>
          <span className="text-slate-400">Queries: </span>
          <strong className="text-white">{metrics.total_queries}</strong>
        </div>
        <div>
          <span className="text-slate-400">Resolved on-site: </span>
          <strong className="text-emerald-400">{metrics.resolved_onsite_pct == null ? NA : `${metrics.resolved_onsite_pct}%`}</strong>
        </div>
        <div>
          <span className="text-slate-400">First Audio (p50/p95): </span>
          <strong className="text-sky-400">
            {secs(metrics.p50_ttfa_ms)} / {secs(metrics.p95_ttfa_ms)}
          </strong>
        </div>
        <div>
          <span className="text-slate-400">Languages: </span>
          <strong className="text-white">{metrics.languages_supported} Indic</strong>
        </div>
        <div>
          <span className="text-slate-400">Unit Cost (est.): </span>
          <strong className="text-amber-300">
            {metrics.avg_cost_inr == null ? NA : `₹${metrics.avg_cost_inr.toFixed(1)} / query`}
          </strong>
        </div>
        <div>
          <span className="text-slate-400">Direct ROI (est.): </span>
          <strong className="text-emerald-300">
            {metrics.estimated_roi_multiplier == null ? NA : `~${metrics.estimated_roi_multiplier}×`}
          </strong>
        </div>
      </div>
    </section>
  );
}
