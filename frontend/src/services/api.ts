/**
 * API client supporting both live local FastAPI backend (JWT authenticated)
 * and transparent deterministic Public Demo Mode when no live backend is attached.
 */

export interface LiveConnectionConfig {
  baseUrl: string;
  token: string | null;
  username: string | null;
  roles: string[];
}

export async function loginLiveApi(
  baseUrl: string,
  username: string,
  password: string
): Promise<{ access_token: string; roles: string[] }> {
  const cleanUrl = baseUrl.replace(/\/$/, "");
  const form = new URLSearchParams();
  form.set("username", username);
  form.set("password", password);

  const tokenRes = await fetch(`${cleanUrl}/api/v1/auth/token`, {
    method: "POST",
    headers: { "Content-Type": "application/x-www-form-urlencoded" },
    body: form.toString(),
  });
  if (!tokenRes.ok) {
    const err = await tokenRes.json().catch(() => ({ message: "Authentication failed" }));
    throw new Error(err.message || err.detail || `HTTP ${tokenRes.status}`);
  }
  const tokenData = await tokenRes.json();

  const meRes = await fetch(`${cleanUrl}/api/v1/auth/me`, {
    headers: { Authorization: `Bearer ${tokenData.access_token}` },
  });
  const meData = meRes.ok ? await meRes.json() : { roles: [] };
  return { access_token: tokenData.access_token, roles: meData.roles || [] };
}

export async function apiFetch<T>(
  baseUrl: string,
  token: string,
  path: string,
  init?: RequestInit
): Promise<T> {
  const cleanUrl = baseUrl.replace(/\/$/, "");
  const res = await fetch(`${cleanUrl}${path}`, {
    ...init,
    headers: {
      "Content-Type": "application/json",
      Authorization: `Bearer ${token}`,
      ...(init?.headers || {}),
    },
  });
  if (!res.ok) {
    const err = await res.json().catch(() => ({ message: `HTTP ${res.status}` }));
    throw new Error(err.message || err.detail || `Request failed (${res.status})`);
  }
  return (await res.json()) as T;
}
