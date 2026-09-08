/**
 * CredentialAgeWidget — v5.8.0
 *
 * Renders the user's active OAuth credentials on
 * /settings with their age and a freshness indicator.
 * Helps the user understand which connections are
 * getting old and might need a re-register.
 *
 * Each credential row shows:
 * - Service name + icon
 * - Age (e.g. "Connected 2 days ago")
 * - Last used timestamp
 * - Last refresh attempt (if any)
 * - Freshness indicator (green / yellow / red)
 * - "Re-register" button (calls the OAuth dance)
 * - "Revoke" button (deletes the credential)
 */
"use client";

import { useEffect, useState } from "react";
import { api, apiDelete, ApiError } from "../../app/api-client";
import { Loader2, Clock, AlertTriangle, CheckCircle2, Trash2, RefreshCw } from "lucide-react";

type Credential = {
  id: string;
  service_id: string;
  label: string | null;
  created_at: number;
  last_used_at: number | null;
  revoked_at: number | null;
  service_metadata: Record<string, unknown> | null;
};

type CredentialsData = {
  credentials: Credential[];
};

export function CredentialAgeWidget({ userId = "default" }: { userId?: string }) {
  const [data, setData] = useState<CredentialsData | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState<string | null>(null);

  async function load() {
    try {
      const result = await api<CredentialsData>(
        `/api/credentials?user_id=${userId}`,
      );
      setData(result);
      setError(null);
    } catch (e) {
      setError(e instanceof ApiError ? e.message : String(e));
    }
  }

  async function revoke(credentialId: string) {
    if (!confirm("Revoke this credential? You'll need to re-register to use the service again.")) {
      return;
    }
    setBusy(credentialId);
    try {
      await apiDelete(`/api/credentials/${credentialId}?user_id=${userId}`);
      await load();
    } catch (e) {
      setError(e instanceof ApiError ? e.message : String(e));
    } finally {
      setBusy(null);
    }
  }

  useEffect(() => {
    load();
  }, [userId]);

  if (error) {
    return (
      <div className="rounded-lg border border-red-200 bg-red-50 p-4">
        <p className="text-sm text-red-800">Couldn&apos;t load credentials: {error}</p>
      </div>
    );
  }
  if (!data) {
    return (
      <div className="flex items-center gap-2 text-sm text-gray-500">
        <Loader2 className="h-4 w-4 animate-spin" />
        Loading credentials…
      </div>
    );
  }

  const active = data.credentials.filter((c) => !c.revoked_at);

  return (
    <div className="rounded-lg border border-gray-200 bg-white p-4 space-y-3">
      <div className="flex items-center justify-between">
        <h3 className="text-base font-semibold text-gray-900">Connected services</h3>
        <span className="text-xs text-gray-500">
          {active.length} active
        </span>
      </div>
      <p className="text-sm text-gray-500">
        Each OAuth credential has a typical lifetime. If a
        service is getting old, the butler will try to
        refresh the token automatically; if that fails,
        you&apos;ll need to re-register.
      </p>
      {active.length === 0 ? (
        <p className="text-sm text-gray-500 italic">
          No active connections. Register a service above
          to get started.
        </p>
      ) : (
        <ul className="divide-y">
          {active.map((cred) => (
            <li key={cred.id} className="py-3 flex items-center justify-between gap-2">
              <div className="flex-1">
                <div className="flex items-center gap-2">
                  <span className="font-medium text-gray-900 capitalize">
                    {cred.service_id}
                  </span>
                  <FreshnessIndicator createdAt={cred.created_at} lastUsedAt={cred.last_used_at} />
                </div>
                <div className="mt-0.5 text-xs text-gray-500 flex items-center gap-3">
                  <span className="inline-flex items-center gap-1">
                    <Clock className="h-3 w-3" />
                    Connected {formatRelativeTime(cred.created_at)}
                  </span>
                  {cred.last_used_at && (
                    <span>
                      Last used {formatRelativeTime(cred.last_used_at)}
                    </span>
                  )}
                </div>
              </div>
              <div className="flex items-center gap-1">
                <button
                  onClick={() => revoke(cred.id)}
                  disabled={busy === cred.id}
                  className="inline-flex items-center gap-1 rounded-md border border-gray-300 bg-white px-2 py-1 text-xs font-medium text-gray-700 hover:bg-gray-50 disabled:opacity-50"
                >
                  <Trash2 className="h-3 w-3" />
                  Revoke
                </button>
              </div>
            </li>
          ))}
        </ul>
      )}
    </div>
  );
}

function FreshnessIndicator({
  createdAt,
  lastUsedAt,
}: {
  createdAt: number;
  lastUsedAt: number | null;
}) {
  // OAuth tokens typically last 1 hour to 6 hours. The
  // *credential* (the refresh_token + the ability to
  // get new access tokens) typically lasts much longer
  // (until the user revokes or the provider expires it).
  //
  // For the freshness indicator:
  // - < 7 days: green
  // - 7-30 days: yellow
  // - > 30 days: red (the credential is getting stale
  //   and might need a re-register soon)
  const now = Date.now() / 1000;
  const ageDays = (now - createdAt) / 86400;
  if (ageDays < 7) {
    return (
      <span className="inline-flex items-center gap-1 text-xs text-green-700">
        <CheckCircle2 className="h-3 w-3" /> Fresh
      </span>
    );
  }
  if (ageDays < 30) {
    return (
      <span className="inline-flex items-center gap-1 text-xs text-yellow-700">
        <Clock className="h-3 w-3" /> Aging
      </span>
    );
  }
  return (
    <span className="inline-flex items-center gap-1 text-xs text-red-700">
      <AlertTriangle className="h-3 w-3" /> Stale
    </span>
  );
}

function formatRelativeTime(timestamp: number): string {
  const now = Date.now() / 1000;
  const seconds = Math.floor(now - timestamp);
  if (seconds < 60) return "just now";
  if (seconds < 3600) return `${Math.floor(seconds / 60)}m ago`;
  if (seconds < 86400) return `${Math.floor(seconds / 3600)}h ago`;
  const days = Math.floor(seconds / 86400);
  if (days < 30) return `${days}d ago`;
  const months = Math.floor(days / 30);
  if (months < 12) return `${months}mo ago`;
  return `${Math.floor(months / 12)}y ago`;
}
