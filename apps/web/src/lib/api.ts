"use client";

// Browser-side calls. Everything goes through this app's /api routes, which
// hold the session in HTTP-only cookies and forward to the Imperium API.
export type ApiErrorBody = {
  error: { code: string; message: string; request_id?: string | null; details?: unknown };
};

export class ApiError extends Error {
  constructor(
    public status: number,
    public code: string,
    message: string,
  ) {
    super(message);
  }
}

async function call<T>(url: string, init: RequestInit = {}): Promise<T> {
  const res = await fetch(url, { ...init, headers: { "content-type": "application/json", ...(init.headers ?? {}) } });
  if (res.status === 204) return undefined as T;
  const body = await res.json().catch(() => null);
  if (!res.ok) {
    const e = (body as ApiErrorBody | null)?.error;
    throw new ApiError(res.status, e?.code ?? "error", e?.message ?? "Something went wrong");
  }
  return body as T;
}

export const api = {
  get: <T>(path: string) => call<T>(`/api/proxy${path}`),
  post: <T>(path: string, data?: unknown) =>
    call<T>(`/api/proxy${path}`, { method: "POST", body: data === undefined ? undefined : JSON.stringify(data) }),
  put: <T>(path: string, data: unknown) => call<T>(`/api/proxy${path}`, { method: "PUT", body: JSON.stringify(data) }),
  del: <T>(path: string) => call<T>(`/api/proxy${path}`, { method: "DELETE" }),
  patch: <T>(path: string, data: unknown) => call<T>(`/api/proxy${path}`, { method: "PATCH", body: JSON.stringify(data) }),
  session: <T>(action: string, data?: unknown) =>
    call<T>(`/api/session/${action}`, { method: "POST", body: data === undefined ? undefined : JSON.stringify(data) }),
};

export type Me = {
  id: string;
  full_name: string;
  email: string;
  role: "founder" | "manager" | "employee";
  is_coordinator: boolean;
  is_knowledge_curator: boolean;
  is_backup_approver: boolean;
  must_change_password: boolean;
  two_factor_enabled: boolean;
};

export type SessionInfo = { next_step: string; mfa_factor_id: string | null; user: Me };

export function homeFor(me: Me) {
  return me.role === "founder" ? "/radar" : "/today";
}

export function routeAfter(s: SessionInfo) {
  if (s.next_step === "change_password") return "/change-password";
  if (s.next_step === "mfa_enroll") return "/two-factor";
  if (s.next_step === "mfa_verify") return `/two-factor?factor=${encodeURIComponent(s.mfa_factor_id ?? "")}`;
  return homeFor(s.user);
}
