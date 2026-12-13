export type Proof = { citations: string[]; provenance_dev: string[] };

/**
 * Gemini Live sends an answer's sources while its tools run, before it speaks, so they wait
 * for the agent line they belong to. Only an agent line takes them. A user's line (such as a
 * cut-in) or a system line leaves them waiting: when the caller interrupts an answer, its
 * bubble is dropped, and the reply that follows reuses the same facts without new tool calls,
 * so it must still show those sources. Sources from a new question replace the waiting ones.
 */
export function takePendingProof(
  speaker: string,
  pending: Proof | null,
): { attach: Proof | null; pending: Proof | null } {
  return speaker === "agent" ? { attach: pending, pending: null } : { attach: null, pending };
}
