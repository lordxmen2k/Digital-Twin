"use client";

/**
 * /settings/morning-brief — v4.2.0
 *
 * Configure the daily morning brief. The butler sends 3 bullets
 * at your chosen time: weather, today's plate, one focus item.
 *
 * The brief is text-only and ≤200 words. Max 1 per day.
 */

import { useEffect, useState } from "react";
import { api } from "../../api-client";
import { Loader2, Sun } from "lucide-react";

type MorningBriefPrefs = {
  enabled: boolean;
  send_time: string;  // "HH:MM"
  timezone: string;
  days_of_week: number[];  // 0=Sun, 6=Sat
  include_weather: boolean;
  include_goals: boolean;
};

const DEFAULTS: MorningBriefPrefs = {
  enabled: true,
  send_time: "08:00",
  timezone: "America/New_York",
  days_of_week: [0, 1, 2, 3, 4, 5, 6],
  include_weather: true,
  include_goals: true,
};

const DAYS = ["Sun", "Mon", "Tue", "Wed", "Thu", "Fri", "Sat"];

export default function MorningBriefSettingsPage() {
  const [prefs, setPrefs] = useState<MorningBriefPrefs>(DEFAULTS);
  const [loading, setLoading] = useState(true);
  const [saving, setSaving] = useState(false);
  const [saved, setSaved] = useState(false);

  useEffect(() => {
    api<MorningBriefPrefs>("/api/v42/morning-brief")
      .then((r) => setPrefs(r || DEFAULTS))
      .catch((e) => console.error("morning_brief_load_failed", e))
      .finally(() => setLoading(false));
  }, []);

  const save = async () => {
    setSaving(true);
    setSaved(false);
    try {
      await api("/api/v42/morning-brief", {
        method: "PUT",
        body: JSON.stringify(prefs),
      });
      setSaved(true);
    } catch (e) {
      console.error("morning_brief_save_failed", e);
    } finally {
      setSaving(false);
    }
  };

  const toggleDay = (d: number) => {
    setPrefs((p) => ({
      ...p,
      days_of_week: p.days_of_week.includes(d)
        ? p.days_of_week.filter((x) => x !== d)
        : [...p.days_of_week, d].sort(),
    }));
  };

  if (loading) {
    return (
      <div className="p-8 flex items-center gap-2 text-gray-500">
        <Loader2 className="w-4 h-4 animate-spin" /> Loading morning brief settings…
      </div>
    );
  }

  return (
    <div className="p-8 max-w-2xl mx-auto">
      <h1 className="text-2xl font-semibold mb-2">Morning brief</h1>
      <p className="text-gray-600 mb-6 text-sm">
        A daily 3-bullet brief at your chosen time. Weather, today's
        plate (goals, tasks, events), one focus. Text-only. Max 1 per day.
      </p>

      <div className="space-y-4">
        <label className="flex items-center gap-2">
          <input
            type="checkbox"
            checked={prefs.enabled}
            onChange={(e) => setPrefs({ ...prefs, enabled: e.target.checked })}
          />
          <span>Send the morning brief</span>
        </label>

        <div className="flex items-center gap-2">
          <span className="w-24 text-sm text-gray-600">Time</span>
          <input
            type="time"
            value={prefs.send_time}
            onChange={(e) => setPrefs({ ...prefs, send_time: e.target.value })}
            className="border rounded px-2 py-1 text-sm"
          />
        </div>

        <div>
          <div className="text-sm text-gray-600 mb-1">Days</div>
          <div className="flex gap-1">
            {DAYS.map((d, i) => (
              <button
                key={i}
                onClick={() => toggleDay(i)}
                className={`px-3 py-1 text-sm rounded border ${
                  prefs.days_of_week.includes(i)
                    ? "bg-blue-600 text-white border-blue-600"
                    : "bg-white text-gray-600 hover:bg-gray-50"
                }`}
              >
                {d}
              </button>
            ))}
          </div>
        </div>

        <label className="flex items-center gap-2">
          <input
            type="checkbox"
            checked={prefs.include_weather}
            onChange={(e) => setPrefs({ ...prefs, include_weather: e.target.checked })}
          />
          <span>Include weather</span>
        </label>

        <label className="flex items-center gap-2">
          <input
            type="checkbox"
            checked={prefs.include_goals}
            onChange={(e) => setPrefs({ ...prefs, include_goals: e.target.checked })}
          />
          <span>Reference my goals</span>
        </label>

        <div className="pt-4 flex items-center gap-2">
          <button
            onClick={save}
            disabled={saving}
            className="px-4 py-2 bg-blue-600 text-white rounded text-sm flex items-center gap-1 disabled:opacity-50"
          >
            {saving ? <Loader2 className="w-4 h-4 animate-spin" /> : <Sun className="w-4 h-4" />}
            Save
          </button>
          {saved && <span className="text-sm text-green-600">Saved!</span>}
        </div>
      </div>
    </div>
  );
}
