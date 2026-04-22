/**
 * POST /api/auth/refresh
 *
 * Reads the httpOnly `refresh_token` cookie, exchanges it with the FastAPI
 * backend for a new token pair, rotates the cookie, and returns the new
 * access token in the JSON body.
 *
 * The client calls this transparently whenever a 401 is received.
 */
import { NextRequest, NextResponse } from "next/server";

const BACKEND_URL = process.env.NEXT_PUBLIC_API_URL ?? "http://localhost:8000";
const IS_PROD = process.env.NODE_ENV === "production";

export async function POST(request: NextRequest) {
  const refreshToken = request.cookies.get("refresh_token")?.value;

  if (!refreshToken) {
    return NextResponse.json({ detail: "No refresh token" }, { status: 401 });
  }

  const backendRes = await fetch(`${BACKEND_URL}/api/v1/auth/refresh`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ refresh_token: refreshToken }),
  });

  if (!backendRes.ok) {
    const error = await backendRes.json().catch(() => ({ detail: "Token refresh failed" }));
    const response = NextResponse.json(error, { status: backendRes.status });
    // Clear the stale cookie on failure
    response.cookies.delete("refresh_token");
    return response;
  }

  const data = await backendRes.json();
  const { access_token, refresh_token: newRefreshToken, token_type } = data;

  const response = NextResponse.json({ access_token, token_type });

  if (newRefreshToken) {
    response.cookies.set("refresh_token", newRefreshToken, {
      httpOnly: true,
      secure: IS_PROD,
      sameSite: "strict",
      path: "/api/auth",
      maxAge: 7 * 24 * 60 * 60,
    });
  }

  return response;
}
