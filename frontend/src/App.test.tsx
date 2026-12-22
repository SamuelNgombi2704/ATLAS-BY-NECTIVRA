import { cleanup, fireEvent, render, screen } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";
import App, { Imports } from "./App";
import { readFileSync } from "node:fs";

beforeEach(() => {
  cleanup();
  vi.restoreAllMocks();
});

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

  it("rejects invalid, empty and oversized import files", async () => {
    const fetchMock = vi.fn(async (input: RequestInfo | URL) => {
      const url = String(input);
      if (url.endsWith("/api/v1/organizations")) {
        return new Response(JSON.stringify([{ id: "org-1", name: "Atlas Org" }]), { status: 200 });
      }
      if (url.includes("/organizations/org-1") && url.endsWith("/imports")) {
        return new Response("[]", { status: 200 });
      }
      if (url.includes("/organizations/org-1") && url.includes("/buildings")) {
        return new Response(JSON.stringify({ items: [] }), { status: 200 });
      }
      if (url.includes("/organizations/org-1")) {
        return new Response(JSON.stringify({ role: "ADMINISTRATOR" }), { status: 200 });
      }
      return new Response("{}", { status: 200 });
    });
    vi.stubGlobal("fetch", fetchMock);
    render(<Imports accessToken="test-token" />);

    fireEvent.change(await screen.findByLabelText("Import organization"), { target: { value: "org-1" } });
    await screen.findByLabelText("Import building");
    const fileInput = await screen.findByLabelText("Consumption CSV");
    fireEvent.change(fileInput, { target: { files: [new File(["x"], "wrong.txt", { type: "text/plain" })] } });
    expect((await screen.findByRole("alert")).textContent).toContain("Choose a CSV file");

    fireEvent.change(fileInput, { target: { files: [new File([], "empty.csv", { type: "text/csv" })] } });
    expect((await screen.findByRole("alert")).textContent).toContain("empty");

    const oversized = new File([new Uint8Array(5 * 1024 * 1024 + 1)], "large.csv", { type: "text/csv" });
    fireEvent.change(fileInput, { target: { files: [oversized] } });
    expect((await screen.findByRole("alert")).textContent).toContain("5 MiB");
  });

  it("renders import API and history loading states", async () => {
    const fetchMock = vi.fn(async (input: RequestInfo | URL) => {
      const url = String(input);
      if (url.endsWith("/api/v1/organizations")) {
        return new Response(JSON.stringify([{ id: "org-1", name: "Atlas Org" }]), { status: 200 });
      }
      if (url.includes("/org-1") && url.endsWith("/imports")) {
        return new Promise<Response>((resolve) => setTimeout(() => resolve(new Response("[]", { status: 200 })), 20));
      }
      if (url.includes("/org-1") && url.includes("/buildings")) {
        return new Response(JSON.stringify({ items: [] }), { status: 200 });
      }
      if (url.includes("/organizations/org-1")) {
        return new Response(JSON.stringify({ role: "ADMINISTRATOR" }), { status: 200 });
      }
      return new Response("{}", { status: 200 });
    });
    vi.stubGlobal("fetch", fetchMock);
    render(<Imports accessToken="test-token" />);
    fireEvent.change(await screen.findByLabelText("Import organization"), { target: { value: "org-1" } });
    expect(await screen.findByText("Loading import history...")).toBeTruthy();
  });
});
