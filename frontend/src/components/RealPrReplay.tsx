"use client";

import { useEffect, useState } from "react";
import { ExternalLink } from "lucide-react";
import type { RealPr, RealPrReplayResult, ReplayVerdict } from "@/lib/types";

interface RealPrReplayProps {
  prs: RealPr[];
  detector: "rules" | "gemini";
  onReplay: (commitSha: string) => Promise<RealPrReplayResult>;
}

const VERDICT_TEXT: Record<ReplayVerdict, { label: string; good: boolean }> = {
  caught: { label: "Sutra caught it", good: true },
  correctly_clear: { label: "Sutra correctly found no drift", good: true },
  missed: { label: "Sutra missed it", good: false },
  false_alarm: { label: "False alarm: Sutra flagged drift the reviewer didn't", good: false },
};

const CATEGORY_TEXT: Record<string, string> = {
  docs_lagged: "docs came later",
  never_documented: "never documented",
  synced: "docs updated in the same PR",
  synced_within_7d: "docs updated within a week",
  bugfix_matches_docs: "bug fix, docs already right",
  refactor: "internal change",
};

function optionLabel(pr: RealPr) {
  const num = pr.pr_number ? `#${pr.pr_number}` : pr.short_sha;
  const subject = pr.subject.replace(/\s*\(#?\d+\)\s*$/, "").replace(/\s*\(openbao-security#\d+\)\s*$/, "");
  return `${num} · ${pr.area} · ${subject}`;
}

export function RealPrReplay({ prs, detector, onReplay }: RealPrReplayProps) {
  const [selected, setSelected] = useState<string>("");
  const [running, setRunning] = useState(false);
  const [result, setResult] = useState<RealPrReplayResult | null>(null);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    if (!selected && prs.length > 0) setSelected(prs[0].commit_sha);
  }, [prs, selected]);

  if (prs.length === 0) return null;

  const drifted = prs.filter((p) => p.expected_drift);
  const clean = prs.filter((p) => !p.expected_drift);
  const pr = prs.find((p) => p.commit_sha === selected);
  const verdict = result && result.pr.commit_sha === selected ? result : null;
  const detectorName = detector === "gemini" ? "Gemini" : "offline rules";

  const run = async () => {
    if (!selected) return;
    setRunning(true);
    setError(null);
    try {
      setResult(await onReplay(selected));
    } catch (err) {
      setError(err instanceof Error ? err.message : "Replay failed");
    } finally {
      setRunning(false);
    }
  };

  return (
    <div data-testid="real-pr-replay" className="border-b border-line bg-sunken px-4 py-3">
      <label htmlFor="real-pr-select" className="text-sm font-medium">
        Re-check a real merged OpenBao PR
      </label>
      <p className="mt-0.5 text-xs text-fg-muted">
        {prs.length} merged openbao/openbao PRs, each labelled by a person from the git history.
        Sutra runs its drift check on the stored diff. Read-only: nothing is posted to GitHub.
      </p>
      <div className="mt-2 flex flex-col gap-2 sm:flex-row">
        <select
          id="real-pr-select"
          data-testid="real-pr-select"
          value={selected}
          onChange={(e) => setSelected(e.target.value)}
          className="min-w-0 flex-1 rounded border border-line-strong bg-surface px-2 py-1.5 text-sm"
        >
          <optgroup label={`Docs drifted (${drifted.length})`}>
            {drifted.map((p) => (
              <option key={p.commit_sha} value={p.commit_sha}>
                {optionLabel(p)}
              </option>
            ))}
          </optgroup>
          <optgroup label={`Docs in sync (${clean.length})`}>
            {clean.map((p) => (
              <option key={p.commit_sha} value={p.commit_sha}>
                {optionLabel(p)}
              </option>
            ))}
          </optgroup>
        </select>
        <button
          type="button"
          data-testid="replay-real-pr-btn"
          onClick={() => void run()}
          disabled={running || !selected}
          className="shrink-0 rounded bg-accent px-3 py-1.5 text-sm font-medium text-white hover:bg-accent-hover disabled:opacity-50"
        >
          {running ? "Checking…" : "Run drift check"}
        </button>
      </div>

      {pr && (
        <div className="mt-3 space-y-1.5 text-sm">
          <a
            href={pr.commit_url}
            target="_blank"
            rel="noreferrer"
            className="inline-flex items-center gap-1 font-medium text-accent-fg hover:underline"
          >
            {pr.subject}
            <ExternalLink className="h-3.5 w-3.5" aria-hidden />
          </a>
          <p className="text-xs text-fg-muted">
            Merged {pr.merged} · <span className="font-mono">{pr.short_sha}</span>
          </p>
          <p>
            <span className="text-fg-muted">Reviewer&apos;s label: </span>
            {pr.expected_drift ? "Docs drifted" : "No drift"}
            {CATEGORY_TEXT[pr.category] ? ` (${CATEGORY_TEXT[pr.category]})` : ""}. {pr.evidence}
          </p>
          {verdict && (
            <div
              data-testid="replay-result"
              data-verdict={verdict.verdict}
              role="status"
              className={`mt-2 border-l-4 bg-surface px-3 py-2 ${
                VERDICT_TEXT[verdict.verdict].good ? "border-l-ok" : "border-l-warn-edge"
              }`}
            >
              <p className="font-medium">{VERDICT_TEXT[verdict.verdict].label}</p>
              <p className="text-xs text-fg-muted">
                Sutra ({detectorName}): {verdict.drift_detected ? "drift found" : "no drift found"}.{" "}
                {verdict.reason}
              </p>
            </div>
          )}
          {error && <p className="text-xs text-danger">{error}</p>}
        </div>
      )}
    </div>
  );
}
