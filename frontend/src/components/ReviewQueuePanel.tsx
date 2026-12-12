import type { ReviewQueueItem, Role } from "@/lib/types";

interface ReviewQueuePanelProps {
  role: Role;
  items: ReviewQueueItem[];
  onApprove: (itemId: string) => void;
  onReject: (itemId: string) => void;
}

const REVIEW_ITEM_LABELS: Record<ReviewQueueItem["item_type"], string> = {
  field_voice_note: "Field note",
  pr_capability_update: "Connector change from a PR",
  repo_sync: "Repo code sync",
};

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
      aria-labelledby="review-title"
      className="border border-line bg-surface"
    >
      <div className="border-b border-line px-4 py-3">
        <h2 id="review-title" className="text-base font-semibold">
          Review queue
        </h2>
        <p className="mt-0.5 text-xs text-fg-muted">
          Sutra won&apos;t use field notes, PR changes or repo syncs until a security lead approves them.
          {canApprove ? " You can approve." : ""}
        </p>
      </div>

      {items.length === 0 ? (
        <p className="p-4 text-sm text-fg-muted">Nothing waiting.</p>
      ) : (
        <ul>
          {items.map((item) => {
            const text = String(
              item.payload?.note_text ?? item.payload?.summary ?? "Pending knowledge-base item"
            );
            return (
              <li
                key={item.id}
                data-testid={`review-item-${item.id}`}
                className="border-b border-line px-4 py-3 text-sm last:border-b-0"
              >
                <div className="flex flex-wrap items-center justify-between gap-2 text-xs">
                  <span className="font-medium">
                    {REVIEW_ITEM_LABELS[item.item_type] ?? "Knowledge-base change"}
                  </span>
                  <span className="text-fg-muted">
                    {item.status} · trust {(item.trust_score * 100).toFixed(0)}%
                  </span>
                </div>
                <p className="mt-1.5">{text}</p>
                <p className="mt-1 text-xs text-fg-subtle">
                  From {item.submitted_by} ({item.source_role.replaceAll("_", " ")})
                </p>
                {item.status === "pending" && canApprove && (
                  <div className="mt-3 flex flex-wrap gap-2">
                    <button
                      type="button"
                      data-testid={`approve-review-${item.id}`}
                      onClick={() => onApprove(item.id)}
                      className="rounded bg-accent px-3 py-1.5 text-sm font-medium text-white hover:bg-accent-hover"
                    >
                      Approve
                    </button>
                    <button
                      type="button"
                      data-testid={`reject-review-${item.id}`}
                      onClick={() => onReject(item.id)}
                      className="rounded border border-line-strong px-3 py-1.5 text-sm hover:bg-sunken"
                    >
                      Reject
                    </button>
                  </div>
                )}
              </li>
            );
          })}
        </ul>
      )}
    </section>
  );
}
