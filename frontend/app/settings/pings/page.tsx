"use client";

/**
 * /settings/pings — proactive pings (v3.8.0)
 *
 * The twin can send the user 1 text ping per week, max.
 * Hard opt-in (default off). The user can 👍/👎 each ping
 * to tune the adaptation level.
 *
 * The UI intentionally has NO streak counter (per the spec).
 */

import { useEffect, useState } from "react";
import { api } from "../../../api-client";
import { Loader2, AlertCircle, Bell, BellOff, ThumbsUp, ThumbsDown, Check } from "lucide-react";

type PingsSettings = {
  enabled: boolean;
  preferred_day_of_week: number;
  preferred_hour: number;
  timezone: string;
  adaptation_level: number;
  max_pings_per_week: number;
  iso_week_now: string;
};

type PingItem = {
  id: string;
  text: string;
  reason: string;
  iso_week: string;
  sent_at: string;
  feedback: number | null;
  user_replied_at: string | null;
};

const DAY_LABELS = ["Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun"];

export default function PingsSettingsPage() {
  const [settings, setSettings] = useState<PingsSettings | null>(null);
  const [pings, setPings] = useState<PingItem[]>([]);
  const [loading, setLoading] = useState(true);
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    (async () => {
      try {
        const [s, p] = await Promise.all([
          api<PingsSettings>("/api/pings/settings"),
          api<{ pings: PingItem[] }>("/api/pings"),
        ]);
        setSettings(s);
        setPings(p.pings || []);
      } catch (e: any) {
        setError(e.message);
      } finally {
        setLoading(false);
      }
    })();
  }, []);

  async function toggle() {
    if (!settings) return;
    setSaving(true);
    setError(null);
    try {
      const s = await api<PingsSettings>("/api/pings/settings", {
        method: "POST",
        body: JSON.stringify({ enabled: !settings.enabled }),
      });
      setSettings(s);
    } catch (e: any) {
      setError(e.message);
    } finally {
      setSaving(false);
    }
  }

  async function changeDay(day: number) {
    setSaving(true);
    try {
      const s = await api<PingsSettings>("/api/pings/settings", {
        method: "POST",
        body: JSON.stringify({ preferred_day_of_week: day }),
      });
      setSettings(s);
    } catch (e: any) {
      setError(e.message);
    } finally {
      setSaving(false);
    }
  }

  async function changeHour(hour: number) {
    setSaving(true);
    try {
      const s = await api<PingsSettings>("/api/pings/settings", {
        method: "POST",
        body: JSON.stringify({ preferred_hour: hour }),
      });
      setSettings(s);
    } catch (e: any) {
      setError(e.message);
    } finally {
      setSaving(false);
    }
  }

  async function submitFeedback(pingId: string, feedback: 1 | -1) {
    try {
      await api(`/api/pings/${pingId}/feedback`, {
        method: "POST",
        body: JSON.stringify({ feedback }),
      });
      setPings((prev) => prev.map((p) => p.id === pingId ? { ...p, feedback } : p));
    } catch (e: any) {
      setError(e.message);
    }
  }

  if (loading) {
    return (
      <div className="flex items-center justify-center py-20">
        <Loader2 className="w-6 h-6 animate-spin text-muted-foreground" />
      </div>
    );
  }

  if (!settings) {
    return (
      <div className="space-y-4">
        <h1 className="text-2xl font-bold">Pings</h1>
        <div className="bg-red-500/10 border border-red-500/30 text-red-400 rounded-xl p-4 text-sm">
          {error || "Couldn't load settings."}
        </div>
      </div>
    );
  }

  const pingsThisWeek = pings.filter((p) => p.iso_week === settings.iso_week_now).length;
  const capReached = pingsThisWeek >= settings.max_pings_per_week;

  return (
    <div className="space-y-6 max-w-3xl">
      <div>
        <h1 className="text-2xl font-bold flex items-center gap-2">
          <Bell className="w-6 h-6" />
          Pings
        </h1>
        <p className="text-sm text-muted-foreground mt-1">
          The twin can send you a short text ping once a week, max.
          It's opt-in, and only sends when there's a good reason.
        </p>
      </div>

      {error && (
        <div className="bg-red-500/10 border border-red-500/30 text-red-400 rounded-xl p-4 text-sm flex items-start gap-2">
          <AlertCircle className="w-4 h-4 mt-0.5 flex-shrink-0" />
          <div>{error}</div>
        </div>
      )}

      <div className="bg-white/5 border border-white/10 rounded-xl p-5 space-y-3">
        <div className="flex items-center justify-between gap-3">
          <div>
            <h2 className="font-medium flex items-center gap-2">
              {settings.enabled ? <Bell className="w-4 h-4" /> : <BellOff className="w-4 h-4" />}
              Pings
            </h2>
            <p className="text-xs text-muted-foreground mt-0.5">
              {settings.enabled
                ? `On. Max 1 ping per week. So far this week: ${pingsThisWeek}.`
                : "Off. The twin will not send you proactive pings."}
            </p>
          </div>
          <button
            onClick={toggle}
            disabled={saving}
            className={`text-sm rounded-xl px-4 py-2 ${
              settings.enabled
                ? "bg-white/10 hover:bg-white/20 text-foreground"
                : "bg-primary text-primary-foreground hover:bg-primary/90"
            } disabled:opacity-50`}
          >
            {saving && <Loader2 className="w-4 h-4 animate-spin inline-block mr-1" />}
            {settings.enabled ? "Turn off" : "Turn on"}
          </button>
        </div>

        {settings.enabled && (
          <>
            <div className="pt-3 border-t border-white/10">
              <label className="text-sm font-medium">Preferred day</label>
              <div className="flex flex-wrap gap-1.5 mt-2">
                {DAY_LABELS.map((d, i) => (
                  <button
                    key={i}
                    onClick={() => changeDay(i)}
                    disabled={saving}
                    className={`text-xs px-3 py-1.5 rounded-lg ${
                      settings.preferred_day_of_week === i
                        ? "bg-primary text-primary-foreground"
                        : "bg-white/5 hover:bg-white/10 text-foreground"
                    }`}
                  >
                    {d}
                  </button>
                ))}
              </div>
            </div>
            <div className="pt-3 border-t border-white/10">
              <label className="text-sm font-medium">Preferred hour (UTC)</label>
              <select
                value={settings.preferred_hour}
                onChange={(e) => changeHour(Number(e.target.value))}
                disabled={saving}
                className="mt-2 bg-black/30 border border-white/10 rounded-lg px-2 py-1.5 text-sm"
              >
                {Array.from({ length: 24 }, (_, i) => (
                  <option key={i} value={i}>
                    {i.toString().padStart(2, "0")}:00 UTC
                  </option>
                ))}
              </select>
            </div>
          </>
        )}
      </div>

      {capReached && settings.enabled && (
        <div className="bg-yellow-500/10 border border-yellow-500/30 text-yellow-300 rounded-xl p-4 text-sm">
          You've already received {settings.max_pings_per_week} ping{settings.max_pings_per_week > 1 ? "s" : ""} this week. The cap is 1 per calendar week.
        </div>
      )}

      <div className="space-y-3">
        <h2 className="font-medium">Recent pings</h2>
        {pings.length === 0 ? (
          <p className="text-sm text-muted-foreground italic">
            No pings yet.
          </p>
        ) : (
          pings.map((p) => (
            <div
              key={p.id}
              className="bg-white/5 border border-white/10 rounded-xl p-4 space-y-2"
            >
              <div className="flex items-center justify-between text-xs text-muted-foreground">
                <span>
                  {new Date(p.sent_at).toLocaleString()} — {p.reason.replace(/_/g, " ")}
                </span>
                <span className="text-xs">{p.iso_week}</span>
              </div>
              <p className="text-sm whitespace-pre-wrap">{p.text}</p>
              <div className="flex items-center gap-2">
                <button
                  onClick={() => submitFeedback(p.id, 1)}
                  className={`text-sm rounded-lg px-2 py-1 flex items-center gap-1 ${
                    p.feedback === 1
                      ? "bg-green-500/20 text-green-400"
                      : "bg-white/5 hover:bg-white/10 text-muted-foreground"
                  }`}
                >
                  <ThumbsUp className="w-3 h-3" />
                  Good
                </button>
                <button
                  onClick={() => submitFeedback(p.id, -1)}
                  className={`text-sm rounded-lg px-2 py-1 flex items-center gap-1 ${
                    p.feedback === -1
                      ? "bg-red-500/20 text-red-400"
                      : "bg-white/5 hover:bg-white/10 text-muted-foreground"
                  }`}
                >
                  <ThumbsDown className="w-3 h-3" />
                  Not for me
                </button>
                {p.feedback !== null && (
                  <span className="text-xs text-muted-foreground flex items-center gap-1">
                    <Check className="w-3 h-3" />
                    Recorded
                  </span>
                )}
              </div>
            </div>
          ))
        )}
      </div>

      <div className="bg-white/5 border border-white/10 rounded-xl p-4 text-sm space-y-2">
        <h3 className="font-medium">Hard guarantees</h3>
        <ul className="text-xs text-muted-foreground space-y-1.5 list-disc pl-5">
          <li>1 ping per calendar week, max. Hard cap.</li>
          <li>Hard opt-in, default off.</li>
          <li>No escalation — a 👍 ping doesn't lead to more pings.</li>
          <li>No streak counter (this UI never shows "week 7 of pings!").</li>
          <li>Text-only. No voice, no image, no video.</li>
          <li>"Good reason" gate — the twin only pings if there's something specific to talk about.</li>
        </ul>
      </div>
    </div>
  );
}
