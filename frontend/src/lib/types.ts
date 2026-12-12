export type Role =
  | "support_engineer"
  | "field_se"
  | "partner_tech"
  | "l2_support"
  | "core_dev"
  | "security_lead";

export const ALL_ROLES: { value: Role; label: string }[] = [
  { value: "support_engineer", label: "Support engineer" },
  { value: "field_se", label: "Field engineer" },
  { value: "partner_tech", label: "Partner technician" },
  { value: "l2_support", label: "L2 support" },
  { value: "core_dev", label: "Core developer" },
  { value: "security_lead", label: "Security lead" },
];

/** What each role can see, in plain words (mirrors backend/app/core/acl.py). */
export const ROLE_HINTS: Record<Role, string> = {
  support_engineer: "Answers cite release notes. Source code stays hidden.",
  field_se: "Answers cite release notes. Source code stays hidden.",
  partner_tech: "Answers cite release notes. Source code stays hidden.",
  l2_support: "Also sees where the docs disagree with the code.",
  core_dev: "Also sees the source file and line, and can fix the docs.",
  security_lead: "Sees everything. Approves field notes.",
};

export interface CodeProvenance {
  repo?: string;
  file?: string;
  line?: number;
  symbol?: string;
  file_line?: string;
}

export interface CapabilityItem {
  id: string;
  product: string;
  product_version: string;
  connector: string;
  connector_version: string;
  capability_key: string;
  auth_mode: string;
  config_constraints: Record<string, unknown>;
  status: "supported" | "unsupported" | "caveated" | "deprecated";
  release_citation: string;
  trust_score: number;
  review_status: string;
  code_provenance?: CodeProvenance;
}

export interface DriftAlertItem {
  id: string;
  pr_number?: number;
  commit_sha?: string;
  connector: string;
  doc_path?: string;
  doc_claim?: string;
  summary?: string;
  code_path?: string;
  code_truth?: string;
  severity: string;
  status: "open" | "doc_fixed" | "ignored";
  detected_at: string;
}

export interface ReviewQueueItem {
  id: string;
  item_type: "pr_capability_update" | "field_voice_note" | "repo_sync";
  payload: Record<string, unknown>;
  submitted_by: string;
  source_role: string;
  trust_score: number;
  status: "pending" | "approved" | "rejected";
  reviewed_by?: string | null;
  reviewed_at?: string | null;
}

export interface HudMetrics {
  role: Role;
  total_queries: number;
  resolved_onsite_pct: number | null;
  p50_ttfa_ms: number | null;
  p95_ttfa_ms: number | null;
  p95_barge_in_cancel_ms: number | null;
  languages_supported: number;
  avg_cost_inr: number | null;
  avoided_escalation_inr: number;
  estimated_roi_multiplier: number | null;
  open_drift_alerts: number;
  pending_reviews: number;
}

export interface BriefDocument {
  brief_id: string;
  tenant_id: string;
  recipient_email: string;
  product: string;
  connector: string;
  summary_points: string[];
  citations: string[];
  created_at: string;
  audit_ref?: string;
}

/** What a client brief proposal will email, shown on the card before anyone says yes. */
export interface BriefPreview {
  recipient_email: string;
  product: string;
  connector: string;
  stage_target_version?: string | null;
  summary_points: string[];
  citations: string[];
}

export interface ActionProposalEvent {
  action_id: string;
  action_type: "stage_pack" | "send_compat_brief" | "create_rfe_ticket";
  readback_text: string;
  expires_at: string;
  preview?: BriefPreview | null;
  edited?: boolean;
  redacted?: boolean;
}

export interface VoiceTurnMessage {
  id: string;
  speaker: "user" | "agent" | "system";
  text: string;
  citations?: string[];
  provenance_dev?: string[];
  brief_url?: string;
}

export interface RepoSyncStatus {
  repo_slug: string;
  repo_url: string;
  branch: string;
  last_synced_at: string | null;
  capabilities_count: number;
  codeowners_rules_count: number;
  synced_files_count: number;
  webhook_endpoint: string;
  local_path?: string;
  /** Shared hosted demo: syncing is limited to openbao/openbao. */
  pinned?: boolean;
  /** Set after a sync of another repo: its records wait for a security lead in the review queue. */
  review_item_id?: string | null;
}

/** A hand-labelled merged openbao/openbao PR (fixtures/drift), without its diff. */
export interface RealPr {
  commit_sha: string;
  short_sha: string;
  pr_number: number;
  subject: string;
  merged: string;
  area: string;
  expected_drift: boolean;
  category: string;
  evidence: string;
  commit_url: string;
}

export type ReplayVerdict = "caught" | "missed" | "false_alarm" | "correctly_clear";

export interface RealPrReplayResult {
  pr: RealPr;
  drift_detected: boolean;
  alert_id: string | null;
  reason: string;
  model_id: string;
  verdict: ReplayVerdict;
}
