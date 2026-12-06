"use client";

import { useState } from "react";
import { RefreshCw } from "lucide-react";
import type { RepoSyncStatus, Role } from "@/lib/types";

interface GitHubRepoSyncPanelProps {
  role: Role;
  status: RepoSyncStatus | null;
  syncing: boolean;
  onSyncRepo: (repoUrl: string, branch: string) => Promise<void>;
  onSendNativePrWebhook: (repoFullName: string) => Promise<void>;
}

export function GitHubRepoSyncPanel({
  role,
  status,
  syncing,
  onSyncRepo,
  onSendNativePrWebhook,
}: GitHubRepoSyncPanelProps) {
  const [repoUrl, setRepoUrl] = useState<string>(
    status?.repo_url ?? "https://github.com/openbao/openbao.git"
  );
  const canSync = role === "core_dev" || role === "security_lead";
  const pinned = status?.pinned === true;

  return (
    <section
      data-testid="github-repo-sync-panel"
      aria-labelledby="repo-title"
      className="border border-line bg-surface"
    >
      <div className="border-b border-line px-4 py-3">
        <h2 id="repo-title" className="text-base font-semibold">
          Source repository
        </h2>
        <p className="mt-0.5 text-xs text-fg-muted">
          <span data-testid="connected-repo-slug" className="font-mono text-fg">
            {status?.repo_slug ?? "openbao/openbao"}
          </span>{" "}
          · {status?.capabilities_count ?? 0} capabilities · {status?.codeowners_rules_count ?? 0}{" "}
          code-owner rules
        </p>
      </div>

      <div className="space-y-3 p-4 text-sm">
        {canSync ? (
          <>
            <label className="block">
              <span className="mb-1 block text-xs text-fg-muted">Repository URL</span>
              <input
                type="url"
                aria-label="GitHub Repository URL"
                data-testid="github-repo-url-input"
                value={pinned ? (status?.repo_url ?? repoUrl) : repoUrl}
                readOnly={pinned}
                onChange={(e) => setRepoUrl(e.target.value)}
                placeholder="https://github.com/owner/repo"
                className={`w-full min-w-0 rounded border border-line-strong px-2.5 py-1.5 font-mono text-xs focus:border-accent focus:outline-none ${
                  pinned ? "bg-sunken text-fg-muted" : "bg-surface"
                }`}
              />
            </label>
            {pinned && (
              <p data-testid="repo-pinned-note" className="text-xs text-fg-muted">
                This shared demo stays on openbao/openbao. Run Sutra locally to sync another
                repository.
              </p>
            )}
            <div className="flex flex-wrap gap-2">
              <button
                type="button"
                data-testid="sync-repo-btn"
                disabled={syncing}
                onClick={() => void onSyncRepo(pinned ? (status?.repo_url ?? repoUrl) : repoUrl, "main")}
                className="inline-flex items-center gap-1.5 rounded bg-accent px-3 py-1.5 text-sm font-medium text-white hover:bg-accent-hover disabled:opacity-50"
              >
                <RefreshCw className={`h-3.5 w-3.5 ${syncing ? "animate-spin" : ""}`} aria-hidden />
                {syncing ? "Syncing…" : "Re-sync"}
              </button>
              <button
                type="button"
                data-testid="native-gh-pr-btn"
                onClick={() =>
                  void onSendNativePrWebhook(status?.repo_slug ?? "openbao/openbao")
                }
                className="rounded border border-line-strong px-3 py-1.5 text-sm hover:bg-sunken"
              >
                Test with a made-up PR
              </button>
            </div>
          </>
        ) : (
          <p data-testid="repo-sync-locked-banner" className="text-fg-muted">
            Only core developers and security leads can re-sync or test webhooks.
          </p>
        )}

        {status?.last_synced_at && (
          <p className="break-all text-xs text-fg-subtle">
            Last synced {status.last_synced_at}
            {status.webhook_endpoint ? ` · webhook ${status.webhook_endpoint}` : ""}
          </p>
        )}
      </div>
    </section>
  );
}
