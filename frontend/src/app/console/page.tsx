"use client";

import { useCallback, useEffect, useState } from "react";
import { CapabilityMatrixTable } from "@/components/CapabilityMatrixTable";
import { DriftAlertsPanel } from "@/components/DriftAlertsPanel";
import { GitHubRepoSyncPanel } from "@/components/GitHubRepoSyncPanel";
import { LiveMetricsHud } from "@/components/LiveMetricsHud";
import { RealPrReplay } from "@/components/RealPrReplay";
import { ReviewQueuePanel } from "@/components/ReviewQueuePanel";
import { RoleSwitcherBanner } from "@/components/RoleSwitcherBanner";
import {
  approveReviewItem,
  fetchCapabilities,
  fetchDriftAlerts,
  fetchMetricsHud,
  fetchRealPrs,
  fetchRepoStatus,
  fetchReviewQueue,
  fixDriftAlert,
  ignoreDriftAlert,
  rejectReviewItem,
  replayRealPr,
  syncGitHubRepo,
  sendSampleWebhook,
} from "@/lib/api-client";
import type {
  CapabilityItem,
  DriftAlertItem,
  HudMetrics,
  RealPr,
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
  const [realPrs, setRealPrs] = useState<RealPr[]>([]);
  const [detector, setDetector] = useState<"rules" | "gemini">("rules");

  useEffect(() => {
    fetchRealPrs(role)
      .then((data) => {
        setRealPrs(data.items);
        setDetector(data.detector);
      })
      .catch(() => setRealPrs([]));
  }, [role]);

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

  const handleReplay = async (commitSha: string) => {
    const result = await replayRealPr(role, commitSha);
    await loadAll();
    return result;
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
        synced.review_item_id
          ? `Synced ${synced.repo_slug}. Its ${synced.capabilities_count} records wait in the review queue until a security lead approves them.`
          : `Synced ${synced.repo_slug} (${synced.capabilities_count} capabilities indexed).`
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
    try {
      await sendSampleWebhook(role, {
        prNumber,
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
        `Checked made-up PR #${prNumber} against ${repoFullName}. Nothing was sent to GitHub.`
      );
    } catch (err) {
      setStatusMessage(err instanceof Error ? err.message : "Sample webhook failed");
    }
    await loadAll();
  };

  return (
    <div className="min-h-screen">
      <RoleSwitcherBanner
        role={role}
        onRoleChange={setRole}
        activePage="console"
      />

      <main className="mx-auto max-w-6xl space-y-4 px-4 py-6">
        <div className="max-w-3xl">
          <h1 className="text-2xl font-semibold tracking-tight">What Sutra knows</h1>
          <p className="mt-1 text-sm text-fg-muted">
            What Sutra answers from: what each connector version supports, where the docs disagree
            with the code, and field notes waiting for approval. What you see depends on your role.
          </p>
        </div>

        {statusMessage && (
          <div
            role="status"
            className="flex items-start justify-between gap-3 border border-line border-l-4 border-l-accent bg-surface px-3 py-2 text-sm"
          >
            <span className="min-w-0 break-words">{statusMessage}</span>
            <button
              type="button"
              onClick={() => setStatusMessage(null)}
              className="shrink-0 text-xs text-fg-muted hover:text-fg"
            >
              Dismiss
            </button>
          </div>
        )}

        <div className="grid gap-4 lg:grid-cols-[minmax(0,1fr)_360px] lg:items-start">
          <div className="min-w-0 space-y-4">
            <DriftAlertsPanel
              role={role}
              forbidden={driftForbidden}
              items={driftAlerts}
              onFixDoc={async (id) => {
                try {
                  await fixDriftAlert(role, id);
                  await loadAll();
                } catch (err) {
                  setStatusMessage(err instanceof Error ? err.message : "Failed to mark drift fixed");
                }
              }}
              onIgnore={async (id) => {
                try {
                  await ignoreDriftAlert(role, id);
                  await loadAll();
                } catch (err) {
                  setStatusMessage(err instanceof Error ? err.message : "Failed to ignore drift alert");
                }
              }}
              replay={
                <RealPrReplay prs={realPrs} detector={detector} onReplay={handleReplay} />
              }
            />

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

          <div className="min-w-0 space-y-4">
            <ReviewQueuePanel
              role={role}
              items={reviewItems}
              onApprove={async (id) => {
                try {
                  await approveReviewItem(role, id);
                  setStatusMessage("Approved. Sutra uses this from now on.");
                  await loadAll();
                } catch (err) {
                  setStatusMessage(err instanceof Error ? err.message : "Failed to approve item");
                }
              }}
              onReject={async (id) => {
                try {
                  await rejectReviewItem(role, id);
                  await loadAll();
                } catch (err) {
                  setStatusMessage(err instanceof Error ? err.message : "Failed to reject item");
                }
              }}
            />

            <GitHubRepoSyncPanel
              role={role}
              status={repoStatus}
              syncing={syncingRepo}
              onSyncRepo={handleSyncRepo}
              onSendNativePrWebhook={handleNativeGitHubPr}
            />
          </div>
        </div>

        <LiveMetricsHud metrics={metrics} />
      </main>
    </div>
  );
}
