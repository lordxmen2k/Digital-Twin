/**
 * ExpiryPolicyWidget — v5.9.0
 *
 * Settings widget for the credential auto-revocation
 * policy. The user can:
 * - Enable / disable auto-revocation
 * - Set the max age threshold (default 90 days)
 * - Set the 'soon warning' threshold (default 7 days)
 * - Set the 'protect recently used' threshold
 *   (default 1 day — credentials used in the last
 *   24h are protected from auto-revocation)
 * - See the last sweep result
 */
"use client";

import { useEffect, useState } from "react";
import { api, apiPost, apiPut, ApiError } from "../../app/api-client";
import { Loader2, Clock, AlertTriangle, CheckCircle2, Play } from "lucide-react";

type ExpiryPolicy = {
  user_id: string;
  enabled: boolean;
  max_age_days: number;
  soon_warning_days: number;
  protect_recently_used_days: number;
};

type SweepResult = {
  user_id: string;
  total_credentials: number;
  revoked: number;
  soon_warnings: number;
  protected_skipped: number;
  failed: number;
  duration_seconds: number;
};

export function ExpiryPolicyWidget({ userId = "default" }: { userId?: string }) {
  const [policy, setPolicy] = useState<ExpiryPolicy | null>(null);
  const [sweep, setSweep] = useState<SweepResult | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);

  async function load() {
    try {
      const p = await api<ExpiryPolicy>(
        `/api/credentials/expiry-policy?user_id=${userId}`,
      );
      setPolicy(p);
      setError(null);
    } catch (e) {
      setError(e instanceof ApiError ? e.message : String(e));
    }
  }

  async function save() {
    if (!policy) return;
    setBusy(true);
    try {
      const updated = await apiPut<ExpiryPolicy>(
        `/api/credentials/expiry-policy`, policy,
      );
      setPolicy(updated);
      setError(null);
    } catch (e) {
      setError(e instanceof ApiError ? e.message : String(e));
    } finally {
      setBusy(false);
    }
  }

  async function sweepNow() {
    setBusy(true);
    try {
      const result = await apiPost<SweepResult>(
        "/api/credentials/sweep-expiry",
        { user_id: userId },
      );
      setSweep(result);
      setError(null);
    } catch (e) {
      setError(e instanceof ApiError ? e.message : String(e));
    } finally {
      setBusy(false);
    }
  }

  useEffect(() => {
    load();
  }, [userId]);

  if (error) {
    return (
      <div className="rounded-lg border border-red-200 bg-red-50 p-4">
        <p className="text-sm text-red-800">Expiry policy error: {error}</p>
      </div>
    );
  }
  if (!policy) {
    return (
      <div className="flex items-center gap-2 text-sm text-gray-500">
        <Loader2 className="h-4 w-4 animate-spin" />
        Loading expiry policy…
      </div>
    );
  }

  return (
    <div className="rounded-lg border border-gray-200 bg-white p-4 space-y-3">
      <div className="flex items-center justify-between">
        <h3 className="text-base font-semibold text-gray-900">
          Auto-revocation
        </h3>
        <button
          onClick={sweepNow}
          disabled={busy}
          className="inline-flex items-center gap-1 rounded-md border border-gray-300 bg-white px-2 py-1 text-xs font-medium text-gray-700 hover:bg-gray-50 disabled:opacity-50"
        >
          <Play className="h-3 w-3" /> Sweep now
        </button>
      </div>
      <p className="text-sm text-gray-500">
        Automatically revoke OAuth credentials that
        are too old to be useful. The default is to NOT
        auto-revoke — enable it below when you want
        the butler to clean up stale connections.
      </p>
      <label className="flex items-center gap-2 text-sm">
        <input
          type="checkbox"
          checked={policy.enabled}
          onChange={(e) =>
            setPolicy({ ...policy, enabled: e.target.checked })
          }
        />
        <span>Enable auto-revocation</span>
      </label>
      <div className="grid grid-cols-1 sm:grid-cols-3 gap-2 text-sm">
        <NumberField
          label="Max age (days)"
          value={policy.max_age_days}
          min={7}
          max={365}
          onChange={(v) =>
            setPolicy({ ...policy, max_age_days: v })
          }
        />
        <NumberField
          label="Soon warning (days)"
          value={policy.soon_warning_days}
          min={1}
          max={30}
          onChange={(v) =>
            setPolicy({ ...policy, soon_warning_days: v })
          }
        />
        <NumberField
          label="Protect recent (days)"
          value={policy.protect_recently_used_days}
          min={0}
          max={30}
          onChange={(v) =>
            setPolicy({
              ...policy, protect_recently_used_days: v,
            })
          }
        />
      </div>
      <div className="flex items-center gap-2">
        <button
          onClick={save}
          disabled={busy}
          className="inline-flex items-center gap-1 rounded-md bg-blue-600 px-3 py-1.5 text-sm font-medium text-white hover:bg-blue-700 disabled:opacity-50"
        >
          Save policy
        </button>
      </div>
      {sweep && (
        <div className="rounded-md border border-gray-200 bg-gray-50 p-3 text-sm space-y-1">
          <p className="font-medium">Last sweep:</p>
          <p>
            {sweep.total_credentials} credentials checked,{" "}
            <span className={sweep.revoked > 0 ? "text-amber-700" : "text-gray-700"}>
              {sweep.revoked} revoked
            </span>
            {sweep.soon_warnings > 0 && (
              <span className="text-yellow-700">
                , {sweep.soon_warnings} soon-to-expire
              </span>
            )}
            {sweep.protected_skipped > 0 && (
              <span className="text-green-700">
                , {sweep.protected_skipped} protected
              </span>
            )}
            {sweep.failed > 0 && (
              <span className="text-red-700">
                , {sweep.failed} failed
              </span>
            )}
          </p>
          <p className="text-xs text-gray-500">
            Took {sweep.duration_seconds.toFixed(2)}s
          </p>
        </div>
      )}
    </div>
  );
}

function NumberField({
  label,
  value,
  min,
  max,
  onChange,
}: {
  label: string;
  value: number;
  min: number;
  max: number;
  onChange: (v: number) => void;
}) {
  return (
    <label className="block">
      <span className="block text-xs font-medium text-gray-700">
        {label}
      </span>
      <input
        type="number"
        value={value}
        min={min}
        max={max}
        onChange={(e) => onChange(parseInt(e.target.value, 10))}
        className="mt-0.5 block w-full rounded-md border border-gray-300 px-2 py-1 text-sm"
      />
    </label>
  );
}
