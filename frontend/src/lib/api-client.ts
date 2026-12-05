import type {
  BriefDocument,
  CapabilityItem,
  DriftAlertItem,
  HudMetrics,
  RepoSyncStatus,
  ReviewQueueItem,
  Role,
} from "./types";

export const BACKEND_URL =
  process.env.NEXT_PUBLIC_BACKEND_URL ?? "http://127.0.0.1:8000";

export const WS_URL =
  process.env.NEXT_PUBLIC_WS_URL ?? "ws://127.0.0.1:8000";

// Server-issued sessions: the server checks the persona against its allowlist, mints a
// unique user id and signs a short-lived token. Roles are never sent as plain headers.
const ACCESS_CODE_KEY = "sutra_access_code";
const sessions = new Map<Role, Promise<string>>();

export class AccessCodeRequiredError extends Error {}

async function requestSession(role: Role, accessCode: string | null): Promise<Response> {
  return fetch(`${BACKEND_URL}/api/session`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ role, access_code: accessCode }),
  });
}

async function createSession(role: Role): Promise<string> {
  const stored = typeof window !== "undefined" ? window.sessionStorage.getItem(ACCESS_CODE_KEY) : null;
  let resp = await requestSession(role, stored);
  if (resp.status === 401 && typeof window !== "undefined") {
    // Hosted demo: ask the reviewer once per tab for the access code.
    const code = window.prompt("Reviewer access code for the live Sutra demo:");
    if (!code) throw new AccessCodeRequiredError("Access code required");
    window.sessionStorage.setItem(ACCESS_CODE_KEY, code.trim());
    resp = await requestSession(role, code.trim());
  }
  if (resp.status === 401) throw new AccessCodeRequiredError("Access code rejected");
  if (!resp.ok) throw new Error(`Session request failed: ${resp.status}`);
  const data = (await resp.json()) as { token: string };
  return data.token;
}

export function getSessionToken(role: Role): Promise<string> {
  let pending = sessions.get(role);
  if (!pending) {
    pending = createSession(role);
    pending.catch(() => sessions.delete(role));
    sessions.set(role, pending);
  }
  return pending;
}

async function roleHeaders(role: Role): Promise<Record<string, string>> {
  return {
    "Content-Type": "application/json",
    Authorization: `Bearer ${await getSessionToken(role)}`,
  };
}

export async function fetchCapabilities(
  role: Role,
  product: string,
  connector: string
): Promise<{
  product: string;
  connector: string;
  can_view_code_provenance: boolean;
  items: CapabilityItem[];
}> {
  const params = new URLSearchParams({ product, connector });
  const resp = await fetch(
    `${BACKEND_URL}/api/console/capabilities?${params.toString()}`,
    { headers: await roleHeaders(role) }
  );
  if (!resp.ok) {
    throw new Error(`Failed to fetch capabilities: ${resp.status}`);
  }
  return resp.json();
}

export async function fetchDriftAlerts(role: Role): Promise<{
  forbidden: boolean;
  items: DriftAlertItem[];
}> {
  const resp = await fetch(`${BACKEND_URL}/api/console/drift`, {
    headers: await roleHeaders(role),
  });
  if (resp.status === 403) {
    return { forbidden: true, items: [] };
  }
  if (!resp.ok) {
    throw new Error(`Failed to fetch drift alerts: ${resp.status}`);
  }
  const data = await resp.json();
  return { forbidden: false, items: data.items ?? [] };
}

export async function fixDriftAlert(
  role: Role,
  alertId: string
): Promise<{ id: string; status: string }> {
  const resp = await fetch(`${BACKEND_URL}/api/console/drift/${alertId}/fix`, {
    method: "POST",
    headers: await roleHeaders(role),
  });
  if (!resp.ok) {
    throw new Error(`Fix drift failed: ${resp.status}`);
  }
  return resp.json();
}

export async function ignoreDriftAlert(
  role: Role,
  alertId: string
): Promise<{ id: string; status: string }> {
  const resp = await fetch(
    `${BACKEND_URL}/api/console/drift/${alertId}/ignore`,
    {
      method: "POST",
      headers: await roleHeaders(role),
    }
  );
  if (!resp.ok) {
    throw new Error(`Ignore drift failed: ${resp.status}`);
  }
  return resp.json();
}

export async function fetchReviewQueue(
  role: Role
): Promise<ReviewQueueItem[]> {
  const resp = await fetch(`${BACKEND_URL}/api/console/review-queue`, {
    headers: await roleHeaders(role),
  });
  if (!resp.ok) {
    throw new Error(`Failed to fetch review queue: ${resp.status}`);
  }
  const data = await resp.json();
  return data.items ?? [];
}

export async function approveReviewItem(
  role: Role,
  itemId: string
): Promise<void> {
  const resp = await fetch(
    `${BACKEND_URL}/api/console/review-queue/${itemId}/approve`,
    {
      method: "POST",
      headers: await roleHeaders(role),
    }
  );
  if (!resp.ok) {
    throw new Error(`Approve failed: ${resp.status}`);
  }
}

export async function rejectReviewItem(
  role: Role,
  itemId: string
): Promise<void> {
  const resp = await fetch(
    `${BACKEND_URL}/api/console/review-queue/${itemId}/reject`,
    {
      method: "POST",
      headers: await roleHeaders(role),
    }
  );
  if (!resp.ok) {
    throw new Error(`Reject failed: ${resp.status}`);
  }
}

export async function fetchMetricsHud(role: Role): Promise<HudMetrics> {
  const resp = await fetch(`${BACKEND_URL}/api/console/metrics`, {
    headers: await roleHeaders(role),
  });
  if (!resp.ok) {
    throw new Error(`Metrics fetch failed: ${resp.status}`);
  }
  return resp.json();
}

export async function fetchBrief(briefId: string): Promise<BriefDocument> {
  const resp = await fetch(`${BACKEND_URL}/api/briefs/${briefId}`);
  if (!resp.ok) {
    throw new Error(`Brief not found: ${resp.status}`);
  }
  return resp.json();
}

export async function triggerPrWebhook(payload: {
  pr_number: number;
  commit_sha: string;
  connector: string;
  code_path: string;
  doc_path: string;
  diff_text: string;
  doc_excerpt: string;
}): Promise<Record<string, unknown>> {
  const resp = await fetch(`${BACKEND_URL}/api/webhooks/github/pr`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(payload),
  });
  if (!resp.ok) {
    throw new Error(`Webhook simulation failed: ${resp.status}`);
  }
  return resp.json();
}

export async function fetchRepoStatus(role: Role): Promise<RepoSyncStatus> {
  const resp = await fetch(`${BACKEND_URL}/api/console/repo-status`, {
    headers: await roleHeaders(role),
  });
  if (!resp.ok) {
    throw new Error(`Failed to fetch repo status: ${resp.status}`);
  }
  return resp.json();
}

export async function syncGitHubRepo(
  role: Role,
  repoUrl: string,
  branch = "main",
  skipNetwork = false
): Promise<RepoSyncStatus> {
  const resp = await fetch(`${BACKEND_URL}/api/console/sync-repo`, {
    method: "POST",
    headers: await roleHeaders(role),
    body: JSON.stringify({
      repo_url: repoUrl,
      branch,
      skip_network: skipNetwork,
    }),
  });
  if (!resp.ok) {
    const errBody = await resp.json().catch(() => ({}));
    throw new Error(errBody.detail ?? `Repo sync failed: ${resp.status}`);
  }
  return resp.json();
}

export async function triggerNativeGitHubPrWebhook(payload: {
  prNumber: number;
  commitSha: string;
  repoFullName: string;
  title: string;
  diffText: string;
  docExcerpt?: string;
}): Promise<Record<string, unknown>> {
  const resp = await fetch(`${BACKEND_URL}/api/webhooks/github/pr`, {
    method: "POST",
    headers: {
      "Content-Type": "application/json",
      "X-GitHub-Event": "pull_request",
    },
    body: JSON.stringify({
      action: "closed",
      number: payload.prNumber,
      pull_request: {
        number: payload.prNumber,
        merged: true,
        merge_commit_sha: payload.commitSha,
        title: payload.title,
        diff_url: `https://github.com/${payload.repoFullName}/pull/${payload.prNumber}.diff`,
      },
      repository: {
        full_name: payload.repoFullName,
      },
      diff_text: payload.diffText,
      doc_excerpt: payload.docExcerpt ?? "",
    }),
  });
  if (!resp.ok) {
    throw new Error(`Native GitHub PR webhook failed: ${resp.status}`);
  }
  return resp.json();
}
