import axios, { AxiosInstance, AxiosRequestConfig } from "axios";

const BASE_URL = process.env.NEXT_PUBLIC_API_URL ?? "http://localhost:8000";

function createApiClient(): AxiosInstance {
  const instance = axios.create({
    baseURL: `${BASE_URL}/api/v1`,
    headers: { "Content-Type": "application/json" },
  });

  // Attach the short-lived access token (sessionStorage) to every request.
  instance.interceptors.request.use((config) => {
    if (typeof window !== "undefined") {
      const token = sessionStorage.getItem("access_token");
      if (token) {
        config.headers.Authorization = `Bearer ${token}`;
      }
    }
    return config;
  });

  // On 401, silently call the Next.js /api/auth/refresh Route Handler which
  // reads the httpOnly refresh_token cookie, gets a new access token from the
  // backend, and returns it.  The Route Handler also rotates the cookie.
  instance.interceptors.response.use(
    (res) => res,
    async (error) => {
      const original = error.config as AxiosRequestConfig & { _retry?: boolean };
      if (error.response?.status === 401 && !original._retry) {
        original._retry = true;
        try {
          const res = await fetch("/api/auth/refresh", { method: "POST" });
          if (res.ok) {
            const { access_token } = await res.json();
            sessionStorage.setItem("access_token", access_token);
            instance.defaults.headers.common.Authorization = `Bearer ${access_token}`;
            return instance(original);
          }
        } catch {
          // fall through to redirect
        }
        sessionStorage.removeItem("access_token");
        window.location.href = "/login";
      }
      return Promise.reject(error);
    }
  );

  return instance;
}

export const api = createApiClient();
export default api;
