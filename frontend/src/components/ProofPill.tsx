interface ProofPillProps {
  citations: string[];
  provenanceDev?: string[];
}

export function ProofPill({ citations, provenanceDev = [] }: ProofPillProps) {
  if (citations.length === 0 && provenanceDev.length === 0) {
    return null;
  }

  return (
    <div data-testid="proof-pill" className="mt-2 border-t border-line pt-2 text-xs">
      {citations.length > 0 && (
        <div className="flex flex-wrap items-center gap-1.5">
          <span className="text-fg-muted">Sources</span>
          {citations.map((c) => (
            <span key={c} className="border border-line bg-sunken px-1.5 py-0.5 font-mono text-[11px] text-fg">
              {c}
            </span>
          ))}
        </div>
      )}
      {provenanceDev.length > 0 && (
        <div data-testid="dev-provenance" className="mt-1.5 flex flex-wrap items-center gap-1.5">
          <span className="text-fg-muted">Source code (developers only)</span>
          {provenanceDev.map((p) => (
            <span key={p} className="break-all border border-line bg-sunken px-1.5 py-0.5 font-mono text-[11px] text-accent-fg">
              {p}
            </span>
          ))}
        </div>
      )}
    </div>
  );
}
