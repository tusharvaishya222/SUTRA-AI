"use client";

import Link from "next/link";
import { useSearchParams } from "next/navigation";
import { Suspense, useEffect, useState } from "react";
import { ArrowLeft, CheckCircle2, ShieldCheck } from "lucide-react";
import { fetchBrief } from "@/lib/api-client";
import type { BriefDocument } from "@/lib/types";

// /briefs?id=BRF-1001 (a query parameter, so the page can be statically exported).
export default function BriefViewerPage() {
  return (
    <Suspense fallback={null}>
      <BriefViewer />
    </Suspense>
  );
}

function BriefViewer() {
  const briefId = useSearchParams()?.get("id") ?? "";
  const [brief, setBrief] = useState<BriefDocument | null>(null);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    if (!briefId) return;
    fetchBrief(briefId)
      .then(setBrief)
      .catch((err: unknown) =>
        setError(err instanceof Error ? err.message : "Failed to load brief")
      );
  }, [briefId]);

  return (
    <main className="mx-auto max-w-2xl space-y-5 p-6 text-slate-100">
      <Link
        href="/voice"
        className="inline-flex items-center gap-1.5 text-xs text-sky-400 hover:text-sky-300"
      >
        <ArrowLeft className="h-3.5 w-3.5" />
        Back to Sutra Voice
      </Link>

      {error && (
        <div className="rounded-xl border border-rose-500/40 bg-rose-950/30 p-4 text-sm text-rose-200">
          {error}
        </div>
      )}

      {brief && (
        <article
          data-testid="verified-brief-card"
          className="space-y-4 rounded-2xl border border-slate-800 bg-slate-900 p-6 shadow"
        >
          <div className="flex flex-wrap items-center justify-between gap-2 border-b border-slate-800 pb-4">
            <div>
              <p className="text-xs font-semibold uppercase tracking-wide text-emerald-400">
                Verified Client Compatibility Brief
              </p>
              <h1 className="text-xl font-bold text-white">
                {brief.product} · {brief.connector}
              </h1>
            </div>
            <span className="inline-flex items-center gap-1 rounded-full bg-emerald-500/15 px-3 py-1 text-xs font-medium text-emerald-300">
              <ShieldCheck className="h-3.5 w-3.5" />
              DLP Verified · Zero Raw Code
            </span>
          </div>

          <dl className="grid grid-cols-2 gap-3 text-xs">
            <div>
              <dt className="text-slate-400">Brief ID</dt>
              <dd className="font-mono text-slate-200">{brief.brief_id}</dd>
            </div>
            <div>
              <dt className="text-slate-400">Tenant</dt>
              <dd className="text-slate-200">{brief.tenant_id}</dd>
            </div>
            <div>
              <dt className="text-slate-400">Recipient</dt>
              <dd className="text-slate-200">{brief.recipient_email}</dd>
            </div>
            <div>
              <dt className="text-slate-400">Audit Ref</dt>
              <dd className="font-mono text-slate-200">{brief.audit_ref ?? "confirmed"}</dd>
            </div>
          </dl>

          <div className="space-y-2">
            <h2 className="text-xs font-semibold uppercase text-slate-400">
              Verified Summary
            </h2>
            <ul className="space-y-1.5 text-sm text-slate-200">
              {brief.summary_points.map((pt, i) => (
                <li key={i} className="flex items-start gap-2">
                  <CheckCircle2 className="mt-0.5 h-4 w-4 shrink-0 text-emerald-400" />
                  <span>{pt}</span>
                </li>
              ))}
            </ul>
          </div>

          {brief.citations.length > 0 && (
            <div className="border-t border-slate-800 pt-3 text-xs text-slate-400">
              <strong>Role-Safe Proof:</strong> {brief.citations.join(" · ")}
            </div>
          )}
        </article>
      )}
    </main>
  );
}
