import { AlertCircle, CheckCircle2, Lock, Zap } from "lucide-react";
import type { DriftAlertItem, Role } from "@/lib/types";

interface DriftAlertsPanelProps {
  role: Role;
  forbidden: boolean;
  items: DriftAlertItem[];
  onFixDoc: (alertId: string) => void;
  onIgnore: (alertId: string) => void;
  onSimulatePrMerge: () => void;
}

export function DriftAlertsPanel({
  role,
  forbidden,
  items,
  onFixDoc,
  onIgnore,
  onSimulatePrMerge,
}: DriftAlertsPanelProps) {
  const canFix = role === "core_dev" || role === "security_lead";
  const canIgnore = role === "security_lead";

  return (
    <section
      data-testid="drift-alerts-panel"
      className="rounded-xl border border-slate-800 bg-slate-900/70 p-4"
    >
      <div className="mb-3 flex flex-wrap items-center justify-between gap-2">
        <h2 className="text-base font-semibold text-white">CI Doc–Code Drift Guard</h2>
        {canFix && (
          <button
            type="button"
            data-testid="simulate-pr-btn"
            onClick={onSimulatePrMerge}
            className="inline-flex items-center gap-1.5 rounded-md border border-amber-500/50 bg-amber-500/10 px-2.5 py-1 text-xs font-medium text-amber-300 transition hover:bg-amber-500/20"
          >
            <Zap className="h-3.5 w-3.5" />
            Simulate OpenBao PR Merge
          </button>
        )}
      </div>

      {forbidden ? (
        <div
          data-testid="drift-forbidden-banner"
          className="flex items-center gap-2 rounded-lg border border-slate-800 bg-slate-950/70 p-3 text-xs text-slate-400"
        >
          <Lock className="h-4 w-4 text-rose-400" />
          <span>
            Restricted (HTTP 403): Code-level PR drift details are accessible to L2 Support, Core Devs, and Security Leads only.
          </span>
        </div>
      ) : items.length === 0 ? (
        <p className="text-xs text-slate-400">No drift alerts detected.</p>
      ) : (
        <div className="space-y-2.5">
          {items.map((alert) => (
            <div
              key={alert.id}
              data-testid={`drift-card-${alert.id}`}
              className="rounded-lg border border-amber-500/30 bg-amber-950/20 p-3 text-xs"
            >
              <div className="flex items-center justify-between gap-2">
                <span className="inline-flex items-center gap-1.5 font-semibold text-amber-300">
                  {alert.status === "open" ? (
                    <AlertCircle className="h-3.5 w-3.5" />
                  ) : (
                    <CheckCircle2 className="h-3.5 w-3.5 text-emerald-400" />
                  )}
                  {alert.connector} · {alert.status}
                </span>
                <span className="uppercase text-slate-400">{alert.severity}</span>
              </div>
              <p className="mt-1 text-slate-200">{alert.doc_claim ?? alert.summary}</p>
              {alert.code_truth && (
                <p className="mt-1 font-mono text-[11px] text-amber-200/90">
                  Code Truth: {alert.code_truth}
                </p>
              )}
              {alert.status === "open" && canFix && (
                <div className="mt-2 flex items-center gap-2">
                  <button
                    type="button"
                    data-testid={`fix-drift-${alert.id}`}
                    onClick={() => onFixDoc(alert.id)}
                    className="rounded bg-sky-600 px-2.5 py-1 text-xs font-medium text-white hover:bg-sky-500"
                  >
                    Fix doc
                  </button>
                  {canIgnore && (
                    <button
                      type="button"
                      data-testid={`ignore-drift-${alert.id}`}
                      onClick={() => onIgnore(alert.id)}
                      className="rounded border border-slate-700 bg-slate-900 px-2.5 py-1 text-xs text-slate-300 hover:bg-slate-800"
                    >
                      Ignore
                    </button>
                  )}
                </div>
              )}
            </div>
          ))}
        </div>
      )}
    </section>
  );
}
