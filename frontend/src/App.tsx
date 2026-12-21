/* eslint-disable @typescript-eslint/no-explicit-any */
import { FormEvent, useCallback, useEffect, useState } from "react";
import { BrowserRouter, Navigate, NavLink, Route, Routes, useNavigate } from "react-router-dom";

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
  return <main><h1>Nectivra Atlas</h1><h2>Sign in</h2><form onSubmit={submit}><input name="email" type="email" aria-label="Email" required /><input name="password" type="password" aria-label="Password" required /><button>Sign in</button></form>{error && <p role="alert">{error}</p>}<NavLink to="/register">Register</NavLink></main>;
}

function Register({ setAccessToken, setUser }: { setAccessToken: (token: string) => void; setUser: (user: any) => void }) {
  const navigate = useNavigate();
  const [error, setError] = useState("");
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
  return <main><h1>Nectivra Atlas</h1><h2>Register</h2><form onSubmit={submit}><input name="email" type="email" aria-label="Email" required /><input name="password" type="password" aria-label="Password" minLength={12} required /><input name="first_name" aria-label="First name" required /><input name="last_name" aria-label="Last name" required /><button>Create account</button></form>{error && <p role="alert">{error}</p>}<NavLink to="/login">Sign in</NavLink></main>;
}

function Protected({ accessToken, user, setAccessToken, setUser }: { accessToken: string; user: any; setAccessToken: (token: string | null) => void; setUser: (user: any) => void }) {
  async function logout() {
    try { await api("/api/v1/auth/logout", accessToken, { method: "POST" }); } finally { setAccessToken(null); setUser(null); }
  }
  return <main><h1>Nectivra Atlas</h1><nav><NavLink to="/organizations">Organizations</NavLink> <NavLink to="/buildings">Buildings</NavLink> <NavLink to="/imports">Imports</NavLink> <NavLink to="/profile">Profile</NavLink></nav>{user && <p>{user.first_name} {user.last_name}</p>}<button onClick={() => void logout()}>Logout</button><Routes><Route path="/organizations/*" element={<Organizations accessToken={accessToken} />} /><Route path="/buildings/*" element={<Buildings accessToken={accessToken} />} /><Route path="/imports/*" element={<Imports accessToken={accessToken} />} /><Route path="/profile" element={<Profile user={user} />} /></Routes></main>;
}

function Imports({ accessToken }: { accessToken: string }) {
  const [organizations, setOrganizations] = useState<any[]>([]);
  const [organizationId, setOrganizationId] = useState("");
  const [role, setRole] = useState("");
  const [buildings, setBuildings] = useState<any[]>([]);
  const [buildingId, setBuildingId] = useState("");
  const [file, setFile] = useState<File | null>(null);
  const [preview, setPreview] = useState<any>(null);
  const [history, setHistory] = useState<any[]>([]);
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);

  useEffect(() => {
    void api("/api/v1/organizations", accessToken).then(setOrganizations).catch((cause) => setError(String(cause)));
  }, [accessToken]);

  useEffect(() => {
    if (!organizationId) return;
    setPreview(null);
    setBuildingId("");
    void api(`/api/v1/organizations/${organizationId}`, accessToken).then((details) => setRole(details.role)).catch((cause) => setError(String(cause)));
    void api(`/api/v1/organizations/${organizationId}/buildings?page_size=100`, accessToken).then((page) => setBuildings(page.items)).catch((cause) => setError(String(cause)));
    void api(`/api/v1/organizations/${organizationId}/imports`, accessToken).then(setHistory).catch(() => setHistory([]));
  }, [accessToken, organizationId]);

  async function uploadPreview(event: FormEvent) {
    event.preventDefault();
    if (!file || !buildingId) return;
    setBusy(true);
    setError("");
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
      const body = await response.json();
      if (!response.ok) throw new Error(typeof body.detail === "string" ? body.detail : "Preview failed");
      setPreview(body);
    } catch (cause) {
      setError(cause instanceof Error ? cause.message : "Preview failed");
    } finally {
      setBusy(false);
    }
  }

  async function commitPreview() {
    if (!preview) return;
    setBusy(true);
    try {
      const summary = await api(`/api/v1/organizations/${organizationId}/imports/${preview.import_id}/commit`, accessToken, { method: "POST" });
      setPreview(null);
      setHistory(await api(`/api/v1/organizations/${organizationId}/imports`, accessToken));
      setError("");
      alert(`Imported ${summary.imported_count} readings`);
    } catch (cause) {
      setError(cause instanceof Error ? cause.message : "Commit failed");
    } finally {
      setBusy(false);
    }
  }

  const canImport = role === "ADMINISTRATOR" || role === "BUILDING_MANAGER";
  return (
    <section>
      <h2>Consumption imports</h2>
      <label>Organization <select aria-label="Import organization" value={organizationId} onChange={(event) => setOrganizationId(event.target.value)}><option value="">Select organization</option>{organizations.map((organization) => <option key={organization.id} value={organization.id}>{organization.name}</option>)}</select></label>
      {organizationId && <label>Building <select aria-label="Import building" value={buildingId} onChange={(event) => setBuildingId(event.target.value)}><option value="">Select building</option>{buildings.map((building) => <option key={building.id} value={building.id}>{building.name}</option>)}</select></label>}
      {organizationId && <a href="/consumption-template.csv" download>Download CSV template</a>}
      {error && <p role="alert">{error}</p>}
      {!canImport && organizationId && <p>Only Administrators and Building Managers can import.</p>}
      {canImport && <form onSubmit={uploadPreview}><input aria-label="Consumption CSV" type="file" accept=".csv,text/csv" onChange={(event) => setFile(event.target.files?.[0] ?? null)} /><button disabled={busy || !file || !buildingId}>Preview import</button></form>}
      {preview && <section><h3>Import preview</h3><p>{preview.total_rows} rows: {preview.valid_rows} valid, {preview.invalid_rows} invalid, {preview.duplicate_rows} duplicate</p><table><thead><tr><th>Row</th><th>Data</th><th>Status</th></tr></thead><tbody>{preview.rows.map((row: any) => <tr key={row.row_number}><td>{row.row_number}</td><td>{Object.values(row.raw).join(", ")}</td><td>{row.valid ? "Valid" : row.errors.join("; ") || "Duplicate"}</td></tr>)}</tbody></table>{preview.can_commit && <button onClick={() => void commitPreview()} disabled={busy}>Confirm import</button>}</section>}
      <h3>Import history</h3>{history.length === 0 ? <p>No imports yet.</p> : <ul>{history.map((item) => <li key={item.id}>{item.filename} — {item.status} — {item.imported_count} imported</li>)}</ul>}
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
    <section>
      <h2>Buildings</h2>
      <label>Organization <select aria-label="Building organization" value={organizationId} onChange={(event) => { setOrganizationId(event.target.value); setSelected(null); }}><option value="">Select organization</option>{organizations.map((organization) => <option key={organization.id} value={organization.id}>{organization.name}</option>)}</select></label>
      {organizationId && <>
        <input aria-label="Search buildings" value={search} onChange={(event) => setSearch(event.target.value)} placeholder="Search buildings" />
        {canManage && <button onClick={() => setShowCreate((value) => !value)}>Register building</button>}
        {error && <p role="alert">{error}</p>}
        {loading && <p>Loading buildings...</p>}
        {!loading && buildings.length === 0 && <p>No buildings match this organization.</p>}
        <div>{buildings.map((building) => <article key={building.id}><button onClick={() => setSelected(building)}>{building.name}</button><p>{building.city}, {building.country}</p></article>)}</div>
        {showCreate && <form onSubmit={createBuilding}>
          <input name="name" aria-label="Building name" required />
          <input name="address_line1" aria-label="Address" required />
          <input name="address_line2" aria-label="Address line 2" />
          <input name="city" aria-label="City" required />
          <input name="postal_code" aria-label="Postal code" required />
          <input name="country" aria-label="Country" required />
          <select name="building_type" aria-label="Building type" required>{["OFFICE","RESIDENTIAL","RETAIL","INDUSTRIAL","HOSPITALITY","EDUCATIONAL","HEALTHCARE","MIXED_USE","OTHER"].map((type) => <option key={type}>{type}</option>)}</select>
          <input name="surface_area_m2" aria-label="Surface area m2" type="number" min="0.01" step="0.01" />
          <input name="construction_year" aria-label="Construction year" type="number" min="1000" max="2100" />
          <input name="occupancy" aria-label="Occupancy" type="number" min="0" />
          <textarea name="description" aria-label="Description" />
          <button>Create building</button>
        </form>}
        {selected && <section><h3>{selected.name}</h3><p>{selected.address_line1}, {selected.city} {selected.postal_code}, {selected.country}</p><p>{selected.building_type}</p>{canManage && <><button onClick={() => setEditing((value) => !value)}>Edit</button><button onClick={() => void archiveBuilding(selected.id)}>Archive</button></>}{
          editing && <form onSubmit={updateBuilding}>
            <input name="name" aria-label="Edit building name" defaultValue={selected.name} required />
            <input name="address_line1" aria-label="Edit address" defaultValue={selected.address_line1} required />
            <input name="city" aria-label="Edit city" defaultValue={selected.city} required />
            <input name="postal_code" aria-label="Edit postal code" defaultValue={selected.postal_code} required />
            <input name="country" aria-label="Edit country" defaultValue={selected.country} required />
            <select name="building_type" aria-label="Edit building type" defaultValue={selected.building_type}>{["OFFICE","RESIDENTIAL","RETAIL","INDUSTRIAL","HOSPITALITY","EDUCATIONAL","HEALTHCARE","MIXED_USE","OTHER"].map((type) => <option key={type}>{type}</option>)}</select>
            <textarea name="description" aria-label="Edit description" defaultValue={selected.description ?? ""} />
            <button>Save building</button>
          </form>
        }</section>}
      </>}
    </section>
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
  return <section><h2>Organizations</h2><button onClick={() => void load()}>Refresh</button><select aria-label="Organization" value={selected} onChange={(event) => setSelected(event.target.value)}><option value="">Select</option>{organizations.map((item) => <option value={item.id} key={item.id}>{item.name}</option>)}</select><form onSubmit={createOrganization}><input name="name" aria-label="Organization name" required /><input name="slug" aria-label="Organization slug" required /><input name="description" aria-label="Organization description" /><button>Create organization</button></form>{createError && <p role="alert">{createError}</p>}<h2>Organization dashboard</h2>{selected && <OrganizationSettings accessToken={accessToken} organizationId={selected} />}</section>;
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
