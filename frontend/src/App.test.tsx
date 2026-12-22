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

  function importFetchMock(previewStatus = 200, previewBody: unknown = {}) {
    return vi.fn(async (input: RequestInfo | URL) => {
      const url = String(input);
      if (url.endsWith("/api/v1/organizations")) {
        return new Response(JSON.stringify([{ id: "org-1", name: "Atlas Org" }]), { status: 200 });
      }
      if (url.includes("/organizations/org-1") && url.endsWith("/imports")) {
        return new Response("[]", { status: 200 });
      }
      if (url.includes("/organizations/org-1") && url.includes("/imports/preview")) {
        return new Response(JSON.stringify(previewBody), { status: previewStatus });
      }
      if (url.includes("/organizations/org-1") && url.includes("/buildings")) {
        return new Response(JSON.stringify({ items: [{ id: "building-1", name: "HQ" }] }), { status: 200 });
      }
      if (url.includes("/organizations/org-1")) {
        return new Response(JSON.stringify({ role: "ADMINISTRATOR" }), { status: 200 });
      }
      return new Response("{}", { status: 200 });
    });
  }

  it("renders valid, invalid and duplicate preview states", async () => {
    vi.stubGlobal(
      "fetch",
      importFetchMock(200, {
        import_id: "import-1",
        filename: "readings.csv",
        status: "PREVIEWED",
        total_rows: 3,
        valid_rows: 1,
        invalid_rows: 1,
        duplicate_rows: 1,
        can_commit: true,
        rows: [
          { row_number: 2, raw: { value: "10" }, valid: true, duplicate: false, errors: [] },
          { row_number: 3, raw: { value: "-1" }, valid: false, duplicate: false, errors: ["Negative value"] },
          { row_number: 4, raw: { value: "10" }, valid: false, duplicate: true, errors: [] },
        ],
      }),
    );
    render(<Imports accessToken="test-token" />);
    fireEvent.change(await screen.findByLabelText("Import organization"), { target: { value: "org-1" } });
    fireEvent.change(await screen.findByLabelText("Import building"), { target: { value: "building-1" } });
    fireEvent.change(await screen.findByLabelText("Consumption CSV"), {
      target: { files: [new File(["timestamp..."], "readings.csv", { type: "text/csv" })] },
    });
    fireEvent.click(screen.getByRole("button", { name: "Preview import" }));
    expect(await screen.findByText(/3 rows/)).toBeTruthy();
    expect(screen.getByText("Valid")).toBeTruthy();
    expect(screen.getByText(/Negative value/)).toBeTruthy();
    expect(screen.getByText("Duplicate")).toBeTruthy();
  });

  it("renders empty preview and preview API failures", async () => {
    vi.stubGlobal("fetch", importFetchMock(200, {
      import_id: "empty",
      total_rows: 0,
      valid_rows: 0,
      invalid_rows: 0,
      duplicate_rows: 0,
      can_commit: false,
      rows: [],
    }));
    render(<Imports accessToken="test-token" />);
    fireEvent.change(await screen.findByLabelText("Import organization"), { target: { value: "org-1" } });
    fireEvent.change(await screen.findByLabelText("Import building"), { target: { value: "building-1" } });
    fireEvent.change(await screen.findByLabelText("Consumption CSV"), {
      target: { files: [new File(["timestamp"], "empty.csv", { type: "text/csv" })] },
    });
    fireEvent.click(screen.getByRole("button", { name: "Preview import" }));
    expect(await screen.findByText(/0 rows/)).toBeTruthy();
    expect(screen.getByText("No data rows found in this CSV.")).toBeTruthy();
    expect(screen.queryByRole("button", { name: "Confirm import" })).toBeNull();

    cleanup();
    vi.stubGlobal("fetch", importFetchMock(500, { detail: "Preview unavailable" }));
    render(<Imports accessToken="test-token" />);
    fireEvent.change(await screen.findByLabelText("Import organization"), { target: { value: "org-1" } });
    fireEvent.change(await screen.findByLabelText("Import building"), { target: { value: "building-1" } });
    fireEvent.change(await screen.findByLabelText("Consumption CSV"), {
      target: { files: [new File(["timestamp"], "readings.csv", { type: "text/csv" })] },
    });
    fireEvent.click(screen.getByRole("button", { name: "Preview import" }));
    expect((await screen.findByRole("alert")).textContent).toContain("Preview unavailable");

    cleanup();
    vi.stubGlobal(
      "fetch",
      vi.fn(async (input: RequestInfo | URL) => {
        const url = String(input);
        if (url.endsWith("/api/v1/organizations")) {
          return new Response(JSON.stringify([{ id: "org-1", name: "Atlas Org" }]), { status: 200 });
        }
        if (url.includes("/organizations/org-1") && url.includes("/imports/preview")) {
          return new Response("Bad Gateway", { status: 502, headers: { "Content-Type": "text/plain" } });
        }
        if (url.includes("/organizations/org-1") && url.endsWith("/imports")) {
          return new Response("[]", { status: 200 });
        }
        if (url.includes("/organizations/org-1") && url.includes("/buildings")) {
          return new Response(JSON.stringify({ items: [{ id: "building-1", name: "HQ" }] }), { status: 200 });
        }
        if (url.includes("/organizations/org-1")) {
          return new Response(JSON.stringify({ role: "ADMINISTRATOR" }), { status: 200 });
        }
        return new Response("{}", { status: 200 });
      }),
    );
    render(<Imports accessToken="test-token" />);
    fireEvent.change(await screen.findByLabelText("Import organization"), { target: { value: "org-1" } });
    fireEvent.change(await screen.findByLabelText("Import building"), { target: { value: "building-1" } });
    fireEvent.change(await screen.findByLabelText("Consumption CSV"), {
      target: { files: [new File(["timestamp"], "readings.csv", { type: "text/csv" })] },
    });
    fireEvent.click(screen.getByRole("button", { name: "Preview import" }));
    expect((await screen.findByRole("alert")).textContent).toContain("Preview failed");
  });

  it("shows preview loading state and clears stale preview on failure", async () => {
    let previewCall = 0;
    let resolveSecond!: (value: Response) => void;
    vi.stubGlobal(
      "fetch",
      vi.fn(async (input: RequestInfo | URL) => {
        const url = String(input);
        if (url.endsWith("/api/v1/organizations")) {
          return new Response(JSON.stringify([{ id: "org-1", name: "Atlas Org" }]), { status: 200 });
        }
        if (url.includes("/organizations/org-1") && url.includes("/imports/preview")) {
          previewCall += 1;
          if (previewCall === 1) {
            return new Response(JSON.stringify({
              import_id: "import-1",
              total_rows: 1,
              valid_rows: 1,
              invalid_rows: 0,
              duplicate_rows: 0,
              can_commit: true,
              rows: [{ row_number: 2, raw: { value: "10" }, valid: true, duplicate: false, errors: [] }],
            }), { status: 200 });
          }
          return new Promise<Response>((resolve) => {
            resolveSecond = resolve;
          });
        }
        if (url.includes("/organizations/org-1") && url.endsWith("/imports")) {
          return new Response("[]", { status: 200 });
        }
        if (url.includes("/organizations/org-1") && url.includes("/buildings")) {
          return new Response(JSON.stringify({ items: [{ id: "building-1", name: "HQ" }] }), { status: 200 });
        }
        if (url.includes("/organizations/org-1")) {
          return new Response(JSON.stringify({ role: "ADMINISTRATOR" }), { status: 200 });
        }
        return new Response("{}", { status: 200 });
      }),
    );
    render(<Imports accessToken="test-token" />);
    fireEvent.change(await screen.findByLabelText("Import organization"), { target: { value: "org-1" } });
    fireEvent.change(await screen.findByLabelText("Import building"), { target: { value: "building-1" } });
    fireEvent.change(await screen.findByLabelText("Consumption CSV"), {
      target: { files: [new File(["timestamp"], "first.csv", { type: "text/csv" })] },
    });
    fireEvent.click(screen.getByRole("button", { name: "Preview import" }));
    expect(await screen.findByText(/1 rows/)).toBeTruthy();

    fireEvent.click(screen.getByRole("button", { name: "Preview import" }));
    expect(await screen.findByText("Generating preview...")).toBeTruthy();
    expect(screen.queryByText(/1 rows/)).toBeNull();
    resolveSecond(new Response(JSON.stringify({ detail: "Upload failed" }), { status: 500 }));
    expect((await screen.findByRole("alert")).textContent).toContain("Upload failed");
    expect(screen.queryByText(/1 rows/)).toBeNull();
  });

  it("restricts import controls by role", async () => {
    for (const role of ["ADMINISTRATOR", "BUILDING_MANAGER", "ANALYST", "VIEWER"]) {
      cleanup();
      vi.stubGlobal(
        "fetch",
        vi.fn(async (input: RequestInfo | URL) => {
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
            return new Response(JSON.stringify({ role }), { status: 200 });
          }
          return new Response("{}", { status: 200 });
        }),
      );
      render(<Imports accessToken="test-token" />);
      fireEvent.change(await screen.findByLabelText("Import organization"), { target: { value: "org-1" } });
      if (role === "ADMINISTRATOR" || role === "BUILDING_MANAGER") {
        await screen.findByLabelText("Consumption CSV");
        expect(screen.getByRole("button", { name: "Preview import" })).toBeTruthy();
        expect(screen.queryByText("Only Administrators and Building Managers can import.")).toBeNull();
      } else {
        await screen.findByText("Only Administrators and Building Managers can import.");
        expect(screen.queryByLabelText("Consumption CSV")).toBeNull();
        expect(screen.queryByRole("button", { name: "Preview import" })).toBeNull();
      }
    }
  });

  it("renders successful and empty import history", async () => {
    let history: unknown = [
      { id: "import-1", filename: "readings.csv", status: "COMMITTED", imported_count: 12 },
    ];
    vi.stubGlobal(
      "fetch",
      vi.fn(async (input: RequestInfo | URL) => {
        const url = String(input);
        if (url.endsWith("/api/v1/organizations")) {
          return new Response(JSON.stringify([{ id: "org-1", name: "Atlas Org" }]), { status: 200 });
        }
        if (url.includes("/organizations/org-1") && url.includes("/imports")) {
          return new Response(JSON.stringify(history), { status: 200 });
        }
        if (url.includes("/organizations/org-1") && url.includes("/buildings")) {
          return new Response(JSON.stringify({ items: [] }), { status: 200 });
        }
        if (url.includes("/organizations/org-1")) {
          return new Response(JSON.stringify({ role: "ADMINISTRATOR" }), { status: 200 });
        }
        return new Response("{}", { status: 200 });
      }),
    );
    render(<Imports accessToken="test-token" />);
    fireEvent.change(await screen.findByLabelText("Import organization"), { target: { value: "org-1" } });
    expect(await screen.findByText(/readings.csv/)).toBeTruthy();

    cleanup();
    history = [];
    render(<Imports accessToken="test-token" />);
    fireEvent.change(await screen.findByLabelText("Import organization"), { target: { value: "org-1" } });
    expect(await screen.findByText("No imports yet.")).toBeTruthy();
  });

  it("renders import history API failures", async () => {
    vi.stubGlobal(
      "fetch",
      vi.fn(async (input: RequestInfo | URL) => {
        const url = String(input);
        if (url.endsWith("/api/v1/organizations")) {
          return new Response(JSON.stringify([{ id: "org-1", name: "Atlas Org" }]), { status: 200 });
        }
        if (url.includes("/organizations/org-1") && url.includes("/imports")) {
          return new Response(JSON.stringify({ detail: "History unavailable" }), { status: 500 });
        }
        if (url.includes("/organizations/org-1") && url.includes("/buildings")) {
          return new Response(JSON.stringify({ items: [] }), { status: 200 });
        }
        if (url.includes("/organizations/org-1")) {
          return new Response(JSON.stringify({ role: "ADMINISTRATOR" }), { status: 200 });
        }
        return new Response("{}", { status: 200 });
      }),
    );
    render(<Imports accessToken="test-token" />);
    fireEvent.change(await screen.findByLabelText("Import organization"), { target: { value: "org-1" } });
    expect((await screen.findByRole("alert")).textContent).toContain("History unavailable");
  });

  it("isolates import history and role controls when switching organizations", async () => {
    let resolveOrg1History!: (value: Response) => void;
    vi.stubGlobal(
      "fetch",
      vi.fn(async (input: RequestInfo | URL) => {
        const url = String(input);
        if (url.endsWith("/api/v1/organizations")) {
          return new Response(
            JSON.stringify([
              { id: "org-1", name: "Org One" },
              { id: "org-2", name: "Org Two" },
            ]),
            { status: 200 },
          );
        }
        if (url.includes("/organizations/org-1") && url.endsWith("/imports")) {
          return new Promise<Response>((resolve) => {
            resolveOrg1History = resolve;
          });
        }
        if (url.includes("/organizations/org-2") && url.endsWith("/imports")) {
          return new Response(
            JSON.stringify([{ id: "imp-2", filename: "org2.csv", status: "COMMITTED", imported_count: 4 }]),
            { status: 200 },
          );
        }
        if (url.includes("/organizations/org-1") && url.includes("/buildings")) {
          return new Response(JSON.stringify({ items: [{ id: "b-1", name: "Building One" }] }), { status: 200 });
        }
        if (url.includes("/organizations/org-2") && url.includes("/buildings")) {
          return new Response(JSON.stringify({ items: [{ id: "b-2", name: "Building Two" }] }), { status: 200 });
        }
        if (url.includes("/organizations/org-1")) {
          return new Response(JSON.stringify({ role: "ADMINISTRATOR" }), { status: 200 });
        }
        if (url.includes("/organizations/org-2")) {
          return new Response(JSON.stringify({ role: "VIEWER" }), { status: 200 });
        }
        return new Response("{}", { status: 200 });
      }),
    );
    render(<Imports accessToken="test-token" />);
    const orgSelect = await screen.findByLabelText("Import organization");
    fireEvent.change(orgSelect, { target: { value: "org-1" } });
    await screen.findByLabelText("Consumption CSV");

    fireEvent.change(orgSelect, { target: { value: "org-2" } });
    expect(await screen.findByText(/org2.csv/)).toBeTruthy();
    await screen.findByText("Only Administrators and Building Managers can import.");
    expect(screen.queryByLabelText("Consumption CSV")).toBeNull();

    // Resolve stale org-1 response after switching to org-2
    resolveOrg1History(
      new Response(JSON.stringify([{ id: "imp-1", filename: "org1-secret.csv", status: "COMMITTED", imported_count: 99 }]), {
        status: 200,
      }),
    );
    await new Promise((resolve) => setTimeout(resolve, 20));
    expect(screen.queryByText(/org1-secret.csv/)).toBeNull();
    expect(screen.getByText(/org2.csv/)).toBeTruthy();
  });

  it("renders commit success, failure and partial-import acknowledgement", async () => {
    let commitStatus = 200;
    let commitCalls = 0;
    const commitBodies: unknown[] = [];
    vi.stubGlobal(
      "fetch",
      vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
        const url = String(input);
        if (url.endsWith("/api/v1/organizations")) {
          return new Response(JSON.stringify([{ id: "org-1", name: "Atlas Org" }]), { status: 200 });
        }
        if (url.includes("/imports/preview")) {
          return new Response(JSON.stringify({
            import_id: "import-1",
            total_rows: 2,
            valid_rows: 1,
            invalid_rows: 1,
            duplicate_rows: 0,
            can_commit: true,
            rows: [
              { row_number: 2, raw: { value: "10" }, valid: true, duplicate: false, errors: [] },
              { row_number: 3, raw: { value: "-1" }, valid: false, duplicate: false, errors: ["Negative value"] },
            ],
          }), { status: 200 });
        }
        if (url.includes("/commit")) {
          commitCalls += 1;
          commitBodies.push(init?.body ? JSON.parse(String(init.body)) : null);
          if (commitStatus !== 200) return new Response(JSON.stringify({ detail: "Commit failed" }), { status: commitStatus });
          return new Response(JSON.stringify({ import_id: "import-1", status: "COMMITTED", imported_count: 1, duplicate_count: 0, invalid_count: 1 }), { status: 200 });
        }
        if (url.includes("/organizations/org-1") && url.endsWith("/imports")) {
          return new Response("[]", { status: 200 });
        }
        if (url.includes("/organizations/org-1") && url.includes("/buildings")) {
          return new Response(JSON.stringify({ items: [{ id: "building-1", name: "HQ" }] }), { status: 200 });
        }
        if (url.includes("/organizations/org-1")) {
          return new Response(JSON.stringify({ role: "ADMINISTRATOR" }), { status: 200 });
        }
        return new Response("{}", { status: 200 });
      }),
    );
    render(<Imports accessToken="test-token" />);
    fireEvent.change(await screen.findByLabelText("Import organization"), { target: { value: "org-1" } });
    fireEvent.change(await screen.findByLabelText("Import building"), { target: { value: "building-1" } });
    fireEvent.change(await screen.findByLabelText("Consumption CSV"), {
      target: { files: [new File(["timestamp"], "readings.csv", { type: "text/csv" })] },
    });
    fireEvent.click(screen.getByRole("button", { name: "Preview import" }));
    expect(await screen.findByText(/2 rows/)).toBeTruthy();
    const confirm = screen.getByRole("button", { name: "Confirm import" });
    expect((confirm as HTMLButtonElement).disabled).toBe(true);
    fireEvent.click(screen.getByRole("checkbox"));
    expect((confirm as HTMLButtonElement).disabled).toBe(false);
    fireEvent.click(confirm);
    fireEvent.click(confirm);
    expect(await screen.findByText(/Imported 1 readings/)).toBeTruthy();
    expect(commitCalls).toBe(1);
    expect(commitBodies[0]).toEqual({ acknowledge_invalid_rows: true });
    expect(screen.queryByRole("button", { name: "Confirm import" })).toBeNull();

    cleanup();
    commitStatus = 500;
    render(<Imports accessToken="test-token" />);
    fireEvent.change(await screen.findByLabelText("Import organization"), { target: { value: "org-1" } });
    fireEvent.change(await screen.findByLabelText("Import building"), { target: { value: "building-1" } });
    fireEvent.change(await screen.findByLabelText("Consumption CSV"), {
      target: { files: [new File(["timestamp"], "readings.csv", { type: "text/csv" })] },
    });
    fireEvent.click(screen.getByRole("button", { name: "Preview import" }));
    await screen.findByText(/2 rows/);
    fireEvent.click(screen.getByRole("checkbox"));
    fireEvent.click(screen.getByRole("button", { name: "Confirm import" }));
    expect((await screen.findByRole("alert")).textContent).toContain("Commit failed");
  });
});
