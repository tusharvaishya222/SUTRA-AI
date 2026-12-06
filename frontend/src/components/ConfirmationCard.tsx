"use client";

import { useEffect, useState } from "react";
import { Pencil, Plus, X } from "lucide-react";
import type { ActionProposalEvent, BriefPreview } from "@/lib/types";

const MAX_POINTS = 6;
const MAX_POINT_CHARS = 400;

interface ConfirmationCardProps {
  proposal: ActionProposalEvent;
  onConfirm: (actionId: string) => void;
  onCancel: (actionId: string) => void;
  /** Client briefs only: hold the brief on the server and open the editor. */
  onEdit?: (actionId: string) => void;
  /** Save the edited points, or null to keep the original text. */
  onSaveEdit?: (actionId: string, points: string[] | null) => void;
  editing?: boolean;
  editError?: string | null;
  disabled?: boolean;
}

export function ConfirmationCard({
  proposal,
  onConfirm,
  onCancel,
  onEdit,
  onSaveEdit,
  editing = false,
  editError = null,
  disabled = false,
}: ConfirmationCardProps) {
  const preview = proposal.action_type === "send_compat_brief" ? proposal.preview : null;
  const [draft, setDraft] = useState<string[]>([]);
  const [saving, setSaving] = useState(false);

  useEffect(() => {
    if (editing && preview) setDraft(preview.summary_points.length ? preview.summary_points : [""]);
    setSaving(false);
    // Re-seed only when an edit opens for a (new) proposal.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [editing, proposal.action_id]);

  useEffect(() => {
    if (editError) setSaving(false);
  }, [editError]);

  const cleaned = draft.map((p) => p.trim()).filter(Boolean);
  const canSave = !saving && cleaned.length > 0;

  return (
    <section
      data-testid="confirmation-card"
      aria-label="Sutra is waiting for your approval"
      className="border border-warn-edge border-l-4 bg-warn-soft p-4"
    >
      <p className="text-xs font-medium text-warn">
        {editing ? "Editing the brief. Nothing is sent while you edit." : "Waiting for your yes"}
      </p>
      <p className="mt-1 text-base font-medium leading-snug text-fg">{proposal.readback_text}</p>

      {preview && (
        <BriefBlock
          preview={preview}
          editing={editing}
          draft={draft}
          onDraft={setDraft}
          onEdit={onEdit && !editing && !disabled ? () => onEdit(proposal.action_id) : undefined}
        />
      )}

      {editing ? (
        <>
          <p className="mt-3 text-xs text-fg-muted">
            After you save, Sutra asks for a yes again.
          </p>
          {editError && (
            <p data-testid="brief-edit-error" role="alert" className="mt-2 text-sm text-danger">
              {editError}
            </p>
          )}
          <div className="mt-3 flex flex-col gap-2 sm:flex-row">
            <button
              type="button"
              data-testid="brief-save"
              disabled={!canSave}
              onClick={() => {
                setSaving(true);
                onSaveEdit?.(proposal.action_id, cleaned);
              }}
              className="h-11 rounded bg-accent px-5 text-sm font-medium text-white transition-colors hover:bg-accent-hover disabled:opacity-50"
            >
              {saving ? "Saving…" : "Save changes"}
            </button>
            <button
              type="button"
              data-testid="brief-discard"
              disabled={saving}
              onClick={() => {
                setSaving(true);
                onSaveEdit?.(proposal.action_id, null);
              }}
              className="h-11 rounded border border-line-strong bg-surface px-5 text-sm font-medium text-fg transition-colors hover:bg-sunken disabled:opacity-50"
            >
              Discard edits
            </button>
          </div>
        </>
      ) : (
        <>
          <p className="mt-3 text-xs text-fg-muted">
            Say “Haan” (yes) to go ahead, or “Nahi” (no) to cancel.
          </p>
          <div className="mt-3 flex flex-col gap-2 sm:flex-row">
            <button
              type="button"
              data-testid="confirm-haan"
              disabled={disabled}
              onClick={() => onConfirm(proposal.action_id)}
              className="h-11 rounded bg-accent px-5 text-sm font-medium text-white transition-colors hover:bg-accent-hover disabled:opacity-50"
            >
              {preview ? "Yes, send it (Haan)" : "Yes, do it (Haan)"}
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
        </>
      )}
    </section>
  );
}

function BriefBlock({
  preview,
  editing,
  draft,
  onDraft,
  onEdit,
}: {
  preview: BriefPreview;
  editing: boolean;
  draft: string[];
  onDraft: (next: string[]) => void;
  onEdit?: () => void;
}) {
  return (
    <div data-testid="brief-preview" className="mt-3 border border-line bg-surface p-3">
      <div className="flex items-start justify-between gap-3">
        <div className="min-w-0">
          <p className="text-sm font-semibold text-fg">Client brief</p>
          <p className="mt-0.5 break-all text-xs text-fg-muted">
            To <span data-testid="brief-recipient" className="text-fg">{preview.recipient_email}</span>
            {preview.stage_target_version && (
              <>
                {" · "}also stages {preview.connector} {preview.stage_target_version} on their
                staging system
              </>
            )}
          </p>
        </div>
        {onEdit && (
          <button
            type="button"
            data-testid="brief-edit"
            onClick={onEdit}
            className="inline-flex h-9 shrink-0 items-center gap-1.5 rounded border border-line-strong bg-surface px-3 text-sm font-medium text-fg transition-colors hover:bg-sunken"
          >
            <Pencil aria-hidden className="h-3.5 w-3.5" />
            Edit
          </button>
        )}
      </div>

      {editing ? (
        <div className="mt-3 space-y-2">
          {draft.map((point, i) => (
            <div key={i} className="flex items-start gap-2">
              <label className="sr-only" htmlFor={`brief-point-${i}`}>
                Point {i + 1}
              </label>
              <textarea
                id={`brief-point-${i}`}
                data-testid={`brief-point-${i}`}
                value={point}
                maxLength={MAX_POINT_CHARS}
                rows={3}
                onChange={(e) => onDraft(draft.map((p, j) => (j === i ? e.target.value : p)))}
                className="min-h-[44px] w-full resize-y rounded border border-line-strong bg-surface px-3 py-2 text-sm text-fg focus:border-accent focus:outline-none"
              />
              <button
                type="button"
                aria-label={`Remove point ${i + 1}`}
                disabled={draft.length <= 1}
                onClick={() => onDraft(draft.filter((_, j) => j !== i))}
                className="mt-1 inline-flex h-9 w-9 shrink-0 items-center justify-center rounded text-fg-muted hover:bg-sunken disabled:opacity-30"
              >
                <X aria-hidden className="h-4 w-4" />
              </button>
            </div>
          ))}
          {draft.length < MAX_POINTS && (
            <button
              type="button"
              data-testid="brief-add-point"
              onClick={() => onDraft([...draft, ""])}
              className="inline-flex h-9 items-center gap-1.5 text-sm font-medium text-accent-fg hover:underline"
            >
              <Plus aria-hidden className="h-4 w-4" />
              Add a point
            </button>
          )}
        </div>
      ) : (
        <ul data-testid="brief-points" className="mt-2 list-disc space-y-1 pl-5 text-sm text-fg">
          {preview.summary_points.map((p, i) => (
            <li key={i}>{p}</li>
          ))}
        </ul>
      )}

      {preview.citations.length > 0 && (
        <div className="mt-3 flex flex-wrap items-center gap-1.5">
          <span className="text-xs text-fg-muted">Sources</span>
          {preview.citations.map((c) => (
            <span key={c} className="border border-line bg-sunken px-1.5 py-0.5 font-mono text-xs text-fg">
              {c}
            </span>
          ))}
        </div>
      )}
    </div>
  );
}
