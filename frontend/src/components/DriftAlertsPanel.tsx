import type { ReactNode } from "react";
import type { DriftAlertItem, Role } from "@/lib/types";

interface DriftAlertsPanelProps {
  role: Role;
  forbidden: boolean;
  items: DriftAlertItem[];
  onFixDoc: (alertId: string) => void;
  onIgnore: (alertId: string) => void;
  /** Real-PR replay controls, shown to roles that can fix drift. */
  replay?: ReactNode;
}

/** Docs excerpts arrive as raw MDX; show a short plain-text snippet instead. */
function snippet(text: string, max = 220): string {
  const plain = text
    .replace(/```[\s\S]*?```/g, " ")
    .replace(/\[([^\]]+)\]\([^)]*\)/g, "$1")
    .replace(/[#|`*>]+/g, " ")
    .replace(/-{3,}/g, " ")
    .replace(/\s+/g, " ")
    .trim();
  return plain.length > max ? `${plain.slice(0, max).trimEnd()}…` : plain;
}

export function DriftAlertsPanel({
  role,
  forbidden,
  items,
  onFixDoc,
  onIgnore,
  replay,
}: DriftAlertsPanelProps) {
  const canFix = role === "core_dev" || role === "security_lead";
  const canIgnore = role === "security_lead";

  return (
    <section
      data-testid="drift-alerts-panel"
      aria-labelledby="drift-title"
      className="border border-line bg-surface"
    >
      <div className="flex flex-col gap-2 border-b border-line px-4 py-3 sm:flex-row sm:items-start sm:justify-between">
        <div>
          <h2 id="drift-title" className="text-base font-semibold">
            Docs that disagree with the code
          </h2>
          <p className="mt-0.5 text-xs text-fg-muted">
            Checked automatically on every merged pull request to openbao/openbao.
          </p>
        </div>
      </div>

      {canFix && !forbidden && replay}

      <div className="p-4">
        {forbidden ? (
          <p data-testid="drift-forbidden-banner" className="text-sm text-fg-muted">
            Hidden for your role. L2 support, core developers and security leads can see drift
            alerts; switch <strong className="font-medium text-fg">Viewing as</strong> to try it.
          </p>
        ) : items.length === 0 ? (
          <p className="text-sm text-fg-muted">No drift found. The docs match the code.</p>
        ) : (
          <ul className="space-y-3">
            {items.map((alert) => {
              const open = alert.status === "open";
              return (
                <li
                  key={alert.id}
                  data-testid={`drift-card-${alert.id}`}
                  className={`border border-l-4 p-3 text-sm ${
                    open ? "border-line border-l-warn-edge" : "border-line border-l-ok"
                  }`}
                >
                  <div className="flex flex-wrap items-center justify-between gap-2 text-xs">
                    <span className="font-mono font-medium">
                      {alert.connector} · {alert.status}
                    </span>
                    <span className="text-fg-muted">{alert.severity} severity</span>
                  </div>
                  <p className="mt-1.5">
                    {!/^docs? (claim|say)/i.test(alert.doc_claim ?? alert.summary ?? "") && (
                      <span className="text-fg-muted">Docs say: </span>
                    )}
                    <span className="break-words">{snippet(alert.doc_claim ?? alert.summary ?? "")}</span>
                  </p>
                  {alert.code_truth && (
                    <p className="mt-1">
                      <span className="text-fg-muted">Code does: </span>
                      <span className="break-words font-mono text-xs">{snippet(alert.code_truth, 260)}</span>
                    </p>
                  )}
                  {open && canFix && (
                    <div className="mt-3 flex flex-wrap gap-2">
                      <button
                        type="button"
                        data-testid={`fix-drift-${alert.id}`}
                        onClick={() => onFixDoc(alert.id)}
                        className="rounded bg-accent px-3 py-1.5 text-sm font-medium text-white hover:bg-accent-hover"
                      >
                        Fix the doc
                      </button>
                      {canIgnore && (
                        <button
                          type="button"
                          data-testid={`ignore-drift-${alert.id}`}
                          onClick={() => onIgnore(alert.id)}
                          className="rounded border border-line-strong px-3 py-1.5 text-sm hover:bg-sunken"
                        >
                          Ignore
                        </button>
                      )}
                    </div>
                  )}
                </li>
              );
            })}
          </ul>
        )}
      </div>
    </section>
  );
}
