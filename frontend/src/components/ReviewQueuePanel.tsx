import { Check, X } from "lucide-react";
import type { ReviewQueueItem, Role } from "@/lib/types";

interface ReviewQueuePanelProps {
  role: Role;
  items: ReviewQueueItem[];
  onApprove: (itemId: string) => void;
  onReject: (itemId: string) => void;
}

export function ReviewQueuePanel({
  role,
  items,
  onApprove,
  onReject,
}: ReviewQueuePanelProps) {
  const canApprove = role === "security_lead";

  return (
    <section
      data-testid="review-queue-panel"
      className="rounded-xl border border-slate-800 bg-slate-900/70 p-4"
    >
      <div className="mb-3 flex items-center justify-between">
        <h2 className="text-base font-semibold text-white">Governance Review Queue</h2>
        <span className="text-xs text-slate-400">
          {canApprove ? "Security Lead sign-off active" : "Sign-off requires security_lead"}
        </span>
      </div>

      <div className="space-y-2.5">
        {items.map((item) => {
          const text =
            String(item.payload?.note_text ?? item.payload?.summary ?? "Pending KB item");
          return (
            <div
              key={item.id}
              data-testid={`review-item-${item.id}`}
              className="rounded-lg border border-slate-800 bg-slate-950/70 p-3 text-xs"
            >
              <div className="flex items-center justify-between gap-2">
                <span className="font-semibold text-sky-300">
                  {item.item_type === "field_voice_note" ? "Field Voice Note" : "PR Connector Update"}
                </span>
                <span className="rounded bg-slate-800 px-2 py-0.5 text-[11px] text-slate-300">
                  {item.status} · trust {(item.trust_score * 100).toFixed(0)}%
                </span>
              </div>
              <p className="mt-1 text-slate-200">{text}</p>
              <p className="mt-1 text-[11px] text-slate-400">
                Submitted by {item.submitted_by} ({item.source_role})
              </p>
              {item.status === "pending" && canApprove && (
                <div className="mt-2 flex items-center gap-2">
                  <button
                    type="button"
                    data-testid={`approve-review-${item.id}`}
                    onClick={() => onApprove(item.id)}
                    className="inline-flex items-center gap-1 rounded bg-emerald-600 px-2.5 py-1 text-xs font-medium text-white hover:bg-emerald-500"
                  >
                    <Check className="h-3.5 w-3.5" />
                    Approve
                  </button>
                  <button
                    type="button"
                    data-testid={`reject-review-${item.id}`}
                    onClick={() => onReject(item.id)}
                    className="inline-flex items-center gap-1 rounded border border-slate-700 bg-slate-900 px-2.5 py-1 text-xs text-slate-300 hover:bg-slate-800"
                  >
                    <X className="h-3.5 w-3.5" />
                    Reject
                  </button>
                </div>
              )}
            </div>
          );
        })}
      </div>
    </section>
  );
}
