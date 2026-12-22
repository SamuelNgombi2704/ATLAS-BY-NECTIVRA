import { execFileSync } from "node:child_process";
import { existsSync } from "node:fs";
import { expect, test } from "@playwright/test";

const api = "http://localhost:8000";
const password = "StrongPassword123!";
const fixtureSuffix = "portable-verification";
const repo = "C:\\Users\\Samuel NGOMBI\\Documents\\ATLAS BY NECTIVRA";

function provision(seed = true) {
  const windowsVenv = `${repo}\\backend\\.venv\\Scripts\\python.exe`;
  const python = process.env.E2E_PYTHON ?? (existsSync(windowsVenv) ? windowsVenv : "python");
  const output = execFileSync(
    python,
    [
      "scripts/provision_e2e.py",
      "--database-url",
      "postgresql+psycopg://nectivra:change-me@localhost:55432/nectivra_atlas",
      "--suffix",
      fixtureSuffix,
      ...(seed ? ["--seed"] : ["--cleanup"]),
    ],
    { cwd: `${repo}\\backend`, encoding: "utf8" },
  );
  return JSON.parse(output.trim()) as {
    switch_email: string;
    org_b_admin_email: string;
    org_a_id: string;
    org_b_id: string;
  };
}

test.beforeAll(() => {
  provision(true);
});

test.afterAll(() => {
  provision(false);
});

test("protected routes redirect unauthenticated users", async ({ page }) => {
  await page.goto("/organizations");
  await expect(page).toHaveURL(/\/login$/);
});

test("login page renders", async ({ page }) => {
  await page.goto("/login");
  await expect(page.getByRole("heading", { name: "Sign in" })).toBeVisible();
});

test("registration page has Atlas styling and responsive desktop layout", async ({ page }) => {
  await page.setViewportSize({ width: 1280, height: 800 });
  await page.goto("/register");
  await expect(page.getByRole("heading", { name: "Register" })).toBeVisible();
  const authPageBackground = await page.locator(".auth-page").evaluate((element) => getComputedStyle(element).backgroundColor);
  const inputBorder = await page.getByLabel("Email").evaluate((element) => getComputedStyle(element).borderTopWidth);
  expect(authPageBackground).not.toBe("rgba(0, 0, 0, 0)");
  expect(inputBorder).not.toBe("0px");
});

test("registration page has mobile layout", async ({ page }) => {
  await page.setViewportSize({ width: 390, height: 844 });
  await page.goto("/register");
  await expect(page.getByRole("heading", { name: "Register" })).toBeVisible();
  const mainWidth = await page.locator("main").evaluate((element) => element.getBoundingClientRect().width);
  expect(mainWidth).toBeLessThanOrEqual(390);
});

test("test user switches between administrator and analyst organizations", async ({ page, request }) => {
  const fixture = provision(true);
  await page.goto("/login");
  await page.getByLabel("Email").fill(fixture.switch_email);
  await page.getByLabel("Password").fill(password);
  await page.getByRole("button", { name: "Sign in" }).click();
  await expect(page).toHaveURL(/\/organizations$/);

  await page.getByLabel("Organization", { exact: true }).selectOption(fixture.org_a_id);
  await expect(page.getByText("Role: ADMINISTRATOR")).toBeVisible();
  await expect(page.getByRole("button", { name: "Administrative action" })).toBeVisible();

  await page.getByLabel("Organization", { exact: true }).selectOption(fixture.org_b_id);
  await expect(page.getByText("Role: ANALYST")).toBeVisible();
  await expect(page.getByRole("button", { name: "Administrative action" })).not.toBeVisible();

  const login = await request.post(`${api}/api/v1/auth/login`, { data: { email: fixture.switch_email, password } });
  expect(login.status()).toBe(200);
  const token = (await login.json()).access_token;
  const forbiddenUpdate = await request.patch(`${api}/api/v1/organizations/${fixture.org_b_id}`, {
    headers: { Authorization: `Bearer ${token}` },
    data: { name: "Unauthorized" },
  });
  expect(forbiddenUpdate.status()).toBe(403);
});

test("stale organization permissions are invalidated", async ({ page, request }) => {
  const fixture = provision(true);
  const switchLogin = await request.post(`${api}/api/v1/auth/login`, { data: { email: fixture.switch_email, password } });
  const switchToken = (await switchLogin.json()).access_token;
  const switchMe = await request.get(`${api}/api/v1/auth/me`, { headers: { Authorization: `Bearer ${switchToken}` } });
  const switchUser = await switchMe.json();

  await page.goto("/login");
  await page.getByLabel("Email").fill(fixture.switch_email);
  await page.getByLabel("Password").fill(password);
  await page.getByRole("button", { name: "Sign in" }).click();
  await expect(page).toHaveURL(/\/organizations$/);

  await page.getByLabel("Organization", { exact: true }).selectOption(fixture.org_a_id);
  await expect(page.getByText("Role: ADMINISTRATOR")).toBeVisible();
  await page.getByLabel("Organization", { exact: true }).selectOption(fixture.org_b_id);
  await expect(page.getByText("Role: ANALYST")).toBeVisible();
  await expect(page.getByRole("button", { name: "Administrative action" })).not.toBeVisible();

  const adminLogin = await request.post(`${api}/api/v1/auth/login`, { data: { email: fixture.org_b_admin_email, password } });
  const adminToken = (await adminLogin.json()).access_token;
  const memberships = await request.get(`${api}/api/v1/memberships/${fixture.org_b_id}`, {
    headers: { Authorization: `Bearer ${adminToken}` },
  });
  expect(memberships.status()).toBe(200);
  const target = (await memberships.json()).find((membership: { user_id: string }) => membership.user_id === switchUser.id);
  expect(target).toBeTruthy();
  const changedRole = await request.patch(`${api}/api/v1/memberships/${fixture.org_b_id}/${target.id}`, {
    headers: { Authorization: `Bearer ${adminToken}` },
    data: { role: "VIEWER" },
  });
  expect(changedRole.status()).toBe(200);

  const directUpdate = await request.patch(`${api}/api/v1/organizations/${fixture.org_b_id}`, {
    headers: { Authorization: `Bearer ${switchToken}` },
    data: { name: "Stale attempt" },
  });
  expect(directUpdate.status()).toBe(403);

  await page.getByLabel("Organization", { exact: true }).selectOption(fixture.org_a_id);
  await expect(page.getByText("Role: ADMINISTRATOR")).toBeVisible();
  await page.getByLabel("Organization", { exact: true }).selectOption(fixture.org_b_id);
  await expect(page.getByText("Role: VIEWER")).toBeVisible();
});

test("logout requires authentication for protected navigation", async ({ page }) => {
  const fixture = provision(true);
  await page.goto("/login");
  await page.getByLabel("Email").fill(fixture.switch_email);
  await page.getByLabel("Password").fill(password);
  await page.getByRole("button", { name: "Sign in" }).click();
  await expect(page).toHaveURL(/\/organizations$/);
  await page.getByRole("button", { name: "Logout" }).click();
  await page.goto("/organizations");
  await expect(page).toHaveURL(/\/login$/);
});

test("client organization manipulation cannot replace backend authorization", async ({ request }) => {
  const response = await request.get(`${api}/api/v1/organizations/00000000-0000-0000-0000-000000000000`);
  expect(response.status()).toBe(401);
});

test("administrator previews and commits a consumption CSV", async ({ page, request }) => {
  const fixture = provision(true);
  const login = await request.post(`${api}/api/v1/auth/login`, {
    data: { email: fixture.switch_email, password },
  });
  expect(login.status()).toBe(200);
  const token = (await login.json()).access_token;
  const building = await request.post(`${api}/api/v1/organizations/${fixture.org_a_id}/buildings`, {
    headers: { Authorization: `Bearer ${token}` },
    data: {
      name: "Import Playwright Building",
      address_line1: "1 Import Way",
      city: "Paris",
      postal_code: "75001",
      country: "France",
      building_type: "OFFICE",
    },
  });
  expect(building.status()).toBe(201);
  const buildingId = (await building.json()).id;

  await page.goto("/login");
  await page.getByLabel("Email").fill(fixture.switch_email);
  await page.getByLabel("Password").fill(password);
  await page.getByRole("button", { name: "Sign in" }).click();
  await page.getByRole("link", { name: "Imports" }).click();
  await page.getByLabel("Import organization").selectOption(fixture.org_a_id);
  await page.getByLabel("Import building").selectOption(buildingId);
  await page.getByLabel("Consumption CSV").setInputFiles({
    name: "consumption.csv",
    mimeType: "text/csv",
    buffer: Buffer.from(
      `timestamp,building_id,metric_type,value,unit\n2026-01-15T12:00:00Z,${buildingId},ELECTRICITY,125.5,kWh\n`,
    ),
  });
  await page.getByRole("button", { name: "Preview import" }).click();
  await expect(page.getByText(/1 rows/)).toBeVisible();
  await page.getByRole("button", { name: "Confirm import" }).click();
  await expect(page.getByText(/COMMITTED|imported/)).toBeVisible();
});

test("administrator registers and views a building", async ({ page }) => {
  const fixture = provision(true);
  await page.goto("/login");
  await page.getByLabel("Email").fill(fixture.switch_email);
  await page.getByLabel("Password").fill(password);
  await page.getByRole("button", { name: "Sign in" }).click();
  await expect(page).toHaveURL(/\/organizations$/);
  await page.getByRole("link", { name: "Buildings" }).click();
  await page.getByLabel("Building organization").selectOption(fixture.org_a_id);
  await page.getByRole("button", { name: "Add building" }).click();
  await page.getByLabel("Building name").fill("Atlas E2E Building");
  await page.getByLabel("Address", { exact: true }).fill("10 Atlas Street");
  await page.getByLabel("City").fill("Paris");
  await page.getByLabel("Postal code").fill("75002");
  await page.getByLabel("Country").fill("France");
  await page.getByLabel("Surface area m2").fill("850");
  await page.getByLabel("Construction year").fill("2020");
  await page.getByLabel("Occupancy").fill("75");
  await page.getByRole("button", { name: "Create building" }).click();
  await expect(page.getByRole("button", { name: "Atlas E2E Building" })).toBeVisible();
});

test("captures Atlas desktop and mobile visual review screens", async ({ page }) => {
  await page.setViewportSize({ width: 1440, height: 960 });
  await page.goto("/login");
  await page.screenshot({ path: "test-results/atlas-login-desktop.png", fullPage: true });
  await page.goto("/register");
  await page.screenshot({ path: "test-results/atlas-register-desktop.png", fullPage: true });

  await page.setViewportSize({ width: 390, height: 844 });
  await page.goto("/login");
  await page.screenshot({ path: "test-results/atlas-login-mobile.png", fullPage: true });
  await page.goto("/register");
  await page.screenshot({ path: "test-results/atlas-register-mobile.png", fullPage: true });

  const fixture = provision(true);
  await page.goto("/login");
  await page.getByLabel("Email").fill(fixture.switch_email);
  await page.getByLabel("Password").fill(password);
  await page.getByRole("button", { name: "Sign in" }).click();
  await expect(page).toHaveURL(/\/organizations$/);
  await page.setViewportSize({ width: 1440, height: 960 });
  await page.screenshot({ path: "test-results/atlas-organizations-desktop.png", fullPage: true });
  await page.getByRole("link", { name: "Buildings" }).click();
  await page.screenshot({ path: "test-results/atlas-buildings-desktop.png", fullPage: true });
  await page.getByRole("link", { name: "Consumption / Imports" }).click();
  await page.screenshot({ path: "test-results/atlas-imports-desktop.png", fullPage: true });
});
