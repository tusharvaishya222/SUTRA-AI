"use client";

import { Check } from "lucide-react";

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
    title: "Ask if rotation will work",
    say: "PG 16 md5_tls rotation chalega?",
    meaning: "Will password rotation work on PostgreSQL 16 with MD5 over TLS?",
    expect: "Sutra says yes: MD5 over TLS works on FinBank's v3.8, and lists its sources.",
  },
  {
    id: "correct",
    title: "Interrupt and correct it",
    say: "Ruko—auth scram-sha-256 hai!",
    meaning: "Stop, they actually use SCRAM-SHA-256.",
    expect:
      "Sutra stops mid-sentence and re-checks. SCRAM needs connector v3.9, FinBank runs v3.8, and it offers to stage the upgrade.",
    isBargeIn: true,
  },
  {
    id: "approve",
    title: "Say yes to the action",
    say: "Haan bhej do",
    meaning: "Yes, send it.",
    expect:
      "v3.9 is staged on FinBank's staging system and a client brief is emailed. A link to the brief appears.",
    alternative: { say: "Nahi", label: "Or say “Nahi” (no): nothing is staged or sent." },
  },
  {
    id: "unknown",
    title: "Ask something it can't verify",
    say: "CockroachDB 24 kerberos_fips rotation FinBank pe milega?",
    meaning: "Can FinBank get Kerberos FIPS rotation on CockroachDB 24?",
    expect:
      "Sutra says it can't confirm this instead of guessing, and offers to raise it with the code owner.",
  },
  {
    id: "note",
    title: "Teach it a fix from the field",
    say: "Field note: FinBank PG 16 TLS verify-full requires ca_bundle_pem flag.",
    meaning: "Save a workaround learned on site.",
    expect: "Saved for review. A security lead approves it under What Sutra knows.",
  },
];

interface GuidedScriptProps {
  done: Set<string>;
  onRun: (step: ScriptStep, text: string) => void;
}

/** Phone/tablet shortcut: the next step sits right above the composer. */
export function NextStepPrompt({ done, onRun }: GuidedScriptProps) {
  const index = FINBANK_SCRIPT.findIndex((s) => !done.has(s.id));
  if (index === -1) return null;
  const step = FINBANK_SCRIPT[index];
  return (
    <div className="border border-line border-l-4 border-l-accent bg-surface px-3 py-2.5 lg:hidden">
      <p className="text-xs text-fg-muted">
        Step {index + 1} of {FINBANK_SCRIPT.length}: {step.title.toLowerCase()}
      </p>
      <button
        type="button"
        onClick={() => onRun(step, step.say)}
        className="mt-1 block w-full text-left text-sm"
      >
        <span className="font-medium text-accent-fg">“{step.say}”</span>
        <span className="block text-xs text-fg-muted">{step.meaning}</span>
      </button>
    </div>
  );
}

export function GuidedScript({ done, onRun }: GuidedScriptProps) {
  const nextId = FINBANK_SCRIPT.find((s) => !done.has(s.id))?.id;

  return (
    <section
      data-testid="guided-script"
      aria-labelledby="guided-script-title"
      className="border border-line bg-surface"
    >
      <div className="border-b border-line px-4 py-3">
        <h2 id="guided-script-title" className="text-sm font-semibold">
          Try these, in order
        </h2>
        <p className="mt-0.5 text-xs text-fg-muted">
          Say the line, or tap it to send it as text.
        </p>
      </div>
      <ol>
        {FINBANK_SCRIPT.map((step, i) => {
          const isDone = done.has(step.id);
          const isNext = step.id === nextId;
          return (
            <li
              key={step.id}
              data-testid={`script-step-${step.id}`}
              className={`border-b border-line px-4 py-3 last:border-b-0 ${
                isNext ? "bg-accent-soft" : ""
              }`}
            >
              <div className="flex items-start gap-3">
                <span
                  aria-hidden
                  className={`mt-0.5 flex h-5 w-5 shrink-0 items-center justify-center rounded-full text-[11px] font-medium ${
                    isDone
                      ? "bg-ok text-white"
                      : isNext
                        ? "bg-accent text-white"
                        : "border border-line-strong text-fg-muted"
                  }`}
                >
                  {isDone ? <Check className="h-3 w-3" /> : i + 1}
                </span>
                <div className="min-w-0 flex-1">
                  <p className="text-sm font-medium">{step.title}</p>
                  <button
                    type="button"
                    onClick={() => onRun(step, step.say)}
                    className="mt-1.5 block w-full rounded border border-line-strong bg-surface px-3 py-2 text-left text-sm transition-colors hover:border-accent hover:bg-accent-soft"
                  >
                    <span className="block font-medium">“{step.say}”</span>
                    <span className="block text-xs text-fg-muted">{step.meaning}</span>
                  </button>
                  {step.alternative && (
                    <button
                      type="button"
                      onClick={() => onRun(step, step.alternative!.say)}
                      className="mt-1.5 text-xs text-accent-fg underline-offset-2 hover:underline"
                    >
                      {step.alternative.label}
                    </button>
                  )}
                  <p className="mt-1.5 text-xs text-fg-subtle">{step.expect}</p>
                </div>
              </div>
            </li>
          );
        })}
      </ol>
      <p className="border-t border-line px-4 py-3 text-xs text-fg-muted">
        Then switch <strong className="font-medium text-fg">Viewing as</strong> to Core developer and
        ask again: answers now include the source file and line.
      </p>
    </section>
  );
}
