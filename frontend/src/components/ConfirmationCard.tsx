import { AlertTriangle } from "lucide-react";
import type { ActionProposalEvent } from "@/lib/types";

interface ConfirmationCardProps {
  proposal: ActionProposalEvent;
  onConfirm: (actionId: string) => void;
  onCancel: (actionId: string) => void;
  disabled?: boolean;
}

export function ConfirmationCard({
  proposal,
  onConfirm,
  onCancel,
  disabled = false,
}: ConfirmationCardProps) {
  return (
    <div
      data-testid="confirmation-card"
      className="rounded-xl border border-rose-500/40 bg-rose-950/30 p-4 shadow-sm"
    >
      <div className="flex items-start gap-2.5">
        <AlertTriangle className="mt-0.5 h-5 w-5 shrink-0 text-rose-400" />
        <div className="flex-1 space-y-2">
          <p className="text-xs font-semibold uppercase tracking-wide text-rose-300">
            Spoken Read-Back Gate · Speak &quot;Haan&quot; or Tap
          </p>
          <p className="text-sm font-medium text-slate-100">
            {proposal.readback_text}
          </p>
          <div className="flex items-center gap-2 pt-1">
            <button
              type="button"
              data-testid="confirm-haan"
              disabled={disabled}
              onClick={() => onConfirm(proposal.action_id)}
              className="rounded-lg bg-emerald-600 px-4 py-1.5 text-sm font-semibold text-white transition hover:bg-emerald-500 disabled:opacity-50"
            >
              Haan
            </button>
            <button
              type="button"
              data-testid="confirm-nahi"
              disabled={disabled}
              onClick={() => onCancel(proposal.action_id)}
              className="rounded-lg border border-slate-600 bg-slate-900 px-4 py-1.5 text-sm font-medium text-slate-200 transition hover:bg-slate-800 disabled:opacity-50"
            >
              Nahi
            </button>
          </div>
        </div>
      </div>
    </div>
  );
}
