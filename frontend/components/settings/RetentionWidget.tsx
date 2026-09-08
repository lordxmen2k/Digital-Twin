/**
 * RetentionWidget — v5.5.0
 *
 * Renders the per-user backup retention override on
 * /settings. Shows:
 * - Current / default / min / max bounds
 * - Sliders (or number inputs) for daily / weekly / monthly
 * - "Save" + "Reset to default" buttons
 *
 * Tone: butler explains what each bucket means in plain
 * English ("keep 7 daily" = "keep the 7 most recent backups
 * from the last 24 hours"). The user doesn't need to
 * understand the implementation to use it.
 */
"use client";

import { useEffect, useState } from "react";
import { api, apiPut, apiDelete, ApiError } from "../../app/api-client";
import { Loader2, Save, RotateCcw, CheckCircle2 } from "lucide-react";

type RetentionWidgetData = {
  current: Record<string, number>;
  default: Record<string, number>;
  min: Record<string, number>;
  max: Record<string, number>;
};

export function RetentionWidget({ userId = "default" }: { userId?: string }) {
  const [data, setData] = useState<RetentionWidgetData | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [draft, setDraft] = useState<Record<string, number> | null>(null);
  const [saving, setSaving] = useState(false);
  const [saved, setSaved] = useState(false);

  async function load() {
    try {
      const result = await api<RetentionWidgetData>(
        `/api/settings/retention/widget?user_id=${userId}`,
      );
      setData(result);
      setDraft({ ...result.current });
      setError(null);
    } catch (e) {
      setError(e instanceof ApiError ? e.message : String(e));
    }
  }

  useEffect(() => {
    load();
  }, [userId]);

  async function save() {
    if (!draft) return;
    setSaving(true);
    setSaved(false);
    try {
      await apiPut<{ ok: boolean; retention: Record<string, number> }>(
        "/api/settings/retention",
        { user_id: userId, ...draft },
      );
      setSaved(true);
      await load();
    } catch (e) {
      setError(e instanceof ApiError ? e.message : String(e));
    } finally {
      setSaving(false);
    }
  }

  async function resetToDefault() {
    setSaving(true);
    setSaved(false);
    try {
      await apiDelete<{ cleared: boolean }>(
        `/api/settings/retention?user_id=${userId}`,
      );
      setSaved(true);
      await load();
    } catch (e) {
      setError(e instanceof ApiError ? e.message : String(e));
    } finally {
      setSaving(false);
    }
  }

  if (error) {
    return (
      <div className="rounded-lg border border-red-200 bg-red-50 p-4">
        <p className="text-sm text-red-800">Couldn't load retention: {error}</p>
      </div>
    );
  }
  if (!data || !draft) {
    return (
      <div className="flex items-center gap-2 text-sm text-gray-500">
        <Loader2 className="h-4 w-4 animate-spin" />
        Loading retention policy…
      </div>
    );
  }

  const buckets: { key: "daily" | "weekly" | "monthly"; label: string; help: string }[] = [
    { key: "daily", label: "Daily", help: "Keep the N most recent backups from the last 24 hours" },
    { key: "weekly", label: "Weekly", help: "Keep the N most recent backups from the last 7 days" },
    { key: "monthly", label: "Monthly", help: "Keep the N most recent backups from the last 30 days" },
  ];

  return (
    <div className="rounded-lg border border-gray-200 bg-white p-4 space-y-3">
      <h3 className="text-base font-semibold text-gray-900">Backup retention</h3>
      <p className="text-sm text-gray-500">
        The defaults are {data.default.daily} daily / {data.default.weekly} weekly / {data.default.monthly} monthly. Heavy users may want to keep more.
      </p>

      <div className="space-y-3">
        {buckets.map((b) => (
          <div key={b.key}>
            <label className="block">
              <span className="text-sm font-medium text-gray-700">{b.label}</span>
              <span className="block text-xs text-gray-500 mb-1">{b.help}</span>
              <input
                type="number"
                min={data.min[b.key]}
                max={data.max[b.key]}
                value={draft[b.key]}
                onChange={(e) => {
                  const n = parseInt(e.target.value, 10);
                  if (!isNaN(n)) {
                    setDraft({ ...draft, [b.key]: n });
                  }
                }}
                className="block w-24 rounded-md border border-gray-300 px-2 py-1 text-sm"
              />
              <span className="ml-2 text-xs text-gray-500">
                ({data.min[b.key]} – {data.max[b.key]})
              </span>
            </label>
          </div>
        ))}
      </div>

      <div className="flex items-center gap-2 border-t pt-3">
        <button
          onClick={save}
          disabled={saving}
          className="inline-flex items-center gap-1.5 rounded-md bg-blue-600 px-3 py-1.5 text-sm font-medium text-white hover:bg-blue-700 disabled:opacity-50"
        >
          {saving ? <Loader2 className="h-4 w-4 animate-spin" /> : <Save className="h-4 w-4" />}
          Save
        </button>
        <button
          onClick={resetToDefault}
          disabled={saving}
          className="inline-flex items-center gap-1.5 rounded-md border border-gray-200 bg-white px-3 py-1.5 text-sm font-medium text-gray-700 hover:bg-gray-50"
        >
          <RotateCcw className="h-4 w-4" />
          Reset to default
        </button>
        {saved && (
          <span className="inline-flex items-center gap-1 text-sm text-green-700">
            <CheckCircle2 className="h-4 w-4" />
            Saved
          </span>
        )}
      </div>
    </div>
  );
}
