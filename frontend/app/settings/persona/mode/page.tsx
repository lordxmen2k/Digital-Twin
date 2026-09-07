"use client";

/**
 * /settings/persona/mode — persona-mode picker (v3.2.0)
 *
 * The 4 modes change the twin's surface tone (length, emoji,
 * teasing). They do NOT change who the twin is or what it
 * remembers. This page exposes the picker with a short
 * description for each mode. The current mode is highlighted.
 *
 * The actual change is sent to /api/persona-mode.
 */

import { useEffect, useState } from "react";
import { api } from "../../../../api-client";
import { Loader2, Check, AlertCircle } from "lucide-react";

type ModeInfo = {
  mode: string;
  description: string;
};

type ModeResponse = {
  mode: string;
  changed_at: string | null;
  available_modes: ModeInfo[];
};

const MODE_ICONS: Record<string, string> = {
  default: "🎚",
  focused: "🎯",
  playful: "🎈",
  sincere: "🤝",
};

export default function PersonaModePage() {
  const [data, setData] = useState<ModeResponse | null>(null);
  const [loading, setLoading] = useState(true);
  const [saving, setSaving] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    (async () => {
      try {
        const d = await api<ModeResponse>("/api/persona-mode");
        setData(d);
      } catch (e: any) {
        setError(e.message);
      } finally {
        setLoading(false);
      }
    })();
  }, []);

  async function setMode(mode: string) {
    setSaving(mode);
    setError(null);
    try {
      const d = await api<ModeResponse>("/api/persona-mode", {
        method: "POST",
        body: JSON.stringify({ mode }),
      });
      setData(d);
    } catch (e: any) {
      setError(e.message);
    } finally {
      setSaving(null);
    }
  }

  if (loading) {
    return (
      <div className="flex items-center justify-center py-20">
        <Loader2 className="w-6 h-6 animate-spin text-muted-foreground" />
      </div>
    );
  }

  if (error && !data) {
    return (
      <div className="space-y-4">
        <h1 className="text-2xl font-bold">Persona mode</h1>
        <div className="bg-red-500/10 border border-red-500/30 text-red-400 rounded-xl p-4 text-sm">
          Couldn't load mode: {error}
        </div>
      </div>
    );
  }

  if (!data) return null;

  return (
    <div className="space-y-6 max-w-3xl">
      <div>
        <h1 className="text-2xl font-bold">Persona mode</h1>
        <p className="text-sm text-muted-foreground mt-1">
          Change how the twin sounds. The mode only affects tone — not
          the twin's identity, voice, or what it remembers about you.
        </p>
      </div>

      {error && (
        <div className="bg-red-500/10 border border-red-500/30 text-red-400 rounded-xl p-4 text-sm flex items-start gap-2">
          <AlertCircle className="w-4 h-4 mt-0.5 flex-shrink-0" />
          <div>{error}</div>
        </div>
      )}

      <div className="space-y-3">
        {data.available_modes.map((m) => {
          const isCurrent = m.mode === data.mode;
          const isSaving = saving === m.mode;
          return (
            <button
              key={m.mode}
              onClick={() => setMode(m.mode)}
              disabled={saving !== null}
              className={`w-full text-left rounded-2xl p-5 border transition ${
                isCurrent
                  ? "bg-primary/10 border-primary/40"
                  : "bg-white/5 border-white/10 hover:bg-white/10 hover:border-white/20"
              } disabled:opacity-50 disabled:cursor-not-allowed`}
            >
              <div className="flex items-start gap-3">
                <span className="text-2xl">{MODE_ICONS[m.mode] || "•"}</span>
                <div className="flex-1">
                  <div className="flex items-center gap-2">
                    <h2 className="font-semibold text-lg capitalize">{m.mode}</h2>
                    {isCurrent && (
                      <span className="text-xs bg-primary/20 text-primary px-2 py-0.5 rounded-full flex items-center gap-1">
                        <Check className="w-3 h-3" />
                        current
                      </span>
                    )}
                    {isSaving && (
                      <Loader2 className="w-4 h-4 animate-spin text-muted-foreground" />
                    )}
                  </div>
                  <p className="text-sm text-muted-foreground mt-1">
                    {m.description}
                  </p>
                </div>
              </div>
            </button>
          );
        })}
      </div>

      <div className="bg-white/5 border border-white/10 rounded-xl p-4 text-sm space-y-2">
        <h3 className="font-medium">What modes do</h3>
        <p className="text-muted-foreground">
          Modes are tone controls, not personalities. The twin remains
          itself — same voice, same memories, same knowledge of you.
          Only the surface style shifts.
        </p>
        <h3 className="font-medium pt-2">What modes do NOT do</h3>
        <p className="text-muted-foreground">
          There is no "romantic", "professional", or "roleplay" mode.
          The twin does not pretend to be someone it's not, and the
          tone controls will not change that. See{" "}
          <a href="/ETHICS" className="text-primary underline">
            the project's ETHICS.md
          </a>{" "}
          for the full refusal list.
        </p>
      </div>

      {data.changed_at && (
        <p className="text-xs text-muted-foreground">
          Last changed: {new Date(data.changed_at).toLocaleString()}
        </p>
      )}
    </div>
  );
}
