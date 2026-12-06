import Link from "next/link";
import { ArrowRight } from "lucide-react";

const STEPS = [
  {
    title: "Ask out loud",
    body: "In Hindi, English or a mix. Cut in any time.",
  },
  {
    title: "Answers come with sources",
    body: "Sutra checks the code, release notes, open Jira tickets and the customer's installed version, and lists what it used.",
  },
  {
    title: "Nothing happens until you say yes",
    body: "Before it stages an upgrade or emails a customer, Sutra reads the action back and waits for a yes.",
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
            Ask what the product supports. Get the answer from the code.
          </h1>
          <p className="text-base leading-relaxed text-fg-muted sm:text-lg">
            Docs fall behind releases. Engineers on customer calls can&apos;t read the source, so
            they escalate and wait. Sutra answers by voice, from the code.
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
            They run PostgreSQL 16 and ask if password rotation will work.
          </p>
          <p className="mt-2 text-sm text-fg-muted">
            The next screen has the lines to say. No mic? Tap each line instead.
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
          Prototype. Source files, line numbers and code owners are real, from{" "}
          <a
            href="https://github.com/openbao/openbao"
            className="underline hover:text-fg"
            target="_blank"
            rel="noreferrer"
          >
            openbao/openbao
          </a>
          . The customers, their versions, the Jira tickets, the staging system and the mailer are
          made up, so nothing here reaches a real system.
        </p>
      </main>
    </div>
  );
}
