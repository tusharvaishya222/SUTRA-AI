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
    <section
      data-testid="confirmation-card"
      aria-label="Sutra is waiting for your approval"
      className="border border-warn-edge border-l-4 bg-warn-soft p-4"
    >
      <p className="text-xs font-medium text-warn">Waiting for your go-ahead</p>
      <p className="mt-1 text-base font-medium leading-snug text-fg">{proposal.readback_text}</p>
      <p className="mt-1 text-xs text-fg-muted">
        Nothing happens until you say “Haan” (yes). Say “Nahi” (no) or interrupt to cancel.
      </p>
      <div className="mt-3 flex flex-col gap-2 sm:flex-row">
        <button
          type="button"
          data-testid="confirm-haan"
          disabled={disabled}
          onClick={() => onConfirm(proposal.action_id)}
          className="h-11 rounded bg-accent px-5 text-sm font-medium text-white transition-colors hover:bg-accent-hover disabled:opacity-50"
        >
          Yes, do it (Haan)
        </button>
        <button
          type="button"
          data-testid="confirm-nahi"
          disabled={disabled}
          onClick={() => onCancel(proposal.action_id)}
          className="h-11 rounded border border-line-strong bg-surface px-5 text-sm font-medium text-fg transition-colors hover:bg-sunken disabled:opacity-50"
        >
          No (Nahi)
        </button>
      </div>
    </section>
  );
}
