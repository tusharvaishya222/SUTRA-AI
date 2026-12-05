import { fireEvent, render, screen } from "@testing-library/react";
import { describe, expect, it, vi } from "vitest";
import { ConfirmationCard } from "./ConfirmationCard";

describe("ConfirmationCard", () => {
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
});
