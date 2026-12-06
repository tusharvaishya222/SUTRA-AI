import { fireEvent, render, screen } from "@testing-library/react";
import { describe, expect, it, vi } from "vitest";
import { GuidedScript } from "./GuidedScript";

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
});
