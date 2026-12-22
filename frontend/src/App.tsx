/* eslint-disable @typescript-eslint/no-explicit-any */
import { FormEvent, useCallback, useEffect, useRef, useState } from "react";
import { BrowserRouter, Navigate, NavLink, Route, Routes, useNavigate } from "react-router-dom";
import { AtlasLogo, Button, Field, Input, PageHeader } from "./components/ui";

const apiBaseUrl = import.meta.env.VITE_API_BASE_URL ?? "http://localhost:8000";

function csrfToken() {
  return document.cookie
    .split("; ")
    .find((item) => item.startsWith("csrf_token="))
    ?.split("=")[1];
}

async function api(path: string, accessToken: string | null, options: RequestInit = {}, allowRefresh = true): Promise<any> {
  const request = async (token: string | null) =>
    fetch(`${apiBaseUrl}${path}`, {
      ...options,
      credentials: "include",
      headers: {
        "Content-Type": "application/json",
        ...(token ? { Authorization: `Bearer ${token}` } : {}),
        ...(csrfToken() ? { "X-CSRF-Token": csrfToken()! } : {}),
        ...(options.headers ?? {}),
      },
    });
  let response = await request(accessToken);
  if (response.status === 401 && allowRefresh && path !== "/api/v1/auth/refresh") {
    const refreshed = await fetch(`${apiBaseUrl}/api/v1/auth/refresh`, {
      method: "POST",
      credentials: "include",
      headers: csrfToken() ? { "X-CSRF-Token": csrfToken()! } : {},
    });
    if (!refreshed.ok) throw new Error("Session expired");
    const tokens = await refreshed.json();
    window.dispatchEvent(new CustomEvent("atlas-access-token", { detail: tokens.access_token }));
    response = await request(tokens.access_token);
  }
  if (!response.ok) {
    const body = await response.json().catch(() => ({}));
    throw new Error(typeof body.detail === "string" ? body.detail : "Request failed");
  }
  return response.status === 204 ? null : response.json();
}

function Shell() {
  const [accessToken, setAccessToken] = useState<string | null>(null);
  const [user, setUser] = useState<any>(null);

  useEffect(() => {
    const updateToken = (event: Event) => {
      setAccessToken((event as CustomEvent<string>).detail);
    };
    window.addEventListener("atlas-access-token", updateToken);
    return () => window.removeEventListener("atlas-access-token", updateToken);
  }, []);

  return (
    <BrowserRouter>
      <Routes>
        <Route path="/login" element={<Login setAccessToken={setAccessToken} setUser={setUser} />} />
        <Route path="/register" element={<Register setAccessToken={setAccessToken} setUser={setUser} />} />
        <Route path="/*" element={accessToken ? <Protected accessToken={accessToken} user={user} setAccessToken={setAccessToken} setUser={setUser} /> : <Navigate to="/login" />} />
      </Routes>
    </BrowserRouter>
  );
}

function Login({ setAccessToken, setUser }: { setAccessToken: (token: string) => void; setUser: (user: any) => void }) {
  const navigate = useNavigate();
  const [error, setError] = useState("");
  const [showPassword, setShowPassword] = useState(false);
  async function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const form = new FormData(event.currentTarget);
    try {
      const tokens = await api("/api/v1/auth/login", null, { method: "POST", body: JSON.stringify({ email: form.get("email"), password: form.get("password") }), }, false);
      setAccessToken(tokens.access_token);
      setUser(await api("/api/v1/auth/me", tokens.access_token));
      navigate("/organizations");
    } catch (cause) {
      setError(cause instanceof Error ? cause.message : "Login failed");
    }
  }
  return (
    <main className="auth-page">
      <section className="auth-story" aria-label="Nectivra Atlas">
        <AtlasLogo />
        <div className="auth-story-copy">
          <p className="auth-kicker">Energy intelligence for buildings</p>
          <h2>Turn operational data into confident decisions.</h2>
          <p>Monitor consumption, surface inefficiencies and coordinate action across every building in your portfolio.</p>
        </div>
        <p className="auth-story-note">Built for property teams, operators and energy consultants.</p>
      </section>
      <section className="auth-panel">
        <div className="auth-mobile-brand"><AtlasLogo /></div>
        <div className="auth-card">
          <p className="auth-eyebrow">Welcome back</p>
          <h1>Sign in</h1>
          <p className="auth-subtitle">Continue to your Atlas organization workspace.</p>
          <form onSubmit={submit}>
            <Field label="Work email">
              <Input name="email" type="email" aria-label="Email" placeholder="name@company.com" required />
            </Field>
            <Field label="Password">
              <div className="password-field">
                <Input name="password" type={showPassword ? "text" : "password"} aria-label="Password" placeholder="Enter your password" required />
                <button type="button" className="password-toggle" onClick={() => setShowPassword((value) => !value)} aria-label={showPassword ? "Conceal" : "Reveal"}>
                  {showPassword ? "Hide" : "Show"}
                </button>
              </div>
            </Field>
            {error && <p role="alert" className="auth-error">{error}</p>}
            <Button type="submit">Sign in</Button>
          </form>
          <p className="auth-switch">New to Atlas? <NavLink to="/register">Create an account</NavLink></p>
        </div>
      </section>
    </main>
  );
}

function Register({ setAccessToken, setUser }: { setAccessToken: (token: string) => void; setUser: (user: any) => void }) {
  const navigate = useNavigate();
  const [error, setError] = useState("");
  const [showPassword, setShowPassword] = useState(false);
  async function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const form = new FormData(event.currentTarget);
    const payload = { email: form.get("email"), password: form.get("password"), first_name: form.get("first_name"), last_name: form.get("last_name") };
    try {
      await api("/api/v1/auth/register", null, { method: "POST", body: JSON.stringify(payload) }, false);
      const tokens = await api("/api/v1/auth/login", null, { method: "POST", body: JSON.stringify({ email: payload.email, password: payload.password }) }, false);
      setAccessToken(tokens.access_token);
      setUser(await api("/api/v1/auth/me", tokens.access_token));
      navigate("/organizations");
    } catch (cause) {
      setError(cause instanceof Error ? cause.message : "Registration failed");
    }
  }
  return (
    <main className="auth-page">
      <section className="auth-story" aria-label="Nectivra Atlas">
        <AtlasLogo />
        <div className="auth-story-copy">
          <p className="auth-kicker">Energy intelligence for buildings</p>
          <h2>One clear view of portfolio performance.</h2>
          <p>Bring consumption, buildings and operational insight into a single reliable workspace.</p>
        </div>
        <p className="auth-story-note">Designed for practical, measurable action.</p>
      </section>
      <section className="auth-panel">
        <div className="auth-mobile-brand"><AtlasLogo /></div>
        <div className="auth-card auth-card-register">
          <p className="auth-eyebrow">Get started</p>
          <h1>Register</h1>
          <p className="auth-subtitle">Create your Atlas identity and organization workspace.</p>
          <form onSubmit={submit}>
            <div className="auth-name-grid">
              <Field label="First name"><Input name="first_name" aria-label="First name" placeholder="Sam" required /></Field>
              <Field label="Last name"><Input name="last_name" aria-label="Last name" placeholder="Ngombi" required /></Field>
            </div>
            <Field label="Work email"><Input name="email" type="email" aria-label="Email" placeholder="name@company.com" required /></Field>
            <Field label="Password" hint="Use at least 12 characters">
              <div className="password-field">
                <Input name="password" type={showPassword ? "text" : "password"} aria-label="Password" minLength={12} placeholder="Create a secure password" required />
                <button type="button" className="password-toggle" onClick={() => setShowPassword((value) => !value)} aria-label={showPassword ? "Conceal" : "Reveal"}>
                  {showPassword ? "Hide" : "Show"}
                </button>
              </div>
            </Field>
            {error && <p role="alert" className="auth-error">{error}</p>}
            <Button type="submit">Create account</Button>
          </form>
          <p className="auth-switch">Already have an account? <NavLink to="/login">Sign in</NavLink></p>
        </div>
      </section>
    </main>
  );
}

function Protected({ accessToken, user, setAccessToken, setUser }: { accessToken: string; user: any; setAccessToken: (token: string | null) => void; setUser: (user: any) => void }) {
  async function logout() {
    try { await api("/api/v1/auth/logout", accessToken, { method: "POST" }); } finally { setAccessToken(null); setUser(null); }
  }
  return (
    <div className="app-shell">
      <aside className="app-sidebar">
        <div className="app-sidebar-brand"><AtlasLogo compact={false} /></div>
        <nav className="app-nav" aria-label="Primary navigation">
          <NavLink to="/organizations" className="app-nav-item"><span aria-hidden="true">◎</span>Overview</NavLink>
          <NavLink to="/buildings" className="app-nav-item"><span aria-hidden="true">▦</span>Buildings</NavLink>
          <NavLink to="/imports" className="app-nav-item"><span aria-hidden="true">↥</span>Consumption / Imports</NavLink>
          <span className="app-nav-item app-nav-disabled" aria-disabled="true"><span aria-hidden="true">⌁</span>Analytics <small>Upcoming</small></span>
          <NavLink to="/organizations" className="app-nav-item"><span aria-hidden="true">⚙</span>Settings</NavLink>
        </nav>
        <div className="app-sidebar-account">
          <div className="app-avatar">{user?.first_name?.[0]}{user?.last_name?.[0]}</div>
          <div><strong>{user?.first_name} {user?.last_name}</strong><span>{user?.email}</span></div>
          <button type="button" onClick={() => void logout()} aria-label="Logout">↗</button>
        </div>
      </aside>
      <div className="app-workspace">
        <header className="app-topbar">
          <div className="app-mobile-brand"><AtlasLogo /></div>
          <div className="app-breadcrumb">Workspace <span>/</span> <strong>Atlas</strong></div>
          <button type="button" className="app-org-select" aria-label="Active organization">Organization <strong>Active</strong></button>
          <div className="app-topbar-profile">{user?.first_name?.[0]}{user?.last_name?.[0]}</div>
        </header>
        <main className="app-main">
          <Routes>
            <Route path="/organizations/*" element={<Organizations accessToken={accessToken} />} />
            <Route path="/buildings/*" element={<Buildings accessToken={accessToken} />} />
            <Route path="/imports/*" element={<Imports accessToken={accessToken} />} />
            <Route path="/profile" element={<Profile user={user} />} />
            <Route path="/" element={<Navigate to="/organizations" replace />} />
          </Routes>
        </main>
      </div>
    </div>
  );
}

export function Imports({ accessToken }: { accessToken: string }) {
  const [organizations, setOrganizations] = useState<any[]>([]);
  const [organizationId, setOrganizationId] = useState("");
  const [role, setRole] = useState("");
  const [buildings, setBuildings] = useState<any[]>([]);
  const [buildingId, setBuildingId] = useState("");
  const [file, setFile] = useState<File | null>(null);
  const [preview, setPreview] = useState<any>(null);
  const [history, setHistory] = useState<any[]>([]);
  const [historyLoading, setHistoryLoading] = useState(false);
  const [historyError, setHistoryError] = useState("");
  const [error, setError] = useState("");
  const [statusMessage, setStatusMessage] = useState("");
  const [busyAction, setBusyAction] = useState<"" | "preview" | "commit">("");
  const [acknowledgeInvalid, setAcknowledgeInvalid] = useState(false);
  const submittingRef = useRef(false);
  const busy = busyAction !== "";

  useEffect(() => {
    let active = true;
    void api("/api/v1/organizations", accessToken)
      .then((items) => {
        if (active) setOrganizations(items);
      })
      .catch((cause) => {
        if (active) setError(cause instanceof Error ? cause.message : String(cause));
      });
    return () => {
      active = false;
    };
  }, [accessToken]);

  useEffect(() => {
    let active = true;
    setRole("");
    setBuildings([]);
    setBuildingId("");
    setFile(null);
    setPreview(null);
    setHistory([]);
    setHistoryError("");
    setError("");
    setStatusMessage("");
    setAcknowledgeInvalid(false);
    if (!organizationId) {
      setHistoryLoading(false);
      return;
    }
    void api(`/api/v1/organizations/${organizationId}`, accessToken)
      .then((details) => {
        if (active) setRole(details.role);
      })
      .catch((cause) => {
        if (active) setError(cause instanceof Error ? cause.message : String(cause));
      });
    void api(`/api/v1/organizations/${organizationId}/buildings?page_size=100`, accessToken)
      .then((page) => {
        if (active) setBuildings(page.items);
      })
      .catch((cause) => {
        if (active) setError(cause instanceof Error ? cause.message : String(cause));
      });
    setHistoryLoading(true);
    void api(`/api/v1/organizations/${organizationId}/imports`, accessToken)
      .then((items) => {
        if (active) setHistory(items);
      })
      .catch((cause) => {
        if (active) setHistoryError(cause instanceof Error ? cause.message : "Unable to load history");
      })
      .finally(() => {
        if (active) setHistoryLoading(false);
      });
    return () => {
      active = false;
    };
  }, [accessToken, organizationId]);

  function selectFile(selected: File | undefined) {
    setError("");
    setStatusMessage("");
    setPreview(null);
    setAcknowledgeInvalid(false);
    if (!selected) {
      setFile(null);
      return;
    }
    if (!selected.name.toLowerCase().endsWith(".csv")) {
      setFile(null);
      setError("Choose a CSV file.");
      return;
    }
    if (selected.size === 0) {
      setFile(null);
      setError("The selected CSV file is empty.");
      return;
    }
    if (selected.size > 5 * 1024 * 1024) {
      setFile(null);
      setError("CSV files must be 5 MiB or smaller.");
      return;
    }
    setFile(selected);
  }

  async function uploadPreview(event: FormEvent) {
    event.preventDefault();
    if (!file || !buildingId || submittingRef.current) return;
    submittingRef.current = true;
    setBusyAction("preview");
    setError("");
    setStatusMessage("");
    setPreview(null);
    const form = new FormData();
    form.set("building_id", buildingId);
    form.set("file", file);
    try {
      const response = await fetch(`${apiBaseUrl}/api/v1/organizations/${organizationId}/imports/preview`, {
        method: "POST",
        credentials: "include",
        headers: {
          ...(accessToken ? { Authorization: `Bearer ${accessToken}` } : {}),
          ...(csrfToken() ? { "X-CSRF-Token": csrfToken()! } : {}),
        },
        body: form,
      });
      const body = await response.json().catch(() => ({}));
      if (!response.ok) throw new Error(typeof body.detail === "string" ? body.detail : "Preview failed");
      setAcknowledgeInvalid(false);
      setPreview(body);
    } catch (cause) {
      setError(cause instanceof Error ? cause.message : "Preview failed");
    } finally {
      submittingRef.current = false;
      setBusyAction("");
    }
  }

  async function commitPreview() {
    if (!preview || submittingRef.current) return;
    submittingRef.current = true;
    setBusyAction("commit");
    setError("");
    setStatusMessage("");
    try {
      const summary = await api(`/api/v1/organizations/${organizationId}/imports/${preview.import_id}/commit`, accessToken, {
        method: "POST",
        body: JSON.stringify({ acknowledge_invalid_rows: acknowledgeInvalid }),
      });
      setPreview(null);
      setAcknowledgeInvalid(false);
      setStatusMessage(`Imported ${summary.imported_count} readings.`);
      setHistoryLoading(true);
      setHistoryError("");
      try {
        setHistory(await api(`/api/v1/organizations/${organizationId}/imports`, accessToken));
      } catch (cause) {
        setHistoryError(cause instanceof Error ? cause.message : "Unable to load history");
      } finally {
        setHistoryLoading(false);
      }
    } catch (cause) {
      setError(cause instanceof Error ? cause.message : "Commit failed");
    } finally {
      submittingRef.current = false;
      setBusyAction("");
    }
  }

  const canImport = role === "ADMINISTRATOR" || role === "BUILDING_MANAGER";
  const showRestricted = Boolean(organizationId && role && !canImport);
  return (
    <section>
      <h2>Consumption imports</h2>
      <label>Organization <select aria-label="Import organization" value={organizationId} onChange={(event) => setOrganizationId(event.target.value)}><option value="">Select organization</option>{organizations.map((organization) => <option key={organization.id} value={organization.id}>{organization.name}</option>)}</select></label>
      {organizationId && <label>Building <select aria-label="Import building" value={buildingId} onChange={(event) => setBuildingId(event.target.value)}><option value="">Select building</option>{buildings.map((building) => <option key={building.id} value={building.id}>{building.name}</option>)}</select></label>}
      {organizationId && <a href="/consumption-template.csv" download>Download CSV template</a>}
      {error && <p role="alert">{error}</p>}
      {statusMessage && <p role="status">{statusMessage}</p>}
      {showRestricted && <p>Only Administrators and Building Managers can import.</p>}
      {canImport && <form onSubmit={uploadPreview}><input aria-label="Consumption CSV" type="file" accept=".csv,text/csv" onChange={(event) => selectFile(event.target.files?.[0])} /><button disabled={busy || !file || !buildingId}>Preview import</button></form>}
      {busyAction === "preview" && <p role="status">Generating preview...</p>}
      {busyAction === "commit" && <p role="status">Importing readings...</p>}
      {preview && <section><h3>Import preview</h3><p>{preview.total_rows} rows: {preview.valid_rows} valid, {preview.invalid_rows} invalid, {preview.duplicate_rows} duplicate</p>{preview.rows.length === 0 ? <p>No data rows found in this CSV.</p> : <table><thead><tr><th>Row</th><th>Data</th><th>Status</th></tr></thead><tbody>{preview.rows.map((row: any) => <tr key={row.row_number}><td>{row.row_number}</td><td>{Object.values(row.raw).join(", ")}</td><td>{row.valid ? "Valid" : row.errors.join("; ") || "Duplicate"}</td></tr>)}</tbody></table>}{preview.invalid_rows > 0 && <label><input type="checkbox" checked={acknowledgeInvalid} onChange={(event) => setAcknowledgeInvalid(event.target.checked)} /> Acknowledge invalid rows and import valid rows only</label>}{preview.can_commit && <button onClick={() => void commitPreview()} disabled={busy || (preview.invalid_rows > 0 && !acknowledgeInvalid)}>Confirm import</button>}</section>}
      <h3>Import history</h3>
      {!organizationId ? <p>Select an organization to view import history.</p> : historyLoading ? <p>Loading import history...</p> : historyError ? <p role="alert">{historyError}</p> : history.length === 0 ? <p>No imports yet.</p> : <ul>{history.map((item) => <li key={item.id}>{item.filename} — {item.status} — {item.imported_count} imported</li>)}</ul>}
    </section>
  );
}

function Buildings({ accessToken }: { accessToken: string }) {
  const [organizations, setOrganizations] = useState<any[]>([]);
  const [organizationId, setOrganizationId] = useState("");
  const [role, setRole] = useState("");
  const [buildings, setBuildings] = useState<any[]>([]);
  const [selected, setSelected] = useState<any>(null);
  const [search, setSearch] = useState("");
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState("");
  const [showCreate, setShowCreate] = useState(false);
  const [editing, setEditing] = useState(false);

  const loadOrganizations = useCallback(async () => {
    setOrganizations(await api("/api/v1/organizations", accessToken));
  }, [accessToken]);
  useEffect(() => { void loadOrganizations(); }, [loadOrganizations]);

  const loadBuildings = useCallback(async () => {
    if (!organizationId) return;
    setLoading(true);
    setError("");
    try {
      const details = await api(`/api/v1/organizations/${organizationId}`, accessToken);
      setRole(details.role);
      const page = await api(
        `/api/v1/organizations/${organizationId}/buildings?search=${encodeURIComponent(search)}&page_size=100`,
        accessToken,
      );
      setBuildings(page.items);
    } catch (cause) {
      setError(cause instanceof Error ? cause.message : "Unable to load buildings");
    } finally {
      setLoading(false);
    }
  }, [accessToken, organizationId, search]);
  useEffect(() => { void loadBuildings(); }, [loadBuildings]);

  async function createBuilding(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const form = new FormData(event.currentTarget);
    try {
      await api(`/api/v1/organizations/${organizationId}/buildings`, accessToken, {
        method: "POST",
        body: JSON.stringify({
          name: form.get("name"),
          address_line1: form.get("address_line1"),
          address_line2: form.get("address_line2") || null,
          city: form.get("city"),
          postal_code: form.get("postal_code"),
          country: form.get("country"),
          building_type: form.get("building_type"),
          surface_area_m2: form.get("surface_area_m2") || null,
          construction_year: form.get("construction_year") ? Number(form.get("construction_year")) : null,
          occupancy: form.get("occupancy") ? Number(form.get("occupancy")) : null,
          description: form.get("description") || null,
        }),
      });
      setShowCreate(false);
      await loadBuildings();
    } catch (cause) {
      setError(cause instanceof Error ? cause.message : "Unable to create building");
    }
  }

  async function archiveBuilding(buildingId: string) {
    if (!window.confirm("Archive this building?")) return;
    await api(`/api/v1/organizations/${organizationId}/buildings/${buildingId}/archive`, accessToken, { method: "POST" });
    setSelected(null);
    await loadBuildings();
  }

  async function updateBuilding(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (!selected) return;
    const form = new FormData(event.currentTarget);
    try {
      await api(`/api/v1/organizations/${organizationId}/buildings/${selected.id}`, accessToken, {
        method: "PATCH",
        body: JSON.stringify({
          name: form.get("name"),
          address_line1: form.get("address_line1"),
          city: form.get("city"),
          postal_code: form.get("postal_code"),
          country: form.get("country"),
          building_type: form.get("building_type"),
          description: form.get("description") || null,
        }),
      });
      setEditing(false);
      await loadBuildings();
    } catch (cause) {
      setError(cause instanceof Error ? cause.message : "Unable to update building");
    }
  }

  const canManage = role === "ADMINISTRATOR" || role === "BUILDING_MANAGER";
  return (
    <div className="product-page">
      <PageHeader eyebrow="Portfolio" title="Buildings" subtitle="Manage the buildings in this organization." actions={canManage && organizationId ? <Button onClick={() => setShowCreate((value) => !value)}>Add building</Button> : null} />
      <div className="toolbar">
        <select className="compact-select" aria-label="Building organization" value={organizationId} onChange={(event) => { setOrganizationId(event.target.value); setSelected(null); }}>
          <option value="">Select organization</option>
          {organizations.map((organization) => <option key={organization.id} value={organization.id}>{organization.name}</option>)}
        </select>
        <input className="search-input" aria-label="Search buildings" value={search} onChange={(event) => setSearch(event.target.value)} placeholder="Search" />
      </div>
      {organizationId && <>
        {error && <p role="alert">{error}</p>}
        {loading && <p>Loading buildings...</p>}
        {!loading && buildings.length === 0 && <div className="empty-state"><strong>No buildings</strong><span>Add the first building to this organization.</span>{canManage && <Button onClick={() => setShowCreate(true)}>Add building</Button>}</div>}
        {buildings.length > 0 && (
          <div className="data-table-wrap">
            <table className="data-table">
              <thead><tr><th>Building</th><th>Location</th><th>Type</th><th>Area</th><th>Status</th><th /></tr></thead>
              <tbody>
                {buildings.map((building) => (
                  <tr key={building.id}>
                    <td><button className="table-primary" onClick={() => setSelected(building)}>{building.name}</button></td>
                    <td>{building.city}, {building.country}</td>
                    <td>{building.building_type}</td>
                    <td>{building.surface_area_m2 ? `${building.surface_area_m2} m²` : "—"}</td>
                    <td><span className={`status ${building.archived_at ? "status-muted" : "status-active"}`}>{building.archived_at ? "Archived" : "Active"}</span></td>
                    <td>{canManage && <button className="table-action" onClick={() => setSelected(building)}>Open</button>}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
        {showCreate && <form onSubmit={createBuilding}>
          <input name="name" aria-label="Building name" required />
          <input name="address_line1" aria-label="Address" required />
          <input name="address_line2" aria-label="Address line 2" />
          <input name="city" aria-label="City" required />
          <input name="postal_code" aria-label="Postal code" required />
          <input name="country" aria-label="Country" required />
          <select name="building_type" aria-label="Building type" required>{["OFFICE", "RESIDENTIAL", "RETAIL", "INDUSTRIAL", "HOSPITALITY", "EDUCATIONAL", "HEALTHCARE", "MIXED_USE", "OTHER"].map((type) => <option key={type}>{type}</option>)}</select>
          <input name="surface_area_m2" aria-label="Surface area m2" type="number" min="0.01" step="0.01" />
          <input name="construction_year" aria-label="Construction year" type="number" min="1000" max="2100" />
          <input name="occupancy" aria-label="Occupancy" type="number" min="0" />
          <textarea name="description" aria-label="Description" />
          <Button type="submit">Create building</Button>
        </form>}
        {selected && <section className="detail-panel"><h3>{selected.name}</h3><p>{selected.address_line1}, {selected.city} {selected.postal_code}, {selected.country}</p><p>{selected.building_type}</p>{canManage && <><Button variant="secondary" onClick={() => setEditing((value) => !value)}>Edit</Button><Button variant="danger" onClick={() => void archiveBuilding(selected.id)}>Archive</Button></>}{
          editing && <form onSubmit={updateBuilding}>
            <input name="name" aria-label="Edit building name" defaultValue={selected.name} required />
            <input name="address_line1" aria-label="Edit address" defaultValue={selected.address_line1} required />
            <input name="city" aria-label="Edit city" defaultValue={selected.city} required />
            <input name="postal_code" aria-label="Edit postal code" defaultValue={selected.postal_code} required />
            <input name="country" aria-label="Edit country" defaultValue={selected.country} required />
            <select name="building_type" aria-label="Edit building type" defaultValue={selected.building_type}>{["OFFICE", "RESIDENTIAL", "RETAIL", "INDUSTRIAL", "HOSPITALITY", "EDUCATIONAL", "HEALTHCARE", "MIXED_USE", "OTHER"].map((type) => <option key={type}>{type}</option>)}</select>
            <textarea name="description" aria-label="Edit description" defaultValue={selected.description ?? ""} />
            <Button type="submit">Save building</Button>
          </form>
        }</section>}
      </>}
    </div>
  );
}

function Organizations({ accessToken }: { accessToken: string }) {
  const [organizations, setOrganizations] = useState<any[]>([]);
  const [selected, setSelected] = useState("");
  const [createError, setCreateError] = useState("");
  const load = useCallback(async () => {
    setOrganizations(await api("/api/v1/organizations", accessToken));
  }, [accessToken]);
  useEffect(() => { void load(); }, [load]);
  async function createOrganization(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const form = new FormData(event.currentTarget);
    try {
      const created = await api("/api/v1/organizations", accessToken, {
        method: "POST",
        body: JSON.stringify({
          name: form.get("name"),
          slug: form.get("slug"),
          description: form.get("description"),
        }),
      });
      setOrganizations((current) => [...current, created]);
      setSelected(created.id);
    } catch (cause) {
      setCreateError(cause instanceof Error ? cause.message : "Unable to create organization");
    }
  }
  return (
    <div className="product-page">
      <PageHeader eyebrow="Workspace" title="Organizations" subtitle="Choose or create an organization." actions={<Button variant="secondary" onClick={() => void load()}>Refresh</Button>} />
      {organizations.length === 0 ? (
        <div className="onboarding">
          <div className="onboarding-steps"><span className="active">1</span><i /><span>2</span><i /><span>3</span></div>
          <h2>Create your organization</h2>
          <p>An organization is the workspace for your buildings and consumption data.</p>
          <form onSubmit={createOrganization}>
            <Field label="Organization name"><Input name="name" aria-label="Organization name" required /></Field>
            <Field label="Slug"><Input name="slug" aria-label="Organization slug" required /></Field>
            <Field label="Description"><Input name="description" aria-label="Organization description" /></Field>
            {createError && <p role="alert">{createError}</p>}
            <Button type="submit">Create organization</Button>
          </form>
        </div>
      ) : (
        <>
          <div className="toolbar">
            <select className="compact-select" aria-label="Organization" value={selected} onChange={(event) => setSelected(event.target.value)}>
              <option value="">Select organization</option>
              {organizations.map((item) => <option value={item.id} key={item.id}>{item.name}</option>)}
            </select>
          </div>
          <details className="create-organization">
            <summary>Create organization</summary>
            <form onSubmit={createOrganization}>
              <Field label="Organization name"><Input name="name" aria-label="Organization name" required /></Field>
              <Field label="Slug"><Input name="slug" aria-label="Organization slug" required /></Field>
              <Field label="Description"><Input name="description" aria-label="Organization description" /></Field>
              {createError && <p role="alert">{createError}</p>}
              <Button type="submit">Create organization</Button>
            </form>
          </details>
          {selected && <OrganizationSettings accessToken={accessToken} organizationId={selected} />}
        </>
      )}
    </div>
  );
}

function OrganizationSettings({ accessToken, organizationId }: { accessToken: string; organizationId: string }) {
  const [details, setDetails] = useState<any>(null);
  const [members, setMembers] = useState<any[]>([]);
  useEffect(() => {
    setDetails(null);
    setMembers([]);
  }, [organizationId]);
  const load = useCallback(async () => {
    setDetails(null);
    setMembers([]);
    setDetails(await api(`/api/v1/organizations/${organizationId}`, accessToken));
    try { setMembers(await api(`/api/v1/memberships/${organizationId}`, accessToken)); } catch { setMembers([]); }
  }, [accessToken, organizationId]);
  useEffect(() => { void load(); }, [load]);
  async function removeMember(memberId: string) {
    await api(`/api/v1/memberships/${organizationId}/${memberId}`, accessToken, { method: "DELETE" });
    await load();
  }
  const isAdministrator = details?.role === "ADMINISTRATOR";
  return <section><h3>{details?.name ?? "Organization settings"} settings</h3><p>Role: {details?.role ?? "Loading"}</p><button onClick={() => void load()}>Reload</button>{isAdministrator && <button onClick={() => void load()}>Administrative action</button>}<ul>{members.map((member) => <li key={member.id}>{member.role} ({member.status}) {isAdministrator && <button onClick={() => void removeMember(member.id)}>Remove</button>}</li>)}</ul></section>;
}

function Profile({ user }: { user: any }) {
  return <section><h2>Profile</h2>{user && <><p>{user.email}</p><p>{user.first_name} {user.last_name}</p></>}</section>;
}

export default function App() {
  return <Shell />;
}
