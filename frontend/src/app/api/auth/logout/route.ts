/**
 * POST /api/auth/logout
 *
 * Clears the httpOnly refresh_token cookie.  The client is responsible for
 * discarding the access_token from sessionStorage.
 */
import { NextResponse } from "next/server";

export async function POST() {
  const response = NextResponse.json({ ok: true });
  response.cookies.delete("refresh_token");
  return response;
}
