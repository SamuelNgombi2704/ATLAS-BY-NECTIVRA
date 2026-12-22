import { render, screen } from "@testing-library/react";
import { describe, expect, it } from "vitest";
import App from "./App";
import { readFileSync } from "node:fs";

describe("App", () => {
  it("renders the foundation shell", () => {
    render(<App />);
    expect(screen.getByRole("heading", { name: "Sign in" })).toBeTruthy();
  });

  it("includes a downloadable consumption CSV template", () => {
    const template = readFileSync("public/consumption-template.csv", "utf8");
    expect(template).toContain("timestamp,building_id,metric_type,value,unit");
    expect(template).toContain("ELECTRICITY");
  });
});
