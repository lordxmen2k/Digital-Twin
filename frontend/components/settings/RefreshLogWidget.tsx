/**
 * RefreshLogWidget — v5.7.0
 *
 * Renders the OAuth token refresh audit log on /settings.
 * Shows the most recent 50 refresh attempts (per-user or
 * per-service filter). Helps the user understand why a
 * connection is failing ("we tried to refresh 3 times
 * and the provider rejected it").
 */
"use client";

import { useEffect, useState } from "react";
import { api, ApiError } from "../../app/api-client";
import { Loader2, CheckCircle2, XCircle, Clock } from "lucide-react";

type RefreshEntry = {
  user_id: string;
  service_id: string;
  credential_id: string;
  refreshed_at: number;
  success: boolean;
  error: string | null;
};

type RefreshLogData = {
  entries: RefreshEntry[];
};

export function RefreshLogWidget({ userId = "default" }: { userId?: string }) {
  const [data, setData] = useState<RefreshLogData | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [filter, setFilter] = useState<string>("");

  async function load() {
    try {
      const params = new URLSearchParams({ user_id: userId });
      if (filter) params.set("service_id", filter);
      const result = await api<RefreshLogData>(
        `/api/oauth/refresh-log?${params.toString()}`,
      );
      setData(result);
      setError(null);
    } catch (e) {
      setError(e instanceof ApiError ? e.message : String(e));
    }
  }

  useEffect(() => {
    load();
  }, [userId, filter]);

  if (error) {
    return (
      <div className="rounded-lg border border-red-200 bg-red-50 p-4">
        <p className="text-sm text-red-800">
          Couldn&apos;t load refresh log: {error}
        </p>
      </div>
    );
  }
  if (!data) {
    return (
      <div className="flex items-center gap-2 text-sm text-gray-500">
        <Loader2 className="h-4 w-4 animate-spin" />
        Loading refresh log…
      </div>
    );
  }

  return (
    <div className="rounded-lg border border-gray-200 bg-white p-4 space-y-3">
      <div className="flex items-center justify-between">
        <h3 className="text-base font-semibold text-gray-900">Token refresh log</h3>
        <select
          value={filter}
          onChange={(e) => setFilter(e.target.value)}
          className="rounded-md border border-gray-300 px-2 py-1 text-sm"
        >
          <option value="">All services</option>
          <option value="spotify">Spotify</option>
          <option value="strava">Strava</option>
          <option value="pocket">Pocket</option>
          <option value="notion">Notion</option>
          <option value="todoist">Todoist</option>
        </select>
      </div>
      <p className="text-sm text-gray-500">
        The butler keeps the OAuth connections alive by refreshing
        access tokens before they expire. The log shows the
        most recent attempts.
      </p>
      {data.entries.length === 0 ? (
        <p className="text-sm text-gray-500 italic">
          No refresh attempts yet. The first refresh will happen
          when the next background sweep runs (or when you
          connect a service).
        </p>
      ) : (
        <ul className="divide-y">
          {data.entries.slice(0, 50).map((e, i) => (
            <li key={`${e.credential_id}-${e.refreshed_at}-${i}`} className="py-2 text-sm">
              <div className="flex items-center gap-2">
                {e.success ? (
                  <CheckCircle2 className="h-4 w-4 text-green-500 flex-shrink-0" />
                ) : (
                  <XCircle className="h-4 w-4 text-red-500 flex-shrink-0" />
                )}
                <span className="font-medium text-gray-900">
                  {e.service_id}
                </span>
                <span className="inline-flex items-center gap-1 text-xs text-gray-500">
                  <Clock className="h-3 w-3" />
                  {formatRelativeTime(e.refreshed_at)}
                </span>
              </div>
              {e.error && (
                <p className="ml-6 mt-0.5 text-xs text-red-700">
                  {e.error}
                </p>
              )}
            </li>
          ))}
        </ul>
      )}
    </div>
  );
}

function formatRelativeTime(timestamp: number): string {
  const now = Date.now() / 1000;
  const seconds = Math.floor(now - timestamp);
  if (seconds < 60) return `${seconds}s ago`;
  if (seconds < 3600) return `${Math.floor(seconds / 60)}m ago`;
  if (seconds < 86400) return `${Math.floor(seconds / 3600)}h ago`;
  return `${Math.floor(seconds / 86400)}d ago`;
}
