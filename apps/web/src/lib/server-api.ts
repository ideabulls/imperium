import "server-only";
import { cookies } from "next/headers";

// The browser never holds tokens: they live in HTTP-only cookies set here,
// and every API call goes through /api/proxy, which adds them.
export const API_BASE = process.env.NEXT_PUBLIC_API_BASE_URL ?? "http://localhost:8000";
export const ACCESS = "imp_at";
export const REFRESH = "imp_rt";
const secure = process.env.NODE_ENV === "production";

export type Session = {
  access_token: string;
  refresh_token: string;
  expires_in: number;
  next_step: string;
  mfa_factor_id: string | null;
  user: Record<string, unknown>;
};

export async function storeSession(s: Session) {
  const jar = await cookies();
  jar.set(ACCESS, s.access_token, { httpOnly: true, secure, sameSite: "lax", path: "/", maxAge: s.expires_in });
  // Working-day sessions: everyone signs in once a day.
  jar.set(REFRESH, s.refresh_token, { httpOnly: true, secure, sameSite: "lax", path: "/", maxAge: 12 * 3600 });
}

export async function clearSession() {
  const jar = await cookies();
  jar.delete(ACCESS);
  jar.delete(REFRESH);
}

export function publicPart(s: Session) {
  return { next_step: s.next_step, mfa_factor_id: s.mfa_factor_id, user: s.user };
}
