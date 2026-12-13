import { describe, expect, it } from "vitest";
import { takePendingProof, type Proof } from "./pending-proof";

const pam: Proof = { citations: ["pg-connector v3.9 release manifest", "Jira PAM-4821 (mock)"], provenance_dev: [] };

describe("takePendingProof", () => {
  it("attaches waiting sources to the next agent line and clears them", () => {
    expect(takePendingProof("agent", pam)).toEqual({ attach: pam, pending: null });
  });

  it("keeps sources waiting across the caller's cut-in (13 Dec live run, case 1)", () => {
    // Sources arrive, the answer is interrupted (no agent bubble), the caller cuts in...
    const afterCutIn = takePendingProof("user", pam);
    expect(afterCutIn).toEqual({ attach: null, pending: pam });
    // ...and the reply after the cut-in still shows the proof pill.
    expect(takePendingProof("agent", afterCutIn.pending)).toEqual({ attach: pam, pending: null });
  });

  it("keeps sources waiting across a system line", () => {
    expect(takePendingProof("system", pam)).toEqual({ attach: null, pending: pam });
  });

  it("attaches nothing when no sources are waiting", () => {
    expect(takePendingProof("agent", null)).toEqual({ attach: null, pending: null });
  });
});
