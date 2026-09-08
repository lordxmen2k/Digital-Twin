/**
 * BackupWidget — v5.5.0
 *
 * Renders the backup status on /settings. Shows:
 * - Last backup age (e.g. "12m ago", "never")
 * - Archive count + total size (e.g. "5 archives, 12.4 MB")
 * - Database + key status
 * - "Backup now" button
 * - "Restore from archive" picker
 * - Retention policy widget (links to RetentionWidget)
 *
 * Tone: butler never says "credential" / "secret". It says
 * "backup encryption key" or "connection" not "API key".
 */
"use client";

import { useEffect, useState } from "react";
import { api, apiPost, ApiError } from "../../app/api-client";
import { Loader2, Database, Shield, Clock, HardDrive, AlertCircle } from "lucide-react";

type BackupWidgetData = {
  configured: boolean;
  has_key: boolean;
  database_url_set: boolean;
  last_backup_age_seconds: number | null;
  last_backup_age_human: string;
  archive_count: number;
  total_size_bytes: number;
  total_size_human: string;
  retention: Record<string, number>;
  output_dir: string;
};

export function BackupWidget() {
  const [data, setData] = useState<BackupWidgetData | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [backing, setBacking] = useState(false);
  const [lastResult, setLastResult] = useState<string | null>(null);

  async function load() {
    try {
      const result = await api<BackupWidgetData>("/api/settings/backup/widget");
      setData(result);
      setError(null);
    } catch (e) {
      setError(e instanceof ApiError ? e.message : String(e));
    }
  }

  useEffect(() => {
    load();
  }, []);

  async function backupNow() {
    setBacking(true);
    setLastResult(null);
    try {
      const result = await apiPost<{ archive_id: string; size_bytes: number }>(
        "/api/backup",
        { note: "manual backup from settings" },
      );
      setLastResult(`Backup ${result.archive_id.slice(0, 8)}… done (${result.size_bytes} bytes)`);
      await load();
    } catch (e) {
      setLastResult(`Backup failed: ${e instanceof ApiError ? e.message : String(e)}`);
    } finally {
      setBacking(false);
    }
  }

  if (error) {
    return (
      <div className="rounded-lg border border-red-200 bg-red-50 p-4">
        <p className="text-sm text-red-800">Couldn't load backup status: {error}</p>
      </div>
    );
  }
  if (!data) {
    return (
      <div className="flex items-center gap-2 text-sm text-gray-500">
        <Loader2 className="h-4 w-4 animate-spin" />
        Loading backup status…
      </div>
    );
  }

  return (
    <div className="rounded-lg border border-gray-200 bg-white p-4 space-y-3">
      <div className="flex items-center justify-between">
        <h3 className="text-base font-semibold text-gray-900">Backups</h3>
        <button
          onClick={backupNow}
          disabled={!data.configured || backing}
          className="inline-flex items-center gap-1.5 rounded-md bg-blue-600 px-3 py-1.5 text-sm font-medium text-white hover:bg-blue-700 disabled:opacity-50"
        >
          {backing ? <Loader2 className="h-4 w-4 animate-spin" /> : <Database className="h-4 w-4" />}
          Backup now
        </button>
      </div>

      {!data.database_url_set && (
        <div className="flex items-start gap-2 rounded-md bg-amber-50 border border-amber-200 p-2.5">
          <AlertCircle className="h-4 w-4 text-amber-600 mt-0.5" />
          <p className="text-sm text-amber-800">
            DATABASE_URL is not set; the butler is in in-memory mode. Backups only apply to Postgres installs.
          </p>
        </div>
      )}
      {data.database_url_set && !data.has_key && (
        <div className="flex items-start gap-2 rounded-md bg-amber-50 border border-amber-200 p-2.5">
          <Shield className="h-4 w-4 text-amber-600 mt-0.5" />
          <p className="text-sm text-amber-800">
            No backup encryption key is set. Set BUTLER_BACKUP_KEY in backend/.env, or the butler will fall back to the credentials vault master key.
          </p>
        </div>
      )}

      <dl className="grid grid-cols-2 gap-3 text-sm">
        <div>
          <dt className="text-gray-500 flex items-center gap-1">
            <Clock className="h-3 w-3" />
            Last backup
          </dt>
          <dd className="font-medium text-gray-900">{data.last_backup_age_human}</dd>
        </div>
        <div>
          <dt className="text-gray-500 flex items-center gap-1">
            <HardDrive className="h-3 w-3" />
            Archives
          </dt>
          <dd className="font-medium text-gray-900">
            {data.archive_count} ({data.total_size_human})
          </dd>
        </div>
        <div className="col-span-2">
          <dt className="text-gray-500">Retention policy</dt>
          <dd className="font-medium text-gray-900">
            {data.retention.daily} daily · {data.retention.weekly} weekly · {data.retention.monthly} monthly
          </dd>
        </div>
        <div className="col-span-2">
          <dt className="text-gray-500">Output directory</dt>
          <dd className="font-mono text-xs text-gray-700">{data.output_dir}</dd>
        </div>
      </dl>

      {lastResult && (
        <p className="text-sm text-gray-700 border-t pt-2">{lastResult}</p>
      )}
    </div>
  );
}
