/**
 * POST /api/auth/signup
 *
 * Proxies the signup request to the FastAPI backend, then:
 *  - Sets the `refresh_token` as an httpOnly, Secure, SameSite=Strict cookie.
 *  - Returns `{ access_token, token_type }` as JSON for sessionStorage.
 */
import { NextRequest, NextResponse } from "next/server";

const BACKEND_URL = process.env.NEXT_PUBLIC_API_URL ?? "http://localhost:8000";
const IS_PROD = process.env.NODE_ENV === "production";

export async function POST(request: NextRequest) {
  const body = await request.json();

  const backendRes = await fetch(`${BACKEND_URL}/api/v1/auth/signup`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(body),
  });

  if (!backendRes.ok) {
    const error = await backendRes.json().catch(() => ({ detail: "Signup failed" }));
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
      maxAge: 7 * 24 * 60 * 60,
    });
  }

  return response;
}
