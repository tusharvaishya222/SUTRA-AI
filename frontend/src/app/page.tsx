import Link from "next/link";

export default function HomePage() {
  return (
    <main className="mx-auto flex min-h-screen max-w-3xl flex-col items-center justify-center gap-8 px-6 text-center">
      <div className="space-y-3">
        <p className="text-xs font-semibold uppercase tracking-widest text-sky-400">
          Solution Explorers · Build with Gemini
        </p>
        <h1 className="text-4xl font-bold tracking-tight">
          Sutra — Code Truth &amp; Live Ops
        </h1>
        <p className="text-slate-300">
          Vernacular voice decision agent &amp; governance console backed by
          openbao/openbao.
        </p>
      </div>
      <div className="flex flex-wrap justify-center gap-4">
        <Link
          href="/voice"
          className="rounded-lg bg-sky-500 px-5 py-3 font-medium text-slate-950 transition hover:bg-sky-400"
        >
          Open Field Voice UI
        </Link>
        <Link
          href="/console"
          className="rounded-lg border border-slate-700 bg-slate-900 px-5 py-3 font-medium text-slate-100 transition hover:border-slate-500"
        >
          Open Governance Console
        </Link>
      </div>
    </main>
  );
}
