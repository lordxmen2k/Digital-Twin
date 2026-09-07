"use client";

/**
 * /settings/style-mirror — voice style mirroring (v3.7.0)
 *
 * The twin can mirror 5 aspects of the user's style (catches,
 * sentence length, punctuation, emoji usage, formality) and
 * explicitly does NOT mirror 4 others (pronunciation, voice,
 * distinctive humor, profanity amplification).
 */

import { useEffect, useState } from "react";
import { api } from "../../../api-client";
import { Loader2, AlertCircle, Check, X, Type } from "lucide-react";

type StyleMirror = {
  enabled: boolean;
  last_profile: any;
  mirrored_features: string[];
  not_mirrored_features: string[];
  what_this_does: string;
};

export default function StyleMirrorPage() {
  const [data, setData] = useState<StyleMirror | null>(null);
  const [loading, setLoading] = useState(true);
  const [saving, setSaving] = useState(false);
  const [refreshing, setRefreshing] = useState(false);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    (async () => {
      try {
        const d = await api<StyleMirror>("/api/style-mirror");
        setData(d);
      } catch (e: any) {
        setError(e.message);
      } finally {
        setLoading(false);
      }
    })();
  }, []);

  async function toggle() {
    if (!data) return;
    setSaving(true);
    setError(null);
    try {
      const d = await api<StyleMirror>("/api/style-mirror", {
        method: "POST",
        body: JSON.stringify({ enabled: !data.enabled }),
      });
      setData(d);
    } catch (e: any) {
      setError(e.message);
    } finally {
      setSaving(false);
    }
  }

  async function refresh() {
    setRefreshing(true);
    setError(null);
    try {
      await api("/api/style-mirror/refresh", { method: "POST" });
      const d = await api<StyleMirror>("/api/style-mirror");
      setData(d);
    } catch (e: any) {
      setError(e.message);
    } finally {
      setRefreshing(false);
    }
  }

  if (loading) {
    return (
      <div className="flex items-center justify-center py-20">
        <Loader2 className="w-6 h-6 animate-spin text-muted-foreground" />
      </div>
    );
  }

  if (!data) {
    return (
      <div className="space-y-4">
        <h1 className="text-2xl font-bold">Style mirror</h1>
        <div className="bg-red-500/10 border border-red-500/30 text-red-400 rounded-xl p-4 text-sm">
          {error || "Couldn't load settings."}
        </div>
      </div>
    );
  }

  return (
    <div className="space-y-6 max-w-3xl">
      <div>
        <h1 className="text-2xl font-bold flex items-center gap-2">
          <Type className="w-6 h-6" />
          Style mirror
        </h1>
        <p className="text-sm text-muted-foreground mt-1">
          {data.what_this_does}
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
            <h2 className="font-medium">Style mirror</h2>
            <p className="text-xs text-muted-foreground mt-0.5">
              {data.enabled
                ? "On. The twin will lightly mirror your style."
                : "Off. The twin uses its default style."}
            </p>
          </div>
          <button
            onClick={toggle}
            disabled={saving}
            className={`text-sm rounded-xl px-4 py-2 ${
              data.enabled
                ? "bg-white/10 hover:bg-white/20 text-foreground"
                : "bg-primary text-primary-foreground hover:bg-primary/90"
            } disabled:opacity-50`}
          >
            {saving && <Loader2 className="w-4 h-4 animate-spin inline-block mr-1" />}
            {data.enabled ? "Turn off" : "Turn on"}
          </button>
        </div>
        {data.enabled && (
          <div className="pt-3 border-t border-white/10 flex items-center justify-between gap-3">
            <div>
              <h3 className="text-sm font-medium">Profile</h3>
              <p className="text-xs text-muted-foreground mt-0.5">
                {data.last_profile
                  ? `Computed from ${data.last_profile.sample_size} turns on ${new Date(data.last_profile.computed_at).toLocaleDateString()}.`
                  : "No profile yet. Refresh to compute from your last 50 turns."}
              </p>
            </div>
            <button
              onClick={refresh}
              disabled={refreshing}
              className="text-sm bg-white/10 hover:bg-white/20 text-foreground rounded-xl px-3 py-1.5 disabled:opacity-50 flex items-center gap-2"
            >
              {refreshing && <Loader2 className="w-3 h-3 animate-spin" />}
              Refresh now
            </button>
          </div>
        )}
      </div>

      {data.last_profile && (
        <div className="bg-white/5 border border-white/10 rounded-xl p-5">
          <h2 className="font-medium mb-3">Current profile</h2>
          <div className="grid grid-cols-2 gap-3 text-sm">
            <Stat label="Avg sentence length" value={data.last_profile.avg_sentence_length?.toFixed(1) ?? "—"} />
            <Stat label="Period rate" value={`${(data.last_profile.period_rate * 100).toFixed(0)}%`} />
            <Stat label="Exclamation rate" value={`${(data.last_profile.exclamation_rate * 100).toFixed(0)}%`} />
            <Stat label="Emoji per turn" value={data.last_profile.emoji_per_turn?.toFixed(1) ?? "—"} />
            <Stat label="Formality" value={data.last_profile.formality_score?.toFixed(2) ?? "—"} />
            <Stat label="Catches per turn" value={data.last_profile.catch_phrase_rate?.toFixed(1) ?? "—"} />
          </div>
        </div>
      )}

      <div className="grid sm:grid-cols-2 gap-3">
        <div className="bg-white/5 border border-white/10 rounded-xl p-4 space-y-2">
          <h3 className="font-medium flex items-center gap-1.5">
            <Check className="w-4 h-4 text-green-500" />
            What the twin mirrors
          </h3>
          <ul className="text-sm text-muted-foreground space-y-1 list-disc pl-5">
            {data.mirrored_features.map((f) => (
              <li key={f}>{f.replace(/_/g, " ")}</li>
            ))}
          </ul>
        </div>
        <div className="bg-white/5 border border-white/10 rounded-xl p-4 space-y-2">
          <h3 className="font-medium flex items-center gap-1.5">
            <X className="w-4 h-4 text-red-400" />
            What the twin does NOT mirror
          </h3>
          <ul className="text-sm text-muted-foreground space-y-1 list-disc pl-5">
            {data.not_mirrored_features.map((f) => (
              <li key={f}>{f.replace(/_/g, " ")}</li>
            ))}
          </ul>
        </div>
      </div>
    </div>
  );
}

function Stat({ label, value }: { label: string; value: string }) {
  return (
    <div>
      <div className="text-xs text-muted-foreground">{label}</div>
      <div className="text-lg font-mono">{value}</div>
    </div>
  );
}
