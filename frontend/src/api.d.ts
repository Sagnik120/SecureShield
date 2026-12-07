export interface ApiFailure {
  status: number
  error: string
  fields?: Record<string, string>
}

export const commit: string
export function getToken(): string | null
export function setToken(token: string | null): void
export function onUnauthorized(fn: () => void): () => void
export function api<T = unknown>(
  path: string,
  options?: { method?: string; body?: unknown; headers?: Record<string, string>; form?: FormData },
): Promise<T>
export function inr(n: number): string

declare global {
  interface Window {
    APP_CONFIG?: { apiUrl?: string; commit?: string }
  }
}
