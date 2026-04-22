/**
 * POST /api/auth/logout
 *
 * Clears the httpOnly refresh_token cookie.  The client is responsible for
 * discarding the access_token from sessionStorage.
 */
import { NextResponse } from "next/server";

export async function POST() {
  const response = NextResponse.json({ ok: true });
  // Must match the path used when the cookie was set (login/refresh Route Handlers)
  // so the browser recognises it as the same cookie and actually clears it.
  response.cookies.set("refresh_token", "", {
    httpOnly: true,
    secure: process.env.NODE_ENV === "production",
    sameSite: "strict",
    path: "/api/auth",
    maxAge: 0,
  });
  return response;
}
