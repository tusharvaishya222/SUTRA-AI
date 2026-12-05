import { render, screen } from "@testing-library/react";
import { describe, expect, it } from "vitest";
import { ProofPill } from "./ProofPill";

describe("ProofPill", () => {
  it("hides dev provenance when provenanceDev is empty", () => {
    render(<ProofPill citations={["pg-connector v3.9", "Jira PAM-4821"]} />);
    expect(screen.getByTestId("proof-pill")).toHaveTextContent(
      "pg-connector v3.9 · Jira PAM-4821"
    );
    expect(screen.queryByTestId("dev-provenance")).toBeNull();
  });

  it("renders dev provenance badges when provided", () => {
    render(
      <ProofPill
        citations={["pg-connector v3.9"]}
        provenanceDev={["internal/builtin/database/postgresql/scram/scram.go:42"]}
      />
    );
    expect(screen.getByTestId("dev-provenance")).toHaveTextContent("scram.go:42");
  });
});
