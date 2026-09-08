/**
 * DashboardWidget — v6.0
 *
 * Per-user dashboard summary. Shows:
 * - Active / revoked credentials
 * - Soon-expiring credentials (next 7 days)
 * - Facts count
 * - Conversations count
 * - Voice mirrored status
 * - Uptime
 * - Next credential refresh time
 */
"use client";

import { useEffect, useState } from "react";
import { api, ApiError } from "../app/api-client";
import { Loader2, Key, BookText, MessageSquare, Mic, Clock, RefreshCw } from "lucide-react";

type Dashboard = {
  user_id: string;
  generated_at: number;
  active_credentials: number;
  revoked_credentials: number;
  soon_expiring_credentials: number;
  facts_count: number;
  conversations_count: number;
  voice_mirrored: boolean;
  installed_at: number;
  uptime_seconds: number;
  next_credential_refresh_at: number | null;
};

export function DashboardWidget({ userId = "default" }: { userId?: string }) {
  const [data, setData] = useState<Dashboard | null>(null);
  const [error, setError] = useState<string | null>(null);

  async function load() {
    try {
      const result = await api<Dashboard>(
        `/api/dashboard?user_id=${userId}`,
      );
      setData(result);
      setError(null);
    } catch (e) {
      setError(e instanceof ApiError ? e.message : String(e));
    }
  }

  useEffect(() => {
    load();
  }, [userId]);

  if (error) {
    return (
      <div className="rounded-lg border border-red-200 bg-red-50 p-4">
        <p className="text-sm text-red-800">Dashboard error: {error}</p>
      </div>
    );
  }
  if (!data) {
    return (
      <div className="flex items-center gap-2 text-sm text-gray-500">
        <Loader2 className="h-4 w-4 animate-spin" />
        Loading dashboard…
      </div>
    );
  }

  return (
    <div className="rounded-lg border border-gray-200 bg-white p-4 space-y-3">
      <h3 className="text-base font-semibold text-gray-900">
        Your butler
      </h3>
      <div className="grid grid-cols-2 sm:grid-cols-3 gap-3">
        <Stat
          icon={<Key className="h-4 w-4" />}
          label="Active credentials"
          value={data.active_credentials}
          sub={`${data.revoked_credentials} revoked`}
        />
        <Stat
          icon={<Key className="h-4 w-4" />}
          label="Soon to expire"
          value={data.soon_expiring_credentials}
          sub="next 7 days"
        />
        <Stat
          icon={<BookText className="h-4 w-4" />}
          label="Facts stored"
          value={data.facts_count}
          sub=""
        />
        <Stat
          icon={<MessageSquare className="h-4 w-4" />}
          label="Conversations"
          value={data.conversations_count}
          sub=""
        />
        <Stat
          icon={<Mic className="h-4 w-4" />}
          label="Voice mirror"
          value={data.voice_mirrored ? "Yes" : "No"}
          sub=""
        />
        <Stat
          icon={<Clock className="h-4 w-4" />}
          label="Uptime"
          value={formatUptime(data.uptime_seconds)}
          sub=""
        />
      </div>
      {data.next_credential_refresh_at && (
        <p className="text-xs text-gray-500 flex items-center gap-1">
          <RefreshCw className="h-3 w-3" />
          Next credential refresh:{" "}
          {formatRelativeTime(data.next_credential_refresh_at)}
        </p>
      )}
    </div>
  );
}

function Stat({
  icon,
  label,
  value,
  sub,
}: {
  icon: React.ReactNode;
  label: string;
  value: string | number;
  sub: string;
}) {
  return (
    <div className="rounded-md border border-gray-200 bg-gray-50 p-3">
      <div className="flex items-center gap-1 text-xs font-medium text-gray-500">
        {icon}
        {label}
      </div>
      <div className="mt-1 text-lg font-semibold text-gray-900">
        {value}
      </div>
      {sub && <div className="text-xs text-gray-500">{sub}</div>}
    </div>
  );
}

function formatUptime(seconds: number): string {
  if (seconds < 60) return `${Math.floor(seconds)}s`;
  if (seconds < 3600) return `${Math.floor(seconds / 60)}m`;
  if (seconds < 86400) return `${Math.floor(seconds / 3600)}h`;
  return `${Math.floor(seconds / 86400)}d`;
}

function formatRelativeTime(timestamp: number): string {
  const now = Date.now() / 1000;
  const seconds = Math.floor(timestamp - now);
  if (seconds < 0) {
    if (-seconds < 60) return "now";
    if (-seconds < 3600) return `in ${Math.floor(-seconds / 60)}m`;
    return `in ${Math.floor(-seconds / 3600)}h`;
  }
  return `${Math.floor(seconds / 60)}m`;
}
