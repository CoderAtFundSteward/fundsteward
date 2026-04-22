/**
 * Client-side auth utilities.
 *
 * Token storage strategy
 * ----------------------
 * - access_token  → sessionStorage   (cleared on tab close; 15-min TTL)
 * - refresh_token → httpOnly cookie  (set/cleared by Next.js Route Handlers;
 *                                     never accessible to JavaScript)
 *
 * All network calls for login/signup/refresh/logout go through the Next.js
 * Route Handlers at /api/auth/* so the backend URL is never exposed to the
 * browser and the httpOnly cookie can be set server-side.
 */
import { api } from "./api";
import type { TokenResponse, User } from "@/types";

// ── Token helpers ──────────────────────────────────────────────────────────

export function getAccessToken(): string | null {
  if (typeof window === "undefined") return null;
  return sessionStorage.getItem("access_token");
}

export function setAccessToken(token: string): void {
  sessionStorage.setItem("access_token", token);
}

export function clearAccessToken(): void {
  sessionStorage.removeItem("access_token");
}

export function isAuthenticated(): boolean {
  return !!getAccessToken();
}

// ── Auth actions ───────────────────────────────────────────────────────────

export async function login(email: string, password: string): Promise<TokenResponse> {
  const res = await fetch("/api/auth/login", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ email, password }),
  });
  if (!res.ok) {
    const err = await res.json().catch(() => ({ detail: "Login failed" }));
    throw new Error(err.detail ?? "Login failed");
  }
  const data: TokenResponse = await res.json();
  // refresh_token is set as an httpOnly cookie by the Route Handler
  setAccessToken(data.access_token);
  return data;
}

export async function signup(
  email: string,
  password: string,
  full_name?: string,
): Promise<TokenResponse> {
  const res = await fetch("/api/auth/signup", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ email, password, full_name }),
  });
  if (!res.ok) {
    const err = await res.json().catch(() => ({ detail: "Signup failed" }));
    throw new Error(err.detail ?? "Signup failed");
  }
  const data: TokenResponse = await res.json();
  setAccessToken(data.access_token);
  return data;
}

export async function refreshAccessToken(): Promise<string | null> {
  const res = await fetch("/api/auth/refresh", { method: "POST" });
  if (!res.ok) return null;
  const data = await res.json();
  if (data.access_token) {
    setAccessToken(data.access_token);
    return data.access_token;
  }
  return null;
}

export async function logout(): Promise<void> {
  clearAccessToken();
  await fetch("/api/auth/logout", { method: "POST" }).catch(() => {});
  window.location.href = "/login";
}

export async function getMe(): Promise<User> {
  const { data } = await api.get<User>("/auth/me");
  return data;
}
