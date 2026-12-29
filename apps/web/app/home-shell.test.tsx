import "@testing-library/jest-dom/vitest";

import { cleanup, render, screen } from "@testing-library/react";
import { afterEach, expect, test } from "vitest";

import { HomeShell } from "./home-shell";

afterEach(cleanup);

test("renders the app name and a skip link targeting the main landmark", () => {
  render(<HomeShell />);

  expect(screen.getByRole("banner")).toHaveTextContent("Gamecock Planner");
  const main = screen.getByRole("main");
  expect(main).toHaveAttribute("tabindex", "-1");
  expect(screen.getByRole("link", { name: "Skip to main content" })).toHaveAttribute(
    "href", `#${main.id}`,
  );
  expect(screen.getByRole("heading", { level: 1 })).toHaveTextContent("Gamecock Planner");
});
