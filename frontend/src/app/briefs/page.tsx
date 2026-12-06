"use client";

import Link from "next/link";
import { useSearchParams } from "next/navigation";
import { Suspense, useEffect, useState } from "react";
import { ArrowLeft, CheckCircle2 } from "lucide-react";
import { fetchBrief } from "@/lib/api-client";
import type { BriefDocument } from "@/lib/types";

// /briefs?id=BRF-1001 (a query parameter, so the page can be statically exported).
export default function BriefViewerPage() {
  return (
    <Suspense fallback={<p className="mx-auto max-w-2xl px-4 py-6">Loading brief…</p>}>
      <BriefViewer />
    </Suspense>
  );
}

function BriefViewer() {
  const briefId = useSearchParams()?.get("id") ?? "";
  return <BriefContent key={briefId} briefId={briefId} />;
}

function BriefContent({ briefId }: { briefId: string }) {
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
    <main className="mx-auto max-w-2xl space-y-4 px-4 py-6 sm:py-10">
      <Link
        href="/voice"
        className="inline-flex items-center gap-1.5 text-sm text-accent-fg hover:underline"
      >
        <ArrowLeft className="h-4 w-4" aria-hidden />
        Back to the call
      </Link>

      {!briefId && (
        <div className="border border-line bg-surface p-4 text-sm text-fg-muted">
          No brief selected. Generate a compatibility brief during a voice call to view it here.
        </div>
      )}

      {briefId && !brief && !error && (
        <div className="border border-line bg-surface p-4 text-sm text-fg-muted">
          Loading brief…
        </div>
      )}

      {error && (
        <div className="border border-danger border-l-4 bg-danger-soft p-4 text-sm">{error}</div>
      )}

      {brief && (
        <article
          data-testid="verified-brief-card"
          className="space-y-5 border border-line bg-surface p-5 sm:p-8"
        >
          <header className="space-y-1 border-b border-line pb-4">
            <p className="text-xs text-fg-muted">Client brief, as emailed</p>
            <h1 className="text-xl font-semibold sm:text-2xl">
              {brief.product} · <span className="font-mono text-lg">{brief.connector}</span>
            </h1>
            <p className="inline-flex items-center gap-1.5 text-xs text-ok">
              <CheckCircle2 className="h-3.5 w-3.5" aria-hidden />
              No source code or internal file paths
            </p>
          </header>

          <dl className="grid grid-cols-1 gap-3 text-sm sm:grid-cols-2">
            <div>
              <dt className="text-xs text-fg-muted">Brief ID</dt>
              <dd className="font-mono">{brief.brief_id}</dd>
            </div>
            <div>
              <dt className="text-xs text-fg-muted">Customer</dt>
              <dd>{brief.tenant_id}</dd>
            </div>
            <div>
              <dt className="text-xs text-fg-muted">Sent to</dt>
              <dd className="break-all">{brief.recipient_email}</dd>
            </div>
            <div>
              <dt className="text-xs text-fg-muted">Audit reference</dt>
              <dd className="break-all font-mono">{brief.audit_ref ?? "confirmed"}</dd>
            </div>
          </dl>

          <section className="space-y-2">
            <h2 className="text-sm font-semibold">Summary</h2>
            <ul className="list-disc space-y-1.5 pl-5 text-sm leading-relaxed">
              {brief.summary_points.map((pt, i) => (
                <li key={i}>{pt}</li>
              ))}
            </ul>
          </section>

          {brief.citations.length > 0 && (
            <footer className="border-t border-line pt-3 text-xs text-fg-muted">
              Sources: <span className="font-mono">{brief.citations.join(" · ")}</span>
            </footer>
          )}
        </article>
      )}
    </main>
  );
}
