// Typed client for the Imperium API. Types will be generated from the API's
// OpenAPI document into packages/api-types (Sprint 1); never written by hand.
const BASE = process.env.NEXT_PUBLIC_API_BASE_URL ?? "http://localhost:8000";

export type ApiErrorBody = {
  error: { code: string; message: string; request_id: string | null; details: unknown };
};

export class ApiError extends Error {
  constructor(
    public status: number,
    public body: ApiErrorBody,
  ) {
    super(body.error.message);
  }
}

export async function api<T>(path: string, init: RequestInit = {}): Promise<T> {
  const res = await fetch(`${BASE}/api/v1${path}`, {
    ...init,
    headers: { "content-type": "application/json", ...(init.headers ?? {}) },
    credentials: "include",
  });
  if (!res.ok) throw new ApiError(res.status, (await res.json()) as ApiErrorBody);
  return (await res.json()) as T;
}
