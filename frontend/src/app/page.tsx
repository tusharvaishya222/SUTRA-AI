import Link from "next/link";
import { ArrowRight } from "lucide-react";

const STEPS = [
  {
    title: "Ask out loud",
    body: "In Hindi, English or a mix of both. Interrupt whenever you like, just as you would a colleague.",
  },
  {
    title: "Get an answer with sources",
    body: "Sutra checks the source code, release notes, open Jira caveats and what this customer has deployed, then cites where the answer came from.",
  },
  {
    title: "Nothing changes until you say yes",
    body: "When Sutra wants to stage a fix or email a brief, it reads the action back and waits for “Haan” (yes).",
  },
];

export default function HomePage() {
  return (
    <div className="min-h-screen">
      <header className="border-b border-line bg-surface">
        <div className="mx-auto flex max-w-5xl items-center justify-between px-4 py-3">
          <span className="text-base font-semibold tracking-tight">Sutra</span>
          <Link href="/console" className="text-sm text-fg-muted hover:text-fg">
            What Sutra knows
          </Link>
        </div>
      </header>

      <main className="mx-auto max-w-5xl px-4 py-10 sm:py-16">
        <div className="max-w-3xl space-y-4">
          <h1 className="text-3xl font-semibold leading-tight tracking-tight sm:text-4xl">
            Ask what the product really supports, and get an answer from the code
          </h1>
          <p className="text-base leading-relaxed text-fg-muted sm:text-lg">
            Docs fall behind releases. When a support or field engineer is on a customer call,
            they can&apos;t read the source, so they escalate and wait. Sutra answers by voice
            instead, from the code itself.
          </p>
        </div>

        <section
          aria-labelledby="try-it"
          className="mt-8 border border-line border-l-4 border-l-accent bg-surface p-5 sm:p-6"
        >
          <p id="try-it" className="text-xs font-medium text-accent-fg">
            Try it · about 2 minutes
          </p>
          <p className="mt-2 text-lg leading-snug sm:text-xl">
            You&apos;re a support engineer on a call with <strong className="font-semibold">FinBank</strong>.
            They run PostgreSQL 16 and want to know if automatic password rotation will work.
          </p>
          <p className="mt-2 text-sm text-fg-muted">
            The next screen walks you through it step by step. A microphone helps but isn&apos;t
            required; every step can be tapped.
          </p>
          <div className="mt-5 flex flex-col gap-3 sm:flex-row sm:items-center">
            <Link
              href="/voice"
              className="inline-flex items-center justify-center gap-2 rounded bg-accent px-5 py-3 text-sm font-medium text-white transition-colors hover:bg-accent-hover"
            >
              Start the call
              <ArrowRight className="h-4 w-4" aria-hidden />
            </Link>
            <Link
              href="/console"
              className="inline-flex items-center justify-center rounded border border-line-strong px-5 py-3 text-sm font-medium text-fg transition-colors hover:bg-sunken"
            >
              See what Sutra knows
            </Link>
          </div>
        </section>

        <ol className="mt-10 grid gap-px border border-line bg-line sm:grid-cols-3">
          {STEPS.map((step, i) => (
            <li key={step.title} className="bg-surface p-5">
              <span className="font-mono text-xs text-fg-subtle">0{i + 1}</span>
              <h2 className="mt-1 text-base font-semibold">{step.title}</h2>
              <p className="mt-1.5 text-sm leading-relaxed text-fg-muted">{step.body}</p>
            </li>
          ))}
        </ol>

        <p className="mt-10 max-w-3xl text-xs leading-relaxed text-fg-subtle">
          Prototype. Source files, line numbers and code owners come from the real{" "}
          <a
            href="https://github.com/openbao/openbao"
            className="underline hover:text-fg"
            target="_blank"
            rel="noreferrer"
          >
            openbao/openbao
          </a>{" "}
          repository. FinBank and the other customers, their connector versions, the Jira
          tickets, the staging portal and the mailer are made up for the demo, so nothing you do
          here reaches a real system.
        </p>
      </main>
    </div>
  );
}
