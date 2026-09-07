"use client";

/**
 * /settings/journal — voice-memo journal (v3.3.0)
 *
 * The journal is OFF by default (per ETHICS.md 2.10). The user
 * must explicitly enable it before any entries are accepted.
 *
 * Two opt-ins:
 * 1. journal_enabled — turns the journal on. Off by default.
 * 2. journal_in_video — narrower: lets the next-morning video
 *    use the most recent journal entry as a "what's on my mind"
 *    hook. This is a SEPARATE toggle because some users want
 *    the journal without it showing up in video narration.
 */

import { useEffect, useState } from "react";
import { api } from "../../../api-client";
import { Loader2, Check, AlertCircle, BookOpen, Video as VideoIcon } from "lucide-react";

type JournalSettings = {
  enabled: boolean;
  in_video: boolean;
  exists?: boolean;
};

type JournalEntry = {
  id: string;
  text: string;
  has_audio: boolean;
  audio_duration_s: number | null;
  mood: string | null;
  tags: string[];
  use_in_next_video: boolean;
  created_at: string;
  is_archived: boolean;
};

const MOOD_LABELS: Record<string, string> = {
  great: "😊 Great",
  okay: "🙂 Okay",
  meh: "😐 Meh",
  low: "😔 Low",
  rough: "😣 Rough",
};

const MOOD_EMOJI: Record<string, string> = {
  great: "😊",
  okay: "🙂",
  meh: "😐",
  low: "😔",
  rough: "😣",
};

export default function JournalPage() {
  const [settings, setSettings] = useState<JournalSettings | null>(null);
  const [entries, setEntries] = useState<JournalEntry[]>([]);
  const [loading, setLoading] = useState(true);
  const [saving, setSaving] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [newText, setNewText] = useState("");
  const [newMood, setNewMood] = useState<string>("");

  useEffect(() => {
    (async () => {
      try {
        const s = await api<JournalSettings>("/api/journal/settings");
        setSettings(s);
        if (s.enabled) {
          const list = await api<{ entries: JournalEntry[] }>("/api/journal");
          setEntries(list.entries || []);
        }
      } catch (e: any) {
        setError(e.message);
      } finally {
        setLoading(false);
      }
    })();
  }, []);

  async function toggleEnabled() {
    if (!settings) return;
    setSaving("enabled");
    setError(null);
    try {
      const s = await api<JournalSettings>("/api/journal/settings", {
        method: "POST",
        body: JSON.stringify({ enabled: !settings.enabled }),
      });
      setSettings(s);
      if (!s.enabled) {
        setEntries([]);
      } else {
        const list = await api<{ entries: JournalEntry[] }>("/api/journal");
        setEntries(list.entries || []);
      }
    } catch (e: any) {
      setError(e.message);
    } finally {
      setSaving(null);
    }
  }

  async function toggleInVideo() {
    if (!settings) return;
    setSaving("in_video");
    setError(null);
    try {
      const s = await api<JournalSettings>("/api/journal/settings", {
        method: "POST",
        body: JSON.stringify({ in_video: !settings.in_video }),
      });
      setSettings(s);
    } catch (e: any) {
      setError(e.message);
    } finally {
      setSaving(null);
    }
  }

  async function createEntry() {
    if (!newText.trim()) return;
    setSaving("create");
    setError(null);
    try {
      const entry = await api<JournalEntry>("/api/journal", {
        method: "POST",
        body: JSON.stringify({
          text: newText,
          mood: newMood || null,
        }),
      });
      setEntries((prev) => [entry, ...prev]);
      setNewText("");
      setNewMood("");
    } catch (e: any) {
      setError(e.message);
    } finally {
      setSaving(null);
    }
  }

  async function archiveEntry(id: string) {
    if (!confirm("Archive this entry? You can find it again by viewing archived entries.")) return;
    try {
      await api(`/api/journal/${id}`, { method: "DELETE" });
      setEntries((prev) => prev.filter((e) => e.id !== id));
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
        <h1 className="text-2xl font-bold">Journal</h1>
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
          <BookOpen className="w-6 h-6" />
          Journal
        </h1>
        <p className="text-sm text-muted-foreground mt-1">
          A private space for your thoughts. Visible only to you.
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
            <h2 className="font-medium">Journal</h2>
            <p className="text-xs text-muted-foreground mt-0.5">
              {settings.enabled
                ? "Enabled. Entries are private to you."
                : "Off by default. Enable to start."}
            </p>
          </div>
          <button
            onClick={toggleEnabled}
            disabled={saving !== null}
            className={`text-sm rounded-xl px-4 py-2 flex items-center gap-2 ${
              settings.enabled
                ? "bg-white/10 hover:bg-white/20 text-foreground"
                : "bg-primary text-primary-foreground hover:bg-primary/90"
            } disabled:opacity-50`}
          >
            {saving === "enabled" && <Loader2 className="w-4 h-4 animate-spin" />}
            {settings.enabled ? "Turn off" : "Turn on"}
          </button>
        </div>
        {settings.enabled && (
          <div className="flex items-center justify-between gap-3 pt-3 border-t border-white/10">
            <div>
              <h2 className="font-medium flex items-center gap-1.5">
                <VideoIcon className="w-4 h-4" />
                Use in next video
              </h2>
              <p className="text-xs text-muted-foreground mt-0.5">
                The next-morning video can use your most recent entry as a
                "what's on my mind" hook. Narration is ABOUT the entry, not
                a re-reading.
              </p>
            </div>
            <button
              onClick={toggleInVideo}
              disabled={saving !== null}
              className={`text-sm rounded-xl px-4 py-2 ${
                settings.in_video
                  ? "bg-primary text-primary-foreground"
                  : "bg-white/10 hover:bg-white/20 text-foreground"
              } disabled:opacity-50`}
            >
              {saving === "in_video" && <Loader2 className="w-4 h-4 animate-spin inline-block mr-1" />}
              {settings.in_video ? "On" : "Off"}
            </button>
          </div>
        )}
      </div>

      {settings.enabled && (
        <>
          <div className="bg-white/5 border border-white/10 rounded-xl p-5 space-y-3">
            <h2 className="font-medium">New entry</h2>
            <textarea
              value={newText}
              onChange={(e) => setNewText(e.target.value)}
              placeholder="What's on your mind?"
              rows={3}
              maxLength={10000}
              className="w-full bg-black/30 border border-white/10 rounded-xl p-3 text-sm resize-y"
            />
            <div className="flex flex-wrap items-center gap-2">
              <label className="text-xs text-muted-foreground">Mood:</label>
              <select
                value={newMood}
                onChange={(e) => setNewMood(e.target.value)}
                className="bg-black/30 border border-white/10 rounded-lg px-2 py-1 text-sm"
              >
                <option value="">none</option>
                {Object.entries(MOOD_LABELS).map(([k, v]) => (
                  <option key={k} value={k}>{v}</option>
                ))}
              </select>
              <button
                onClick={createEntry}
                disabled={!newText.trim() || saving === "create"}
                className="ml-auto bg-primary text-primary-foreground rounded-xl px-4 py-2 text-sm disabled:opacity-50 flex items-center gap-2"
              >
                {saving === "create" && <Loader2 className="w-4 h-4 animate-spin" />}
                Save
              </button>
            </div>
            <p className="text-xs text-muted-foreground">
              Or send a voice memo to the bot — it will be saved as a journal
              entry with audio.
            </p>
          </div>

          <div className="space-y-3">
            <h2 className="font-medium">Recent entries ({entries.length})</h2>
            {entries.length === 0 ? (
              <p className="text-sm text-muted-foreground italic">
                No entries yet. Your first one is up there ↑
              </p>
            ) : (
              entries.map((e) => (
                <div
                  key={e.id}
                  className="bg-white/5 border border-white/10 rounded-xl p-4 space-y-2"
                >
                  <div className="flex items-center justify-between text-xs text-muted-foreground">
                    <span>
                      {new Date(e.created_at).toLocaleString()}{" "}
                      {e.mood && <span className="ml-2">{MOOD_EMOJI[e.mood]}</span>}
                      {e.has_audio && <span className="ml-2">🎙</span>}
                      {e.use_in_next_video && (
                        <span className="ml-2 bg-primary/20 text-primary px-2 py-0.5 rounded-full flex items-center gap-1 inline-flex">
                          <Check className="w-3 h-3" />
                          for next video
                        </span>
                      )}
                    </span>
                    <button
                      onClick={() => archiveEntry(e.id)}
                      className="text-red-400 hover:text-red-300"
                      title="Archive"
                    >
                      Archive
                    </button>
                  </div>
                  <p className="text-sm whitespace-pre-wrap">{e.text || "(no text)"}</p>
                  {e.tags.length > 0 && (
                    <div className="flex flex-wrap gap-1">
                      {e.tags.map((t) => (
                        <span key={t} className="text-xs bg-white/10 rounded-full px-2 py-0.5">
                          {t}
                        </span>
                      ))}
                    </div>
                  )}
                </div>
              ))
            )}
          </div>
        </>
      )}

      <div className="bg-white/5 border border-white/10 rounded-xl p-4 text-sm space-y-2">
        <h3 className="font-medium">Privacy</h3>
        <p className="text-muted-foreground">
          The journal is private to you. Entries are never shared with the
          twin, never mixed into the LLM context, and never exported unless
          you explicitly export them. The video hook composes narration
          ABOUT an entry, never a re-narration.
        </p>
      </div>
    </div>
  );
}
