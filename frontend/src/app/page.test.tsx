import { render, screen } from "@testing-library/react";
import { describe, expect, it } from "vitest";
import HomePage from "./page";

describe("HomePage", () => {
  it("explains the product and links to both screens", () => {
    render(<HomePage />);
    expect(
      screen.getByRole("heading", { level: 1, name: /answer from the code/i })
    ).toBeInTheDocument();
    expect(screen.getByRole("link", { name: /Start the call/i })).toHaveAttribute(
      "href",
      "/voice"
    );
    expect(
      screen.getByRole("link", { name: /See what Sutra knows/i })
    ).toHaveAttribute("href", "/console");
  });
});
