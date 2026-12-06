import { cleanup, fireEvent, render, screen } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";
import { GuidedScript, NextStepPrompt } from "./GuidedScript";

afterEach(cleanup);

describe("GuidedScript", () => {
  it("shows 3 core scenarios first and reveals secondary scenarios on expand", () => {
    const onRun = vi.fn();
    render(<GuidedScript done={new Set()} onRun={onRun} />);

    expect(screen.getByTestId("script-step-ask")).toBeInTheDocument();
    expect(screen.getByTestId("script-step-correct")).toBeInTheDocument();
    expect(screen.getByTestId("script-step-approve")).toBeInTheDocument();
    expect(screen.queryByTestId("script-step-unknown")).not.toBeInTheDocument();
    expect(screen.queryByTestId("script-step-note")).not.toBeInTheDocument();

    fireEvent.click(screen.getByTestId("more-scenarios-toggle"));
    expect(screen.getByTestId("script-step-unknown")).toBeInTheDocument();
    expect(screen.getByTestId("script-step-note")).toBeInTheDocument();

    fireEvent.click(screen.getByRole("button", { name: /PG 16 md5_tls rotation chalega\?/i }));
    expect(onRun).toHaveBeenCalledTimes(1);
  });

  it("disables both prompts and every guided control on disconnect", () => {
    const done = new Set(["ask", "correct"]);
    const onRun = vi.fn();
    const prompts = (disabled: boolean) => (
      <>
        <NextStepPrompt done={done} onRun={onRun} disabled={disabled} />
        <GuidedScript done={done} onRun={onRun} disabled={disabled} />
      </>
    );
    const { rerender } = render(prompts(false));
    fireEvent.click(screen.getByTestId("more-scenarios-toggle"));
    rerender(prompts(true));

    expect(screen.getAllByText("Connecting…")).toHaveLength(2);
    for (const button of screen.getAllByRole("button")) {
      expect(button).toBeDisabled();
      fireEvent.click(button);
    }
    expect(onRun).not.toHaveBeenCalled();
  });
});
