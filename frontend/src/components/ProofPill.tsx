import { FileCode2, Shield } from "lucide-react";

interface ProofPillProps {
  citations: string[];
  provenanceDev?: string[];
}

export function ProofPill({ citations, provenanceDev = [] }: ProofPillProps) {
  if (citations.length === 0 && provenanceDev.length === 0) {
    return null;
  }

  return (
    <div
      data-testid="proof-pill"
      className="mt-2 rounded-lg border border-slate-700 bg-slate-950/70 px-3 py-2 text-xs text-slate-300"
    >
      <div className="flex flex-wrap items-center gap-1.5">
        <Shield className="h-3.5 w-3.5 text-emerald-400" />
        <span className="font-semibold text-emerald-300">Proof:</span>
        <span>{citations.join(" · ")}</span>
      </div>
      {provenanceDev.length > 0 && (
        <div
          data-testid="dev-provenance"
          className="mt-1.5 flex flex-wrap items-center gap-1.5 border-t border-slate-800 pt-1.5 font-mono text-[11px] text-amber-300"
        >
          <FileCode2 className="h-3.5 w-3.5" />
          <span>Dev Provenance:</span>
          <span>{provenanceDev.join(" · ")}</span>
        </div>
      )}
    </div>
  );
}
