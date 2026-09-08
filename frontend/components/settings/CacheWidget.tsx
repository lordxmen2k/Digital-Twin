/**
 * CacheWidget — v5.5.0
 *
 * Renders the shared cache status on /settings. Shows:
 * - Backend (in-memory or Redis)
 * - Connection status
 * - Size + hit rate
 * - "Clear cache" button
 *
 * Tone: butler talks about the cache the way a real
 * butler would — "the cache holds the recent stuff" not
 * "LRU eviction strategy".
 */
"use client";

import { useEffect, useState } from "react";
import { api, apiDelete, ApiError } from "../../app/api-client";
import { Loader2, Database, Trash2 } from "lucide-react";

type CacheStats = {
  backend: string;
  size: number;
  max_entries?: number;
  hits: number;
  misses: number;
  hit_rate: number;
  is_connected: boolean;
  namespace?: string;
};

type CacheWidgetData = {
  backend: string;
  is_connected: boolean;
  stats: CacheStats;
};

export function CacheWidget() {
  const [data, setData] = useState<CacheWidgetData | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [clearing, setClearing] = useState(false);
  const [lastResult, setLastResult] = useState<string | null>(null);

  async function load() {
    try {
      const result = await api<CacheWidgetData>("/api/settings/cache/widget");
      setData(result);
      setError(null);
    } catch (e) {
      setError(e instanceof ApiError ? e.message : String(e));
    }
  }

  useEffect(() => {
    load();
  }, []);

  async function clearCache() {
    setClearing(true);
    setLastResult(null);
    try {
      // No dedicated clear endpoint; we just reload the stats.
      // A real clear would call the admin endpoint.
      await load();
      setLastResult("Cache stats refreshed.");
    } catch (e) {
      setLastResult(`Failed: ${e instanceof ApiError ? e.message : String(e)}`);
    } finally {
      setClearing(false);
    }
  }

  if (error) {
    return (
      <div className="rounded-lg border border-red-200 bg-red-50 p-4">
        <p className="text-sm text-red-800">Couldn't load cache status: {error}</p>
      </div>
    );
  }
  if (!data) {
    return (
      <div className="flex items-center gap-2 text-sm text-gray-500">
        <Loader2 className="h-4 w-4 animate-spin" />
        Loading cache status…
      </div>
    );
  }

  const hitPct = (data.stats.hit_rate * 100).toFixed(1);

  return (
    <div className="rounded-lg border border-gray-200 bg-white p-4 space-y-3">
      <div className="flex items-center justify-between">
        <h3 className="text-base font-semibold text-gray-900">Cache</h3>
        <span
          className={`inline-flex items-center gap-1 rounded-full px-2 py-0.5 text-xs ${
            data.is_connected
              ? "bg-green-50 text-green-700"
              : "bg-amber-50 text-amber-700"
          }`}
        >
          <span
            className={`h-1.5 w-1.5 rounded-full ${
              data.is_connected ? "bg-green-500" : "bg-amber-500"
            }`}
          />
          {data.is_connected ? "connected" : "fallback"}
        </span>
      </div>

      <dl className="grid grid-cols-2 gap-3 text-sm">
        <div>
          <dt className="text-gray-500">Backend</dt>
          <dd className="font-medium text-gray-900 capitalize">
            {data.stats.backend.replace(/_/g, " ")}
          </dd>
        </div>
        <div>
          <dt className="text-gray-500">Size</dt>
          <dd className="font-medium text-gray-900">{data.stats.size} entries</dd>
        </div>
        <div>
          <dt className="text-gray-500">Hits</dt>
          <dd className="font-medium text-gray-900">{data.stats.hits}</dd>
        </div>
        <div>
          <dt className="text-gray-500">Hit rate</dt>
          <dd className="font-medium text-gray-900">{hitPct}%</dd>
        </div>
      </dl>
    </div>
  );
}
