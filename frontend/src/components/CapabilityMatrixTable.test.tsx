import { render, screen } from "@testing-library/react";
import { describe, expect, it, vi } from "vitest";
import { CapabilityMatrixTable } from "./CapabilityMatrixTable";

describe("CapabilityMatrixTable", () => {
  it("shows role-safe notice for support and file:line provenance for devs", () => {
    const items = [
      {
        id: "1",
        product: "PostgreSQL 16",
        product_version: "16",
        connector: "pg-connector",
        connector_version: "v3.9",
        capability_key: "rotate_password",
        auth_mode: "scram-sha-256",
        config_constraints: {},
        status: "supported" as const,
        release_citation: "pg-connector v3.9 release manifest",
        trust_score: 1.0,
        review_status: "approved",
        code_provenance: {
          file_line: "internal/builtin/database/postgresql/scram/scram.go:42",
        },
      },
    ];

    const { rerender } = render(
      <CapabilityMatrixTable
        product="PostgreSQL 16"
        connector="pg-connector"
        canViewCodeProvenance={false}
        items={items}
        onProductConnectorChange={vi.fn()}
      />
    );
    expect(screen.getByTestId("matrix-provenance-footer")).toHaveTextContent(
      /release manifest proof only/i
    );

    rerender(
      <CapabilityMatrixTable
        product="PostgreSQL 16"
        connector="pg-connector"
        canViewCodeProvenance={true}
        items={items}
        onProductConnectorChange={vi.fn()}
      />
    );
    expect(screen.getByTestId("matrix-provenance-footer")).toHaveTextContent(
      /scram\.go:42/i
    );
  });
});
