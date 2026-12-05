"use client";

import { useCallback, useEffect, useState } from "react";
import { CapabilityMatrixTable } from "@/components/CapabilityMatrixTable";
import { DriftAlertsPanel } from "@/components/DriftAlertsPanel";
import { GitHubRepoSyncPanel } from "@/components/GitHubRepoSyncPanel";
import { LiveMetricsHud } from "@/components/LiveMetricsHud";
import { ReviewQueuePanel } from "@/components/ReviewQueuePanel";
import { RoleSwitcherBanner } from "@/components/RoleSwitcherBanner";
import {
  approveReviewItem,
  fetchCapabilities,
  fetchDriftAlerts,
  fetchMetricsHud,
  fetchRepoStatus,
  fetchReviewQueue,
  fixDriftAlert,
  ignoreDriftAlert,
  rejectReviewItem,
  syncGitHubRepo,
  triggerNativeGitHubPrWebhook,
  triggerPrWebhook,
} from "@/lib/api-client";
import type {
  CapabilityItem,
  DriftAlertItem,
  HudMetrics,
  RepoSyncStatus,
  ReviewQueueItem,
  Role,
} from "@/lib/types";

export default function ConsolePage() {
  const [role, setRole] = useState<Role>("support_engineer");
  const [product, setProduct] = useState<string>("PostgreSQL 16");
  const [connector, setConnector] = useState<string>("pg-connector");
  const [canViewProv, setCanViewProv] = useState<boolean>(false);
  const [capabilities, setCapabilities] = useState<CapabilityItem[]>([]);
  const [driftForbidden, setDriftForbidden] = useState<boolean>(true);
  const [driftAlerts, setDriftAlerts] = useState<DriftAlertItem[]>([]);
  const [reviewItems, setReviewItems] = useState<ReviewQueueItem[]>([]);
  const [metrics, setMetrics] = useState<HudMetrics | null>(null);
  const [repoStatus, setRepoStatus] = useState<RepoSyncStatus | null>(null);
  const [syncingRepo, setSyncingRepo] = useState<boolean>(false);
  const [statusMessage, setStatusMessage] = useState<string | null>(null);

  const loadAll = useCallback(async () => {
    try {
      const [capData, driftData, revData, hudData, repoData] = await Promise.all([
        fetchCapabilities(role, product, connector),
        fetchDriftAlerts(role),
        fetchReviewQueue(role),
        fetchMetricsHud(role),
        fetchRepoStatus(role),
      ]);
      setCapabilities(capData.items);
      setCanViewProv(capData.can_view_code_provenance);
      setDriftForbidden(driftData.forbidden);
      setDriftAlerts(driftData.items);
      setReviewItems(revData);
      setMetrics(hudData);
      setRepoStatus(repoData);
    } catch (err) {
      setStatusMessage(err instanceof Error ? err.message : "Failed to load console data");
    }
  }, [role, product, connector]);

  useEffect(() => {
    void loadAll();
  }, [loadAll]);

  const handleSimulatePr = async () => {
    const prNumber = 950 + Math.floor(Math.random() * 400);
    await triggerPrWebhook({
      pr_number: prNumber,
      commit_sha: `openbao-${prNumber}`,
      connector: "oracle-connector",
      code_path: "internal/builtin/database/oracle/oracle.go",
      doc_path: "website/content/docs/secrets/databases/oracle.mdx",
      diff_text: [
        "diff --git a/internal/builtin/database/oracle/oracle.go b/internal/builtin/database/oracle/oracle.go",
        "--- a/internal/builtin/database/oracle/oracle.go",
        "+++ b/internal/builtin/database/oracle/oracle.go",
        "@@ -80,4 +80,6 @@",
        '-// min_version: "v3.8" for pdb_reconcile',
        '+// min_version: "v3.9" required for pdb_reconcile',
        '+if pluginVersion < "v3.9" { return fmt.Errorf("PDB reconcile requires v3.9+") }',
      ].join("\n"),
      doc_excerpt:
        "Docs claim Oracle 19c PDB reconcile works in v3.8; code gates it to v3.9.",
    });
    setStatusMessage(`Simulated OpenBao PR #${prNumber} drift check.`);
    await loadAll();
  };

  const handleSyncRepo = async (repoUrl: string, branch: string) => {
    setSyncingRepo(true);
    try {
      const synced = await syncGitHubRepo(
        role,
        repoUrl,
        branch,
        repoUrl.toLowerCase().includes("openbao/openbao")
      );
      setRepoStatus(synced);
      setStatusMessage(
        `Synced ${synced.repo_slug} (${synced.capabilities_count} capabilities indexed).`
      );
      await loadAll();
    } catch (err) {
      setStatusMessage(err instanceof Error ? err.message : "GitHub repo sync failed");
    } finally {
      setSyncingRepo(false);
    }
  };

  const handleNativeGitHubPr = async (repoFullName: string) => {
    const prNumber = 1400 + Math.floor(Math.random() * 500);
    await triggerNativeGitHubPrWebhook({
      prNumber,
      commitSha: `gh-native-${prNumber}`,
      repoFullName,
      title: `feat(oracle): gate pdb_reconcile to v3.9+ (PR #${prNumber})`,
      diffText: [
        "diff --git a/internal/builtin/database/oracle/oracle.go b/internal/builtin/database/oracle/oracle.go",
        "--- a/internal/builtin/database/oracle/oracle.go",
        "+++ b/internal/builtin/database/oracle/oracle.go",
        "@@ -90,4 +90,6 @@",
        '+// min_version: "v3.9" required for pdb_reconcile',
        '+if pluginVersion < "v3.9" { return fmt.Errorf("PDB reconcile requires v3.9+") }',
      ].join("\n"),
      docExcerpt:
        "Docs claim Oracle 19c PDB reconcile works in v3.8; PR diff gates it to v3.9.",
    });
    setStatusMessage(
      `Processed native GitHub pull_request webhook #${prNumber} from ${repoFullName}.`
    );
    await loadAll();
  };

  return (
    <div className="min-h-screen bg-slate-950 text-slate-100">
      <RoleSwitcherBanner
        role={role}
        onRoleChange={setRole}
        activePage="console"
      />

      <main className="mx-auto max-w-6xl space-y-5 p-4 md:p-6">
        {statusMessage && (
          <div className="rounded-lg border border-sky-500/40 bg-sky-950/40 px-3 py-2 text-xs text-sky-200">
            {statusMessage}
          </div>
        )}

        <GitHubRepoSyncPanel
          role={role}
          status={repoStatus}
          syncing={syncingRepo}
          onSyncRepo={handleSyncRepo}
          onSendNativePrWebhook={handleNativeGitHubPr}
        />

        <div className="grid gap-5 lg:grid-cols-3">
          <div className="lg:col-span-2">
            <CapabilityMatrixTable
              product={product}
              connector={connector}
              canViewCodeProvenance={canViewProv}
              items={capabilities}
              onProductConnectorChange={(p, c) => {
                setProduct(p);
                setConnector(c);
              }}
            />
          </div>

          <div className="space-y-5">
            <DriftAlertsPanel
              role={role}
              forbidden={driftForbidden}
              items={driftAlerts}
              onFixDoc={async (id) => {
                await fixDriftAlert(role, id);
                await loadAll();
              }}
              onIgnore={async (id) => {
                await ignoreDriftAlert(role, id);
                await loadAll();
              }}
              onSimulatePrMerge={handleSimulatePr}
            />

            <ReviewQueuePanel
              role={role}
              items={reviewItems}
              onApprove={async (id) => {
                await approveReviewItem(role, id);
                setStatusMessage(`Approved review item ${id} and promoted to live KB.`);
                await loadAll();
              }}
              onReject={async (id) => {
                await rejectReviewItem(role, id);
                await loadAll();
              }}
            />
          </div>
        </div>

        <LiveMetricsHud metrics={metrics} />
      </main>
    </div>
  );
}
