/**
 * POST /api/auth/login
 *
 * Proxies the login request to the FastAPI backend, then:
 *  - Sets the `refresh_token` as an httpOnly, Secure, SameSite=Strict cookie
 *    so that it is never readable by JavaScript.
 *  - Returns `{ access_token, token_type }` as JSON so the client can store
 *    the short-lived access token in sessionStorage (cleared on tab close).
 */
import { NextRequest, NextResponse } from "next/server";

const BACKEND_URL = process.env.NEXT_PUBLIC_API_URL ?? "http://localhost:8000";
const IS_PROD = process.env.NODE_ENV === "production";

export async function POST(request: NextRequest) {
  const body = await request.json();

  const backendRes = await fetch(`${BACKEND_URL}/api/v1/auth/login`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(body),
  });

  if (!backendRes.ok) {
    const error = await backendRes.json().catch(() => ({ detail: "Login failed" }));
    return NextResponse.json(error, { status: backendRes.status });
  }

  const data = await backendRes.json();
  const { access_token, refresh_token, token_type } = data;

  const response = NextResponse.json({ access_token, token_type });

  if (refresh_token) {
    response.cookies.set("refresh_token", refresh_token, {
      httpOnly: true,
      secure: IS_PROD,
      sameSite: "strict",
      path: "/api/auth",
      // Match the backend REFRESH_TOKEN_EXPIRE_DAYS (default 7 days)
      maxAge: 7 * 24 * 60 * 60,
    });
  }

  return response;
}
