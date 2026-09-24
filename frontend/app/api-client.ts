// API client with friendly error messages + transient-failure retry.
//
// Why this exists:
//   1. The default browser `fetch` throws "Failed to Fetch" on network
//      errors with no detail. We want users to see something useful.
//   2. Next.js dev-server hot-reload (Fast Refresh) briefly pauses request
//      handling (~100-200ms) to rebuild. Any request in that window comes
//      back as `ERR_FAILED`, which the browser misleadingly reports as a
//      CORS error because there was no response to verify headers on.
//      Auto-retry with backoff makes those blips invisible to users.

// Use relative URLs so requests go through Next.js rewrites
// (which proxy to the backend on the same origin). This avoids
// CORS issues entirely. NEXT_PUBLIC_API_URL is only used as a
// fallback for true cross-origin deployments.
const API = process.env.NEXT_PUBLIC_API_URL || "";

// Retry config: 3 attempts (2 retries) with exponential backoff.
// Tuned to absorb the typical Next.js dev-server busy windows:
//   - Fast Refresh hot-reload: ~100-300ms
//   - Route first-compile (new page): ~500-1500ms
//   - Module-level rebuild after dependency install: ~1-3s
// Total worst-case wait: ~5 seconds before giving up. Real outages
// (server actually down) still surface quickly because each attempt
// fails immediately if the connection is refused.
const MAX_ATTEMPTS = 3;
const RETRY_DELAYS_MS = [800, 2000];  // delays between attempts 1->2 and 2->3

export class ApiError extends Error {
  status: number;
  detail?: string;
  constructor(message: string, status: number, detail?: string) {
    super(message);
    this.name = "ApiError";
    this.status = status;
    this.detail = detail;
  }
}

// Distinguish between "the request never reached the server" (status 0,
// fetch() threw) and "the server responded with a real status". The
// former is the case where we retry; the latter is final.
function isNetworkFailure(e: unknown): boolean {
  if (!(e instanceof TypeError)) return false;
  // Chrome/Edge: "Failed to fetch". Firefox: "NetworkError when attempting
  // to fetch resource". Safari: "Load failed". All TypeError instances
  // thrown by fetch() on network/CORS/abort.
  return true;
}

function friendlyMessage(status: number, detail?: string): string {
  // status 0 = network failure (fetch threw). After retry exhaustion,
  // this means the server genuinely couldn't be reached. Don't blame CORS
  // specifically because the browser may have misreported that — the
  // truth is "we couldn't complete the request, possibly transient".
  if (status === 0) {
    return "The butler is taking a moment to respond. Please try again in a few seconds.";
  }
  // 401: not logged in (or session expired)
  if (status === 401) {
    return detail || "Your session has expired. Please log in again.";
  }
  // 403: forbidden
  if (status === 403) {
    return detail || "You don't have permission to do that.";
  }
  // 404: not found
  if (status === 404) {
    return detail || "We couldn't find what you were looking for.";
  }
  // 409: conflict (duplicate email, telegram id taken, etc.)
  if (status === 409) {
    return detail || "That conflicts with something that already exists.";
  }
  // 422 / 400: validation
  if (status === 400 || status === 422) {
    return detail || "Some of the information you entered isn't valid.";
  }
  // 429: rate limit
  if (status === 429) {
    return "You're going a bit fast. Please wait a moment and try again.";
  }
  // 500+: server bug
  if (status >= 500) {
    return "Our server had a hiccup. Please try again in a moment.";
  }
  // anything else
  return detail || `Something went wrong (HTTP ${status}).`;
}

// Single fetch attempt. Returns Response or throws (network failure).
async function attempt(
  path: string,
  init: RequestInit | undefined,
): Promise<Response> {
  return await fetch(`${API}${path}`, {
    ...init,
    credentials: "include",
    headers: { "Content-Type": "application/json", ...(init?.headers || {}) },
  });
}

// Core: fetch with retry on transient network failures. On success returns
// the parsed body. On final failure throws an ApiError with a friendly
// message. Retries ONLY on network failures (fetch() throws) — never on
// HTTP errors with a real status, because those are deterministic and the
// user needs to see them.
async function fetchWithRetry(
  path: string,
  init?: RequestInit,
): Promise<Response> {
  let lastErr: unknown = null;
  for (let attemptNum = 1; attemptNum <= MAX_ATTEMPTS; attemptNum++) {
    try {
      return await attempt(path, init);
    } catch (e) {
      lastErr = e;
      if (!isNetworkFailure(e)) {
        // Non-network error (shouldn't happen, but defensively rethrow).
        throw e;
      }
      if (attemptNum < MAX_ATTEMPTS) {
        // Wait with exponential backoff. This absorbs Next.js dev-server
        // busy windows (hot-reload, route first-compile, dep rebuild).
        const delay = RETRY_DELAYS_MS[attemptNum - 1] ?? 2000;
        await new Promise((r) => setTimeout(r, delay));
        continue;
      }
    }
  }
  // All attempts failed with network errors → throw the friendly error.
  // The browser may have misreported this as CORS but the truth is
  // "couldn't complete after N attempts"; the friendly message reflects
  // that without misleading the user about CORS specifically.
  throw new ApiError(
    friendlyMessage(0),
    0,
    lastErr instanceof Error ? lastErr.message : "Network error",
  );
}

export async function api<T = any>(path: string, init?: RequestInit): Promise<T> {
  const response = await fetchWithRetry(path, init);
  return handleResponse<T>(response);
}

// Convenience: POST with a JSON body
export async function apiPost<T = any>(path: string, body: any): Promise<T> {
  return api<T>(path, {
    method: "POST",
    body: JSON.stringify(body),
  });
}

// Convenience: PATCH with a JSON body
export async function apiPatch<T = any>(path: string, body: any): Promise<T> {
  return api<T>(path, {
    method: "PATCH",
    body: JSON.stringify(body),
  });
}

// Convenience: PUT with a JSON body (v5.5.0)
export async function apiPut<T = any>(path: string, body: any): Promise<T> {
  return api<T>(path, {
    method: "PUT",
    body: JSON.stringify(body),
  });
}

// Convenience: DELETE
export async function apiDelete<T = any>(path: string): Promise<T> {
  return api<T>(path, { method: "DELETE" });
}

async function handleResponse<T>(response: Response): Promise<T> {
  if (!response.ok) {
    let detail: string | undefined;
    try {
      const data = await response.json();
      detail = data.detail;
    } catch {
      try {
        detail = await response.text();
      } catch {
        // ignore
      }
    }
    throw new ApiError(
      friendlyMessage(response.status, detail),
      response.status,
      detail
    );
  }

  // Some endpoints (like DELETE) return 204 No Content
  if (response.status === 204) {
    return undefined as T;
  }

  return response.json();
}

// Helper for download endpoints
export async function apiDownload(path: string, filename: string): Promise<void> {
  // Downloads don't retry — the user already clicked a button and the
  // browser-native download UX is hard to retry cleanly. If it fails,
  // surface the error.
  const response = await fetch(`${API}${path}`, {
    credentials: "include",
  });
  if (!response.ok) {
    throw new ApiError(
      friendlyMessage(response.status),
      response.status
    );
  }
  const blob = await response.blob();
  const url = URL.createObjectURL(blob);
  const a = document.createElement("a");
  a.href = url;
  a.download = filename;
  document.body.appendChild(a);
  a.click();
  document.body.removeChild(a);
  URL.revokeObjectURL(url);
}
