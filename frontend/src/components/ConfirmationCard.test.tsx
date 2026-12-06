import { cleanup, fireEvent, render, screen } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";
import { ConfirmationCard } from "./ConfirmationCard";

describe("ConfirmationCard", () => {
  afterEach(cleanup);

  it("triggers confirm and cancel callbacks with action_id", () => {
    const onConfirm = vi.fn();
    const onCancel = vi.fn();
    render(
      <ConfirmationCard
        proposal={{
          action_id: "act-123",
          action_type: "send_compat_brief",
          readback_text: "Stage pg-connector v3.9 on FinBank-Staging?",
          expires_at: "2026-12-05T19:00:00Z",
        }}
        onConfirm={onConfirm}
        onCancel={onCancel}
      />
    );

    expect(
      screen.getByText(/Stage pg-connector v3\.9 on FinBank-Staging/i)
    ).toBeInTheDocument();

    fireEvent.click(screen.getByTestId("confirm-haan"));
    expect(onConfirm).toHaveBeenCalledWith("act-123");

    fireEvent.click(screen.getByTestId("confirm-nahi"));
    expect(onCancel).toHaveBeenCalledWith("act-123");
  });

  const brief = {
    action_id: "act-9",
    action_type: "send_compat_brief" as const,
    readback_text: "v3.9 stage karke client brief bhej dun?",
    expires_at: "2026-12-05T19:00:00Z",
    preview: {
      recipient_email: "ops@finbank.example",
      product: "PostgreSQL 16",
      connector: "pg-connector",
      stage_target_version: "v3.9",
      summary_points: ["SCRAM needs v3.9.", "FinBank runs v3.8."],
      citations: ["Jira PAM-4821"],
    },
  };

  it("shows what the client brief will say before anyone approves it", () => {
    const onEdit = vi.fn();
    render(
      <ConfirmationCard proposal={brief} onConfirm={vi.fn()} onCancel={vi.fn()} onEdit={onEdit} />,
    );
    expect(screen.getByTestId("brief-recipient")).toHaveTextContent("ops@finbank.example");
    expect(screen.getByTestId("brief-points")).toHaveTextContent("FinBank runs v3.8.");
    expect(screen.getByTestId("brief-preview")).toHaveTextContent("pg-connector v3.9");
    expect(screen.getByTestId("confirm-haan")).toHaveTextContent("Yes, send it");
    fireEvent.click(screen.getByTestId("brief-edit"));
    expect(onEdit).toHaveBeenCalledWith("act-9");
  });

  it("edits points and saves only non-empty ones; no approve button while editing", () => {
    const onSaveEdit = vi.fn();
    render(
      <ConfirmationCard
        proposal={brief}
        editing
        onConfirm={vi.fn()}
        onCancel={vi.fn()}
        onSaveEdit={onSaveEdit}
      />,
    );
    expect(screen.queryByTestId("confirm-haan")).toBeNull();
    fireEvent.change(screen.getByTestId("brief-point-0"), {
      target: { value: "Upgrade to v3.9 before Friday." },
    });
    fireEvent.click(screen.getByTestId("brief-add-point"));
    fireEvent.click(screen.getByTestId("brief-save"));
    expect(onSaveEdit).toHaveBeenCalledWith("act-9", [
      "Upgrade to v3.9 before Friday.",
      "FinBank runs v3.8.",
    ]);
  });

  it("discarding keeps the original text", () => {
    const onSaveEdit = vi.fn();
    render(
      <ConfirmationCard
        proposal={brief}
        editing
        onConfirm={vi.fn()}
        onCancel={vi.fn()}
        onSaveEdit={onSaveEdit}
      />,
    );
    fireEvent.click(screen.getByTestId("brief-discard"));
    expect(onSaveEdit).toHaveBeenCalledWith("act-9", null);
  });
});
