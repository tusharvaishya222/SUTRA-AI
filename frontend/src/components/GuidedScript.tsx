"use client";

import { useState } from "react";
import { Check, ChevronDown } from "lucide-react";

export interface ScriptStep {
  id: string;
  title: string;
  say: string;
  meaning: string;
  expect: string;
  isBargeIn?: boolean;
  alternative?: { say: string; label: string };
}

export const FINBANK_SCRIPT: ScriptStep[] = [
  {
    id: "ask",
    title: "Ask if rotation works",
    say: "PG 16 md5_tls rotation chalega?",
    meaning: "Check PostgreSQL 16 MD5/TLS support",
    expect: "Supported on FinBank's v3.8 with release sources.",
  },
  {
    id: "correct",
    title: "Interrupt & switch to SCRAM",
    say: "Ruko—auth scram-sha-256 hai!",
    meaning: "Barge in mid-answer to test SCRAM-SHA-256",
    expect: "Stops, flags FinBank v3.8 vs required v3.9, and drafts a client brief.",
    isBargeIn: true,
  },
  {
    id: "approve",
    title: "Approve or decline",
    say: "Haan bhej do",
    meaning: "Stage v3.9 & send client brief",
    expect: "Runs only after your confirmation.",
    alternative: { say: "Nahi", label: "Or say “Nahi” to cancel" },
  },
  {
    id: "unknown",
    title: "Test unverified guardrail",
    say: "CockroachDB 24 kerberos_fips rotation FinBank pe milega?",
    meaning: "Verify Sutra refuses to guess & files CODEOWNERS RFE",
    expect: "No matching code or release note → offers RFE to code owner.",
  },
  {
    id: "note",
    title: "Log a field note",
    say: "Field note: FinBank PG 16 TLS verify-full requires ca_bundle_pem flag.",
    meaning: "Queue an on-site workaround for Security Lead review",
    expect: "Waits for Security Lead approval in What Sutra knows.",
  },
];

const CORE_STEP_IDS = new Set(["ask", "correct", "approve"]);

interface GuidedScriptProps {
  done: Set<string>;
  onRun: (step: ScriptStep, text: string) => void;
  disabled?: boolean;
}

/** Phone/tablet shortcut: the next step sits right above the composer. */
export function NextStepPrompt({ done, onRun, disabled = false }: GuidedScriptProps) {
  const index = FINBANK_SCRIPT.findIndex((s) => !done.has(s.id));
  if (index === -1) return null;
  const step = FINBANK_SCRIPT[index];
  return (
    <div className="border border-line border-l-4 border-l-accent bg-surface px-3 py-2 lg:hidden">
      <p className="text-xs text-fg-muted">
        Next ({index + 1}/{FINBANK_SCRIPT.length}): {step.title}
      </p>
      <button
        type="button"
        disabled={disabled}
        onClick={() => onRun(step, step.say)}
        className="mt-0.5 block w-full text-left text-sm disabled:opacity-50"
      >
        <span className="font-medium text-accent-fg">“{step.say}”</span>
        <span className="block text-xs text-fg-muted">
          {disabled ? "Connecting…" : step.meaning}
        </span>
      </button>
    </div>
  );
}

export function GuidedScript({ done, onRun, disabled = false }: GuidedScriptProps) {
  const [moreOpen, setMoreOpen] = useState(false);
  const coreSteps = FINBANK_SCRIPT.filter((s) => CORE_STEP_IDS.has(s.id));
  const extraSteps = FINBANK_SCRIPT.filter((s) => !CORE_STEP_IDS.has(s.id));
  const nextId = FINBANK_SCRIPT.find((s) => !done.has(s.id))?.id ?? coreSteps[0].id;

  const renderStep = (step: ScriptStep, index: number) => {
    const isDone = done.has(step.id);
    const isActive = step.id === nextId;

    return (
      <li
        key={step.id}
        data-testid={`script-step-${step.id}`}
        className={`border-b border-line px-3.5 py-2.5 last:border-b-0 ${
          isActive ? "bg-accent-soft" : ""
        }`}
      >
        <div className="flex items-start gap-2.5">
          <span
            aria-hidden
            className={`mt-0.5 flex h-5 w-5 shrink-0 items-center justify-center rounded-full text-[11px] font-medium ${
              isDone
                ? "bg-ok text-white"
                : isActive
                  ? "bg-accent text-white"
                  : "border border-line-strong text-fg-muted"
            }`}
          >
            {isDone ? <Check className="h-3 w-3" /> : index + 1}
          </span>

          <div className="min-w-0 flex-1">
            {isActive ? (
              <>
                <p className="text-xs font-semibold text-fg">{step.title}</p>
                <button
                  type="button"
                  disabled={disabled}
                  onClick={() => onRun(step, step.say)}
                  className="mt-1.5 block w-full rounded border border-line-strong bg-surface px-2.5 py-2 text-left text-sm transition-colors hover:border-accent disabled:opacity-50"
                >
                  <span className="block font-medium text-fg">“{step.say}”</span>
                  <span className="block text-xs text-fg-muted">{step.meaning}</span>
                </button>
                {step.alternative && (
                  <button
                    type="button"
                    disabled={disabled}
                    onClick={() => onRun(step, step.alternative!.say)}
                    className="mt-1.5 text-xs text-accent-fg underline-offset-2 hover:underline disabled:opacity-50"
                  >
                    {step.alternative.label}
                  </button>
                )}
              </>
            ) : (
              <button
                type="button"
                disabled={disabled}
                onClick={() => onRun(step, step.say)}
                className="block w-full text-left transition-colors hover:text-accent-fg disabled:opacity-50"
              >
                <span className="block text-xs font-medium text-fg">{step.title}</span>
                <span className="block truncate text-xs text-fg-muted">“{step.say}”</span>
              </button>
            )}
          </div>
        </div>
      </li>
    );
  };

  return (
    <section
      data-testid="guided-script"
      aria-labelledby="guided-script-title"
      className="border border-line bg-surface"
    >
      <div className="border-b border-line px-3.5 py-2.5">
        <h2 id="guided-script-title" className="text-sm font-semibold">
          Try these
        </h2>
        <p className="text-xs text-fg-muted">
          {disabled ? "Connecting…" : "Tap or speak the highlighted line."}
        </p>
      </div>

      <ol>{coreSteps.map((step, i) => renderStep(step, i))}</ol>

      <div className="border-t border-line">
        <button
          type="button"
          data-testid="more-scenarios-toggle"
          aria-expanded={moreOpen}
          disabled={disabled}
          onClick={() => setMoreOpen((v) => !v)}
          className="flex w-full items-center justify-between px-3.5 py-2 text-xs font-medium text-fg-muted enabled:hover:bg-sunken enabled:hover:text-fg disabled:opacity-50"
        >
          <span>More scenarios ({extraSteps.length})</span>
          <ChevronDown
            className={`h-3.5 w-3.5 transition-transform ${moreOpen ? "rotate-180" : ""}`}
            aria-hidden
          />
        </button>

        {moreOpen && (
          <div className="border-t border-line">
            <ol>{extraSteps.map((step, i) => renderStep(step, coreSteps.length + i))}</ol>
            <p className="border-t border-line px-3.5 py-2 text-[11px] text-fg-subtle">
              Tip: switch <strong className="font-medium text-fg">Viewing as</strong> to Core
              developer to reveal file:line provenance.
            </p>
          </div>
        )}
      </div>
    </section>
  );
}
