// API client with friendly error messages.
//
// Why this exists: the default browser `fetch` throws "Failed to Fetch" on
// network errors with no detail. We want users to see "Couldn't reach the
// server — is it running?" instead.

const API = process.env.NEXT_PUBLIC_API_URL || "http://localhost:8000";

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

function friendlyMessage(status: number, detail?: string): string {
  // Network / CORS / server down
  if (status === 0) {
    return "Couldn't reach the server. Is it running on port 8000?";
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

export async function api<T = any>(path: string, init?: RequestInit): Promise<T> {
  let response: Response;
  try {
    response = await fetch(`${API}${path}`, {
      ...init,
      credentials: "include",  // send/receive cookies for auth
      headers: { "Content-Type": "application/json", ...(init?.headers || {}) },
    });
  } catch (e: any) {
    // Network failure (server down, DNS error, CORS, offline)
    throw new ApiError(
      friendlyMessage(0),
      0,
      e?.message || "Network error"
    );
  }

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
