/**
 * SchedulerAndVaultWidget — v5.7.0
 *
 * Two related controls on /settings/credentials:
 *
 * 1. Token refresh scheduler
 *    - Show the scheduler's stats (last run, total
 *      refreshes, total failures)
 *    - Start / Stop button
 *    - "Sweep now" button (run a single refresh pass
 *      synchronously)
 *    - "Enable in environment" hint
 *
 * 2. Vault key rotation
 *    - Show when the master key was last rotated
 *    - "Dry-run rotate" button (validate that all
 *      credentials can be re-encrypted)
 *    - "Rotate now" button (commits the change; the
 *      user is shown the new key and told to set
 *      BUTLER_MASTER_KEY)
 */
"use client";

import { useEffect, useState } from "react";
import { api, apiPost, ApiError } from "../../app/api-client";
import { Loader2, Play, Square, RefreshCw, KeyRound, AlertTriangle } from "lucide-react";

type SchedulerStats = {
  is_running: boolean;
  total_refreshes: number;
  total_failures: number;
  last_run_at: number | null;
  last_run_refreshes: number;
  last_run_failures: number;
  last_run_duration_seconds: number;
  interval_seconds: number;
  refresh_buffer_seconds: number;
};

type RotationResult = {
  user_id: string;
  rotated: number;
  failed: number;
  dry_run: boolean;
  started_at: number;
  completed_at: number;
  duration_seconds: number;
  new_key?: string;
  action_required?: string;
};

export function SchedulerAndVaultWidget() {
  return (
    <div className="space-y-4">
      <SchedulerCard />
      <VaultKeyCard />
    </div>
  );
}

function SchedulerCard() {
  const [stats, setStats] = useState<SchedulerStats | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);

  async function load() {
    try {
      const result = await api<SchedulerStats>("/api/oauth/scheduler/stats");
      setStats(result);
      setError(null);
    } catch (e) {
      setError(e instanceof ApiError ? e.message : String(e));
    }
  }

  async function start() {
    setBusy(true);
    try {
      await apiPost("/api/oauth/scheduler/start", {});
      await load();
    } catch (e) {
      setError(e instanceof ApiError ? e.message : String(e));
    } finally {
      setBusy(false);
    }
  }

  async function stop() {
    setBusy(true);
    try {
      await apiPost("/api/oauth/scheduler/stop", {});
      await load();
    } catch (e) {
      setError(e instanceof ApiError ? e.message : String(e));
    } finally {
      setBusy(false);
    }
  }

  async function sweepNow() {
    setBusy(true);
    try {
      await apiPost("/api/oauth/scheduler/sweep-now", {});
      await load();
    } catch (e) {
      setError(e instanceof ApiError ? e.message : String(e));
    } finally {
      setBusy(false);
    }
  }

  useEffect(() => {
    load();
  }, []);

  if (error) {
    return (
      <div className="rounded-lg border border-red-200 bg-red-50 p-4">
        <p className="text-sm text-red-800">Scheduler error: {error}</p>
      </div>
    );
  }
  if (!stats) {
    return (
      <div className="flex items-center gap-2 text-sm text-gray-500">
        <Loader2 className="h-4 w-4 animate-spin" />
        Loading scheduler stats…
      </div>
    );
  }

  return (
    <div className="rounded-lg border border-gray-200 bg-white p-4 space-y-3">
      <div className="flex items-center justify-between">
        <h3 className="text-base font-semibold text-gray-900">
          Token refresh scheduler
        </h3>
        <span
          className={
            stats.is_running
              ? "inline-flex items-center gap-1 rounded-full bg-green-100 px-2 py-0.5 text-xs font-medium text-green-700"
              : "inline-flex items-center gap-1 rounded-full bg-gray-100 px-2 py-0.5 text-xs font-medium text-gray-700"
          }
        >
          {stats.is_running ? "Running" : "Stopped"}
        </span>
      </div>
      <p className="text-sm text-gray-500">
        Background daemon that refreshes all expiring
        credentials every {Math.floor(stats.interval_seconds / 60)} minutes.
        Off by default; enable it for always-on installs.
      </p>
      <dl className="grid grid-cols-2 gap-2 text-sm">
        <dt className="text-gray-500">Total refreshes</dt>
        <dd className="text-gray-900 font-medium">{stats.total_refreshes}</dd>
        <dt className="text-gray-500">Total failures</dt>
        <dd className="text-gray-900 font-medium">{stats.total_failures}</dd>
        <dt className="text-gray-500">Last run</dt>
        <dd className="text-gray-900 font-medium">
          {stats.last_run_at ? formatTimestamp(stats.last_run_at) : "Never"}
        </dd>
        <dt className="text-gray-500">Buffer</dt>
        <dd className="text-gray-900 font-medium">
          {stats.refresh_buffer_seconds}s
        </dd>
      </dl>
      <div className="flex flex-wrap gap-2">
        {stats.is_running ? (
          <button
            onClick={stop}
            disabled={busy}
            className="inline-flex items-center gap-1 rounded-md border border-gray-300 bg-white px-3 py-1.5 text-sm font-medium text-gray-700 hover:bg-gray-50 disabled:opacity-50"
          >
            <Square className="h-3.5 w-3.5" /> Stop
          </button>
        ) : (
          <button
            onClick={start}
            disabled={busy}
            className="inline-flex items-center gap-1 rounded-md bg-blue-600 px-3 py-1.5 text-sm font-medium text-white hover:bg-blue-700 disabled:opacity-50"
          >
            <Play className="h-3.5 w-3.5" /> Start
          </button>
        )}
        <button
          onClick={sweepNow}
          disabled={busy}
          className="inline-flex items-center gap-1 rounded-md border border-gray-300 bg-white px-3 py-1.5 text-sm font-medium text-gray-700 hover:bg-gray-50 disabled:opacity-50"
        >
          <RefreshCw className="h-3.5 w-3.5" /> Sweep now
        </button>
      </div>
    </div>
  );
}

function VaultKeyCard() {
  const [result, setResult] = useState<RotationResult | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const [showNewKey, setShowNewKey] = useState(false);

  async function dryRun() {
    setBusy(true);
    try {
      const result = await api<RotationResult>(
        "/api/vault/rotate-key/dry-run",
      );
      setResult(result);
      setError(null);
      setShowNewKey(false);
    } catch (e) {
      setError(e instanceof ApiError ? e.message : String(e));
    } finally {
      setBusy(false);
    }
  }

  async function rotate() {
    if (
      !confirm(
        "Rotate the master key? You'll be shown a new key that you must set in your environment before restarting the butler.",
      )
    ) {
      return;
    }
    setBusy(true);
    try {
      const result = await apiPost<RotationResult>("/api/vault/rotate-key", {
        dry_run: false,
      });
      setResult(result);
      setError(null);
      setShowNewKey(true);
    } catch (e) {
      setError(e instanceof ApiError ? e.message : String(e));
    } finally {
      setBusy(false);
    }
  }

  return (
    <div className="rounded-lg border border-gray-200 bg-white p-4 space-y-3">
      <div className="flex items-center justify-between">
        <h3 className="text-base font-semibold text-gray-900">Vault master key</h3>
        <KeyRound className="h-4 w-4 text-gray-500" />
      </div>
      <p className="text-sm text-gray-500">
        The butler encrypts every credential with a
        per-user master key. Rotating the key generates
        a new Fernet key and re-encrypts all credentials
        in place. You must update{" "}
        <code className="rounded bg-gray-100 px-1 py-0.5 text-xs">
          BUTLER_MASTER_KEY
        </code>{" "}
        in your environment with the new value and
        restart the butler.
      </p>
      {error && (
        <div className="rounded-md border border-red-200 bg-red-50 p-3 text-sm text-red-800">
          {error}
        </div>
      )}
      {result && (
        <div className="rounded-md border border-gray-200 bg-gray-50 p-3 text-sm space-y-1">
          <p>
            {result.dry_run ? "Dry-run" : "Rotation"} complete: {result.rotated}{" "}
            credentials{" "}
            {result.failed > 0 ? `(${result.failed} failed)` : "(all OK)"}
          </p>
          <p className="text-xs text-gray-500">
            Took {result.duration_seconds.toFixed(2)}s
          </p>
          {showNewKey && result.new_key && (
            <div className="mt-2 space-y-1">
              <div className="flex items-center gap-1 text-amber-700">
                <AlertTriangle className="h-3.5 w-3.5" />
                <p className="text-xs font-medium">
                  Set this in your environment and restart:
                </p>
              </div>
              <code className="block break-all rounded bg-white px-2 py-1 text-xs">
                {result.new_key}
              </code>
            </div>
          )}
        </div>
      )}
      <div className="flex flex-wrap gap-2">
        <button
          onClick={dryRun}
          disabled={busy}
          className="inline-flex items-center gap-1 rounded-md border border-gray-300 bg-white px-3 py-1.5 text-sm font-medium text-gray-700 hover:bg-gray-50 disabled:opacity-50"
        >
          Dry-run
        </button>
        <button
          onClick={rotate}
          disabled={busy}
          className="inline-flex items-center gap-1 rounded-md bg-amber-600 px-3 py-1.5 text-sm font-medium text-white hover:bg-amber-700 disabled:opacity-50"
        >
          Rotate now
        </button>
      </div>
    </div>
  );
}

function formatTimestamp(epoch: number): string {
  return new Date(epoch * 1000).toLocaleString();
}
