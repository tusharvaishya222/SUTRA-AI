import { render, screen } from "@testing-library/react";
import { describe, expect, it } from "vitest";
import HomePage from "./page";

describe("HomePage", () => {
  it("renders Sutra heading and navigation links", () => {
    render(<HomePage />);
    expect(
      screen.getByRole("heading", { name: /Sutra — Code Truth & Live Ops/i })
    ).toBeInTheDocument();
    expect(
      screen.getByRole("link", { name: /Open Field Voice UI/i })
    ).toHaveAttribute("href", "/voice");
    expect(
      screen.getByRole("link", { name: /Open Governance Console/i })
    ).toHaveAttribute("href", "/console");
  });
});
