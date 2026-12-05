"use client";

import { useState } from "react";
import { GitBranch, Lock, RefreshCw, Webhook } from "lucide-react";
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

  return (
    <section
      data-testid="github-repo-sync-panel"
      className="rounded-xl border border-slate-800 bg-slate-900/70 p-4"
    >
      <div className="flex flex-wrap items-center justify-between gap-2">
        <div className="flex items-center gap-2">
          <GitBranch className="h-4 w-4 text-sky-400" />
          <h2 className="text-base font-semibold text-white">
            Connected GitHub Repository
          </h2>
          <span
            data-testid="connected-repo-slug"
            className="rounded-full bg-sky-500/15 px-2.5 py-0.5 text-xs font-medium text-sky-300"
          >
            {status?.repo_slug ?? "openbao/openbao"}
          </span>
        </div>
        <span className="font-mono text-[11px] text-slate-400">
          Webhook: {status?.webhook_endpoint ?? "/api/webhooks/github/pr"} ·{" "}
          {status?.capabilities_count ?? 0} caps ·{" "}
          {status?.codeowners_rules_count ?? 0} CODEOWNERS rules
        </span>
      </div>

      {canSync ? (
        <div className="mt-3 flex flex-wrap items-center gap-2">
          <input
            type="url"
            aria-label="GitHub Repository URL"
            data-testid="github-repo-url-input"
            value={repoUrl}
            onChange={(e) => setRepoUrl(e.target.value)}
            placeholder="https://github.com/owner/repo"
            className="min-w-[260px] flex-1 rounded-lg border border-slate-700 bg-slate-950 px-3 py-1.5 text-xs text-slate-100 placeholder:text-slate-500 focus:border-sky-500 focus:outline-none"
          />
          <button
            type="button"
            data-testid="sync-repo-btn"
            disabled={syncing}
            onClick={() => void onSyncRepo(repoUrl, "main")}
            className="inline-flex items-center gap-1.5 rounded-lg bg-sky-600 px-3 py-1.5 text-xs font-medium text-white hover:bg-sky-500 disabled:opacity-50"
          >
            <RefreshCw className={`h-3.5 w-3.5 ${syncing ? "animate-spin" : ""}`} />
            {syncing ? "Syncing..." : "Sync GitHub Repo"}
          </button>
          <button
            type="button"
            data-testid="native-gh-pr-btn"
            onClick={() =>
              void onSendNativePrWebhook(status?.repo_slug ?? "openbao/openbao")
            }
            className="inline-flex items-center gap-1.5 rounded-lg border border-emerald-500/40 bg-emerald-500/10 px-3 py-1.5 text-xs font-medium text-emerald-300 hover:bg-emerald-500/20"
          >
            <Webhook className="h-3.5 w-3.5" />
            Send Native GitHub PR Webhook
          </button>
        </div>
      ) : (
        <div
          data-testid="repo-sync-locked-banner"
          className="mt-3 flex items-center gap-2 rounded-lg border border-slate-800 bg-slate-950/70 p-2.5 text-xs text-slate-400"
        >
          <Lock className="h-4 w-4 text-rose-400" />
          <span>
            Restricted (HTTP 403): Syncing repositories and triggering GitHub
            webhooks require Core Dev or Security Lead role.
          </span>
        </div>
      )}

      {status?.last_synced_at && (
        <p className="mt-2 text-[11px] text-slate-400">
          Last synced: {status.last_synced_at}
          {status.local_path ? ` · Source path: ${status.local_path}` : ""}
        </p>
      )}
    </section>
  );
}
