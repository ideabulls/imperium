import { cookies } from "next/headers";
import { NextResponse } from "next/server";
import { ACCESS, API_BASE, REFRESH, storeSession, type Session } from "@/lib/server-api";

async function forward(req: Request, path: string, token?: string, body?: string) {
  const url = new URL(req.url);
  const headers: Record<string, string> = { "content-type": "application/json" };
  if (token) headers.authorization = `Bearer ${token}`;
  return fetch(`${API_BASE}/api/v1/${path}${url.search}`, {
    method: req.method,
    headers,
    body: req.method === "GET" || req.method === "HEAD" ? undefined : body,
    cache: "no-store",
  });
}

async function handle(req: Request, ctx: { params: Promise<{ path: string[] }> }) {
  const { path } = await ctx.params;
  const joined = path.join("/");
  if (joined.startsWith("auth/sign-in") || joined.startsWith("auth/refresh")) {
    return NextResponse.json({ error: { code: "not_found", message: "Use /api/session" } }, { status: 404 });
  }
  const jar = await cookies();
  const body = req.method === "GET" ? undefined : await req.text();
  let res = await forward(req, joined, jar.get(ACCESS)?.value, body);
  // Access token expired: refresh once with the refresh cookie and retry.
  const rt = jar.get(REFRESH)?.value;
  if (res.status === 401 && rt) {
    const r = await fetch(`${API_BASE}/api/v1/auth/refresh`, {
      method: "POST",
      headers: { "content-type": "application/json" },
      body: JSON.stringify({ refresh_token: rt }),
    });
    if (r.ok) {
      const s = (await r.json()) as Session;
      await storeSession(s);
      res = await forward(req, joined, s.access_token, body);
    }
  }
  if (res.status === 204) return new NextResponse(null, { status: 204 });
  return new NextResponse(await res.text(), {
    status: res.status,
    headers: { "content-type": res.headers.get("content-type") ?? "application/json" },
  });
}

export const GET = handle;
export const POST = handle;
export const PATCH = handle;
export const PUT = handle;
export const DELETE = handle;
export const dynamic = "force-dynamic";
