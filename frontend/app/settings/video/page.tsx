"use client";

import { useEffect, useState } from "react";
import Link from "next/link";
import { api } from "../../../api-client";
import { Loader2, Video as VideoIcon, Sparkles, AlertTriangle, Clock, Calendar } from "lucide-react";

type VideoSettings = {
  daily_enabled: boolean;
  daily_time: string; // HH:MM
  daily_timezone: string;
};

type VideoListItem = {
  id: string;
  trigger: string;
  narration_text: string;
  duration_s: number;
  aspect_ratio: string;
  status: string;
  error: string | null;
  file_size_bytes: number;
  created_at: string;
  sent_at: string | null;
  still_count: number;
};

export default function VideoPage() {
  const [settings, setSettings] = useState<VideoSettings | null>(null);
  const [videos, setVideos] = useState<VideoListItem[] | null>(null);
  const [loading, setLoading] = useState(true);
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [hasLook, setHasLook] = useState<boolean | null>(null);

  useEffect(() => {
    (async () => {
      try {
        const [s, lk, v] = await Promise.allSettled([
          api<VideoSettings>("/api/video/settings"),
          api<{ has_look: boolean }>("/api/look/current"),
          api<VideoListItem[]>("/api/video/list"),
        ]);
        if (s.status === "fulfilled") setSettings(s.value);
        if (lk.status === "fulfilled") setHasLook(lk.value.has_look);
        if (v.status === "fulfilled") setVideos(v.value);
      } catch (e: any) {
        setError(e.message);
      } finally {
        setLoading(false);
      }
    })();
  }, []);

  async function updateSettings(patch: Partial<VideoSettings>) {
    setSaving(true);
    setError(null);
    try {
      const updated = await api<VideoSettings>("/api/video/settings", {
        method: "PATCH",
        body: JSON.stringify({
          daily_enabled: patch.daily_enabled ?? settings?.daily_enabled ?? false,
          daily_time: patch.daily_time ?? settings?.daily_time ?? "08:00",
        }),
      });
      setSettings(updated);
    } catch (e: any) {
      setError(e.message);
    } finally {
      setSaving(false);
    }
  }

  if (loading) {
    return (
      <div className="flex items-center justify-center py-20">
        <Loader2 className="w-6 h-6 animate-spin text-muted-foreground" />
      </div>
    );
  }

  return (
    <div className="space-y-10">
      <header>
        <h1 className="text-3xl font-bold">Video</h1>
        <p className="text-muted-foreground mt-1">
          Short AI-influencer clips, built from your look. Daily stories or on-demand.
        </p>
        <div className="mt-3 p-3 rounded-md bg-amber-500/10 border border-amber-500/20 text-amber-700 dark:text-amber-300 text-sm flex gap-2">
          <AlertTriangle className="w-4 h-4 flex-shrink-0 mt-0.5" />
          <div>
            <strong>AI-generated.</strong> Videos are 3-7 look-consistent stills
            stitched with voiceover narration. They do not depict a real person.
            Your look is private to your account.
          </div>
        </div>
      </header>

      {error && (
        <div className="p-3 rounded-md bg-red-500/10 border border-red-500/20 text-red-400 text-sm">
          {error}
        </div>
      )}

      {/* Look-required nudge */}
      {hasLook === false && (
        <div className="p-4 rounded-md bg-blue-500/10 border border-blue-500/20 text-sm">
          🎨 <strong>Set a look first.</strong> Videos need a face to use as
          the visual reference. <Link href="/settings/look" className="text-primary hover:underline">Pick a look →</Link>
        </div>
      )}

      {/* Daily story settings */}
      {settings && (
        <section className="space-y-4">
          <h2 className="text-xl font-semibold">Daily story</h2>
          <p className="text-sm text-muted-foreground">
            A 10-30 second video of your twin, generated and sent to your Telegram
            at the time you choose. Off by default.
          </p>

          <div className="glass rounded-2xl p-5 space-y-4">
            <label className="flex items-center gap-3 cursor-pointer">
              <input
                type="checkbox"
                checked={settings.daily_enabled}
                onChange={(e) => updateSettings({ daily_enabled: e.target.checked })}
                disabled={saving || hasLook === false}
                className="w-4 h-4 rounded border-border text-primary focus:ring-primary"
              />
              <span className="text-sm font-medium">Send me a daily video story</span>
            </label>

            <div className="space-y-2">
              <label className="text-sm font-medium flex items-center gap-2">
                <Clock className="w-4 h-4" />
                Time of day
              </label>
              <div className="flex items-center gap-2">
                <input
                  type="time"
                  value={settings.daily_time}
                  onChange={(e) => updateSettings({ daily_time: e.target.value })}
                  disabled={saving || !settings.daily_enabled}
                  className="px-3 py-2 rounded-md bg-muted/30 border border-border text-sm focus:outline-none focus:ring-2 focus:ring-primary/50"
                />
                <span className="text-xs text-muted-foreground">
                  ({settings.daily_timezone || "UTC"})
                </span>
              </div>
              <p className="text-xs text-muted-foreground">
                Set the time you'll want to see the video. The story fires within
                a 90-second window around this time.
              </p>
            </div>
          </div>
        </section>
      )}

      {/* Gallery */}
      <section className="space-y-4">
        <h2 className="text-xl font-semibold">Recent videos</h2>
        {!videos || videos.length === 0 ? (
          <div className="glass rounded-2xl p-8 text-center text-muted-foreground">
            <VideoIcon className="w-8 h-8 mx-auto mb-3 opacity-50" />
            <p className="text-sm">No videos yet.</p>
            <p className="text-xs mt-1">
              Send <code className="px-1 py-0.5 rounded bg-muted">/video &lt;scene&gt;</code> in Telegram,
              or enable the daily story above.
            </p>
          </div>
        ) : (
          <div className="space-y-2">
            {videos.map((v) => (
              <div
                key={v.id}
                className="glass rounded-xl p-4 flex items-start gap-3"
              >
                <div className="w-12 h-12 rounded-md bg-muted flex items-center justify-center flex-shrink-0">
                  {v.status === "ready" ? (
                    <span className="text-xs">▶</span>
                  ) : v.status === "failed" ? (
                    <span className="text-xs">✕</span>
                  ) : (
                    <Loader2 className="w-4 h-4 animate-spin" />
                  )}
                </div>
                <div className="flex-1 min-w-0">
                  <div className="flex items-center gap-2 text-sm">
                    <span className="font-mono text-xs text-muted-foreground">{v.id.slice(0, 8)}</span>
                    <span className="text-xs text-muted-foreground">·</span>
                    <span className="text-xs text-muted-foreground">{v.trigger}</span>
                    <span className="text-xs text-muted-foreground">·</span>
                    <span className="text-xs text-muted-foreground">{v.duration_s.toFixed(0)}s</span>
                  </div>
                  <p className="text-sm mt-1 line-clamp-2">
                    {v.narration_text}
                  </p>
                  {v.error && (
                    <p className="text-xs text-red-500 mt-1">{v.error}</p>
                  )}
                  <p className="text-xs text-muted-foreground mt-1">
                    {new Date(v.created_at).toLocaleString()} ·{" "}
                    {(v.file_size_bytes / 1024 / 1024).toFixed(1)} MB ·{" "}
                    {v.still_count} stills
                  </p>
                </div>
                {v.status === "ready" && (
                  <a
                    href={`/api/video/${v.id}/file`}
                    target="_blank"
                    rel="noreferrer"
                    className="text-xs px-2 py-1 rounded-md bg-primary/10 text-primary hover:bg-primary/20 flex-shrink-0"
                  >
                    Download
                  </a>
                )}
              </div>
            ))}
          </div>
        )}
      </section>

      {/* On-demand quick action */}
      {hasLook && (
        <section className="space-y-3">
          <h2 className="text-xl font-semibold">Make a video now</h2>
          <p className="text-sm text-muted-foreground">
            Use the Telegram bot: <code className="px-1 py-0.5 rounded bg-muted">/video &lt;scene&gt;</code>.
            Examples: <code className="px-1 py-0.5 rounded bg-muted">/video at the beach</code>,{" "}
            <code className="px-1 py-0.5 rounded bg-muted">/video morning coffee</code>.
          </p>
          <p className="text-xs text-muted-foreground">
            Takes 30-60 seconds to build. The video arrives in your Telegram chat
            when ready, with a 1-second "AI-generated · your twin" opening card
            and a "Synthesized image — not a real person" caption.
          </p>
        </section>
      )}
    </div>
  );
}
