// Every API call goes through this file (DEPLOYMENT_CONTRACT.md section 6).
// The base URL comes from window.APP_CONFIG.apiUrl (Cloud Run, written by nginx) or VITE_API_URL (local dev).
const config = window.APP_CONFIG || {};
const BASE = config.apiUrl || import.meta.env.VITE_API_URL || "";

export const commit = config.commit || "dev";

export function getToken() {
  try {
    return localStorage.getItem("token");
  } catch {
    return null;
  }
}

export function setToken(token) {
  try {
    if (token) localStorage.setItem("token", token);
    else localStorage.removeItem("token");
  } catch {
    /* storage unavailable */
  }
}

const listeners = new Set();
/** Called with no arguments whenever the server answers 401 (token missing or expired). */
export function onUnauthorized(fn) {
  listeners.add(fn);
  return () => listeners.delete(fn);
}

export async function api(path, { method = "GET", body, headers = {}, form } = {}) {
  const token = getToken();
  let res;
  try {
    res = await fetch(BASE + path, {
      method,
      headers: {
        ...(form ? {} : { "Content-Type": "application/json" }),
        ...(token ? { Authorization: `Bearer ${token}` } : {}),
        ...headers,
      },
      body: form || (body ? JSON.stringify(body) : undefined),
    });
  } catch {
    throw { status: 0, error: "Cannot reach the SecureShield service. Check your connection and try again." };
  }
  const data = await res.json().catch(() => ({}));
  if (res.status === 401 && token) {
    setToken(null);
    listeners.forEach((fn) => fn());
  }
  if (!res.ok) throw { status: res.status, error: "Something went wrong. Please try again", ...data };
  return data;
}

export const inr = (n) => "₹" + new Intl.NumberFormat("en-IN").format(n);
