# Instructions

- Following Playwright test failed.
- Explain why, be concise, respect Playwright best practices.
- Provide a snippet of code with the fix, if possible.

# Test info

- Name: auth.spec.ts >> stale organization permissions are invalidated
- Location: e2e\auth.spec.ts:95:1

# Error details

```
Error: locator.fill: Error: strict mode violation: getByLabel('Password') resolved to 2 elements:
    1) <input required="" name="password" type="password" class="atlas-input" aria-label="Password" placeholder="Enter your password"/> aka getByRole('textbox', { name: 'Password' })
    2) <button type="button" class="password-toggle" aria-label="Show password">Show</button> aka getByRole('button', { name: 'Show password' })

Call log:
  - waiting for getByLabel('Password')

```

# Test source

```ts
  4   | 
  5   | const api = "http://localhost:8000";
  6   | const password = "StrongPassword123!";
  7   | const fixtureSuffix = "portable-verification";
  8   | const repo = "C:\\Users\\Samuel NGOMBI\\Documents\\ATLAS BY NECTIVRA";
  9   | 
  10  | function provision(seed = true) {
  11  |   const windowsVenv = `${repo}\\backend\\.venv\\Scripts\\python.exe`;
  12  |   const python = process.env.E2E_PYTHON ?? (existsSync(windowsVenv) ? windowsVenv : "python");
  13  |   const output = execFileSync(
  14  |     python,
  15  |     [
  16  |       "scripts/provision_e2e.py",
  17  |       "--database-url",
  18  |       "postgresql+psycopg://nectivra:change-me@localhost:55432/nectivra_atlas",
  19  |       "--suffix",
  20  |       fixtureSuffix,
  21  |       ...(seed ? ["--seed"] : ["--cleanup"]),
  22  |     ],
  23  |     { cwd: `${repo}\\backend`, encoding: "utf8" },
  24  |   );
  25  |   return JSON.parse(output.trim()) as {
  26  |     switch_email: string;
  27  |     org_b_admin_email: string;
  28  |     org_a_id: string;
  29  |     org_b_id: string;
  30  |   };
  31  | }
  32  | 
  33  | test.beforeAll(() => {
  34  |   provision(true);
  35  | });
  36  | 
  37  | test.afterAll(() => {
  38  |   provision(false);
  39  | });
  40  | 
  41  | test("protected routes redirect unauthenticated users", async ({ page }) => {
  42  |   await page.goto("/organizations");
  43  |   await expect(page).toHaveURL(/\/login$/);
  44  | });
  45  | 
  46  | test("login page renders", async ({ page }) => {
  47  |   await page.goto("/login");
  48  |   await expect(page.getByRole("heading", { name: "Sign in" })).toBeVisible();
  49  | });
  50  | 
  51  | test("registration page has Atlas styling and responsive desktop layout", async ({ page }) => {
  52  |   await page.setViewportSize({ width: 1280, height: 800 });
  53  |   await page.goto("/register");
  54  |   await expect(page.getByRole("heading", { name: "Register" })).toBeVisible();
  55  |   const storyBackground = await page.locator(".auth-story").evaluate((element) => getComputedStyle(element).backgroundColor);
  56  |   const inputBorder = await page.getByLabel("Email").evaluate((element) => getComputedStyle(element).borderTopWidth);
  57  |   expect(storyBackground).not.toBe("rgba(0, 0, 0, 0)");
  58  |   expect(inputBorder).not.toBe("0px");
  59  | });
  60  | 
  61  | test("registration page has mobile layout", async ({ page }) => {
  62  |   await page.setViewportSize({ width: 390, height: 844 });
  63  |   await page.goto("/register");
  64  |   await expect(page.getByRole("heading", { name: "Register" })).toBeVisible();
  65  |   const mainWidth = await page.locator("main").evaluate((element) => element.getBoundingClientRect().width);
  66  |   expect(mainWidth).toBeLessThanOrEqual(390);
  67  | });
  68  | 
  69  | test("test user switches between administrator and analyst organizations", async ({ page, request }) => {
  70  |   const fixture = provision(true);
  71  |   await page.goto("/login");
  72  |   await page.getByLabel("Email").fill(fixture.switch_email);
  73  |   await page.getByLabel("Password").fill(password);
  74  |   await page.getByRole("button", { name: "Sign in" }).click();
  75  |   await expect(page).toHaveURL(/\/organizations$/);
  76  | 
  77  |   await page.getByLabel("Organization", { exact: true }).selectOption(fixture.org_a_id);
  78  |   await expect(page.getByText("Role: ADMINISTRATOR")).toBeVisible();
  79  |   await expect(page.getByRole("button", { name: "Administrative action" })).toBeVisible();
  80  | 
  81  |   await page.getByLabel("Organization", { exact: true }).selectOption(fixture.org_b_id);
  82  |   await expect(page.getByText("Role: ANALYST")).toBeVisible();
  83  |   await expect(page.getByRole("button", { name: "Administrative action" })).not.toBeVisible();
  84  | 
  85  |   const login = await request.post(`${api}/api/v1/auth/login`, { data: { email: fixture.switch_email, password } });
  86  |   expect(login.status()).toBe(200);
  87  |   const token = (await login.json()).access_token;
  88  |   const forbiddenUpdate = await request.patch(`${api}/api/v1/organizations/${fixture.org_b_id}`, {
  89  |     headers: { Authorization: `Bearer ${token}` },
  90  |     data: { name: "Unauthorized" },
  91  |   });
  92  |   expect(forbiddenUpdate.status()).toBe(403);
  93  | });
  94  | 
  95  | test("stale organization permissions are invalidated", async ({ page, request }) => {
  96  |   const fixture = provision(true);
  97  |   const switchLogin = await request.post(`${api}/api/v1/auth/login`, { data: { email: fixture.switch_email, password } });
  98  |   const switchToken = (await switchLogin.json()).access_token;
  99  |   const switchMe = await request.get(`${api}/api/v1/auth/me`, { headers: { Authorization: `Bearer ${switchToken}` } });
  100 |   const switchUser = await switchMe.json();
  101 | 
  102 |   await page.goto("/login");
  103 |   await page.getByLabel("Email").fill(fixture.switch_email);
> 104 |   await page.getByLabel("Password").fill(password);
      |                                     ^ Error: locator.fill: Error: strict mode violation: getByLabel('Password') resolved to 2 elements:
  105 |   await page.getByRole("button", { name: "Sign in" }).click();
  106 |   await expect(page).toHaveURL(/\/organizations$/);
  107 | 
  108 |   await page.getByLabel("Organization", { exact: true }).selectOption(fixture.org_a_id);
  109 |   await expect(page.getByText("Role: ADMINISTRATOR")).toBeVisible();
  110 |   await page.getByLabel("Organization", { exact: true }).selectOption(fixture.org_b_id);
  111 |   await expect(page.getByText("Role: ANALYST")).toBeVisible();
  112 |   await expect(page.getByRole("button", { name: "Administrative action" })).not.toBeVisible();
  113 | 
  114 |   const adminLogin = await request.post(`${api}/api/v1/auth/login`, { data: { email: fixture.org_b_admin_email, password } });
  115 |   const adminToken = (await adminLogin.json()).access_token;
  116 |   const memberships = await request.get(`${api}/api/v1/memberships/${fixture.org_b_id}`, {
  117 |     headers: { Authorization: `Bearer ${adminToken}` },
  118 |   });
  119 |   expect(memberships.status()).toBe(200);
  120 |   const target = (await memberships.json()).find((membership: { user_id: string }) => membership.user_id === switchUser.id);
  121 |   expect(target).toBeTruthy();
  122 |   const changedRole = await request.patch(`${api}/api/v1/memberships/${fixture.org_b_id}/${target.id}`, {
  123 |     headers: { Authorization: `Bearer ${adminToken}` },
  124 |     data: { role: "VIEWER" },
  125 |   });
  126 |   expect(changedRole.status()).toBe(200);
  127 | 
  128 |   const directUpdate = await request.patch(`${api}/api/v1/organizations/${fixture.org_b_id}`, {
  129 |     headers: { Authorization: `Bearer ${switchToken}` },
  130 |     data: { name: "Stale attempt" },
  131 |   });
  132 |   expect(directUpdate.status()).toBe(403);
  133 | 
  134 |   await page.getByLabel("Organization", { exact: true }).selectOption(fixture.org_a_id);
  135 |   await expect(page.getByText("Role: ADMINISTRATOR")).toBeVisible();
  136 |   await page.getByLabel("Organization", { exact: true }).selectOption(fixture.org_b_id);
  137 |   await expect(page.getByText("Role: VIEWER")).toBeVisible();
  138 | });
  139 | 
  140 | test("logout requires authentication for protected navigation", async ({ page }) => {
  141 |   const fixture = provision(true);
  142 |   await page.goto("/login");
  143 |   await page.getByLabel("Email").fill(fixture.switch_email);
  144 |   await page.getByLabel("Password").fill(password);
  145 |   await page.getByRole("button", { name: "Sign in" }).click();
  146 |   await expect(page).toHaveURL(/\/organizations$/);
  147 |   await page.getByRole("button", { name: "Logout" }).click();
  148 |   await page.goto("/organizations");
  149 |   await expect(page).toHaveURL(/\/login$/);
  150 | });
  151 | 
  152 | test("client organization manipulation cannot replace backend authorization", async ({ request }) => {
  153 |   const response = await request.get(`${api}/api/v1/organizations/00000000-0000-0000-0000-000000000000`);
  154 |   expect(response.status()).toBe(401);
  155 | });
  156 | 
  157 | test("administrator previews and commits a consumption CSV", async ({ page, request }) => {
  158 |   const fixture = provision(true);
  159 |   const login = await request.post(`${api}/api/v1/auth/login`, {
  160 |     data: { email: fixture.switch_email, password },
  161 |   });
  162 |   expect(login.status()).toBe(200);
  163 |   const token = (await login.json()).access_token;
  164 |   const building = await request.post(`${api}/api/v1/organizations/${fixture.org_a_id}/buildings`, {
  165 |     headers: { Authorization: `Bearer ${token}` },
  166 |     data: {
  167 |       name: "Import Playwright Building",
  168 |       address_line1: "1 Import Way",
  169 |       city: "Paris",
  170 |       postal_code: "75001",
  171 |       country: "France",
  172 |       building_type: "OFFICE",
  173 |     },
  174 |   });
  175 |   expect(building.status()).toBe(201);
  176 |   const buildingId = (await building.json()).id;
  177 | 
  178 |   await page.goto("/login");
  179 |   await page.getByLabel("Email").fill(fixture.switch_email);
  180 |   await page.getByLabel("Password").fill(password);
  181 |   await page.getByRole("button", { name: "Sign in" }).click();
  182 |   await page.getByRole("link", { name: "Imports" }).click();
  183 |   await page.getByLabel("Import organization").selectOption(fixture.org_a_id);
  184 |   await page.getByLabel("Import building").selectOption(buildingId);
  185 |   await page.getByLabel("Consumption CSV").setInputFiles({
  186 |     name: "consumption.csv",
  187 |     mimeType: "text/csv",
  188 |     buffer: Buffer.from(
  189 |       `timestamp,building_id,metric_type,value,unit\n2026-01-15T12:00:00Z,${buildingId},ELECTRICITY,125.5,kWh\n`,
  190 |     ),
  191 |   });
  192 |   await page.getByRole("button", { name: "Preview import" }).click();
  193 |   await expect(page.getByText(/1 rows/)).toBeVisible();
  194 |   await page.getByRole("button", { name: "Confirm import" }).click();
  195 |   await expect(page.getByText(/COMMITTED|imported/)).toBeVisible();
  196 | });
  197 | 
  198 | test("administrator registers and views a building", async ({ page }) => {
  199 |   const fixture = provision(true);
  200 |   await page.goto("/login");
  201 |   await page.getByLabel("Email").fill(fixture.switch_email);
  202 |   await page.getByLabel("Password").fill(password);
  203 |   await page.getByRole("button", { name: "Sign in" }).click();
  204 |   await expect(page).toHaveURL(/\/organizations$/);
```