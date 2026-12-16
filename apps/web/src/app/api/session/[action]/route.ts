import { cookies } from "next/headers";
import { NextResponse } from "next/server";
import { ACCESS, API_BASE, clearSession, publicPart, storeSession, type Session } from "@/lib/server-api";

// Calls that return a new session: the tokens go into cookies, never to the page.
const TARGET: Record<string, string> = {
  "sign-in": "/auth/sign-in",
  setup: "/auth/setup",
  "mfa-verify": "/auth/mfa/verify",
};

export async function POST(req: Request, ctx: { params: Promise<{ action: string }> }) {
  const { action } = await ctx.params;
  const jar = await cookies();
  if (action === "sign-out") {
    const at = jar.get(ACCESS)?.value;
    if (at) {
      await fetch(`${API_BASE}/api/v1/auth/sign-out`, { method: "POST", headers: { authorization: `Bearer ${at}` } }).catch(() => null);
    }
    await clearSession();
    return new NextResponse(null, { status: 204 });
  }
  const path = TARGET[action];
  if (!path) return NextResponse.json({ error: { code: "not_found", message: "Unknown action" } }, { status: 404 });
  const headers: Record<string, string> = { "content-type": "application/json" };
  const at = jar.get(ACCESS)?.value;
  if (action === "mfa-verify" && at) headers.authorization = `Bearer ${at}`;
  const res = await fetch(`${API_BASE}/api/v1${path}`, { method: "POST", headers, body: await req.text() });
  const body = await res.json();
  if (!res.ok) return NextResponse.json(body, { status: res.status });
  await storeSession(body as Session);
  return NextResponse.json(publicPart(body as Session));
}

export const dynamic = "force-dynamic";
