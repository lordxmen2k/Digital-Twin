"use client";

import { useEffect, useState } from "react";
import { api } from "../../api-client";
import { Loader2, Volume2, Check } from "lucide-react";

type Voice = {
  id: string;
  name: string;
  gender: "male" | "female";
  f0: number;
};

type VoiceConfig = {
  current_voice_id: string;
  current_voice_name: string;
  default_voice_id: string;
  available_voices: Voice[];
};

export default function VoicePage() {
  const [config, setConfig] = useState<VoiceConfig | null>(null);
  const [loading, setLoading] = useState(true);
  const [saving, setSaving] = useState<string | null>(null);
  const [playing, setPlaying] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    (async () => {
      try {
        const v = await api<VoiceConfig>("/api/settings/voice");
        setConfig(v);
      } catch (e: any) {
        setError(e.message || "Failed to load voice settings");
      } finally {
        setLoading(false);
      }
    })();
  }, []);

  async function pickVoice(voice: Voice) {
    setSaving(voice.id);
    setError(null);
    try {
      const v = await api<VoiceConfig>("/api/settings/voice", {
        method: "PATCH",
        body: JSON.stringify({ voice_id: voice.id, voice_name: voice.name }),
      });
      setConfig(v);
    } catch (e: any) {
      setError(e.message || "Failed to save voice");
    } finally {
      setSaving(null);
    }
  }

  async function playSample(voice: Voice) {
    setPlaying(voice.id);
    try {
      // Use relative URL so request goes through Next.js rewrite proxy
      const r = await fetch(`/api/onboarding/voice_sample?voice_id=${voice.id}`, {
        credentials: "include",
      });
      if (r.ok) {
        const blob = await r.blob();
        const url = URL.createObjectURL(blob);
        const audio = new Audio(url);
        audio.onended = () => setPlaying(null);
        audio.onerror = () => setPlaying(null);
        await audio.play();
      } else {
        setPlaying(null);
      }
    } catch {
      setPlaying(null);
    }
  }

  if (loading) {
    return (
      <div className="flex items-center justify-center py-20">
        <Loader2 className="w-6 h-6 animate-spin text-muted-foreground" />
      </div>
    );
  }

  if (!config) {
    return (
      <div className="space-y-4">
        <h1 className="text-3xl font-bold">Voice</h1>
        {error ? (
          <>
            <p className="text-red-400 text-sm">
              Couldn't load voice settings: {error}
            </p>
            <p className="text-muted-foreground text-sm">
              Try refreshing the page. If the problem persists, log out and back in.
            </p>
          </>
        ) : (
          <p className="text-muted-foreground">
            No twin yet. <a href="/onboarding" className="text-primary hover:underline">Create your twin</a> first.
          </p>
        )}
      </div>
    );
  }

  return (
    <div className="space-y-10">
      <header>
        <h1 className="text-3xl font-bold">Voice</h1>
        <p className="text-muted-foreground mt-1">
          How your twin sounds. Change anytime.
        </p>
        <p className="text-xs text-muted-foreground/70 mt-2 italic">
          Sample: "Hey, this is what I sound like. Pick me if you like the way I talk."
        </p>
      </header>

      {error && (
        <div className="p-3 rounded-md bg-red-500/10 border border-red-500/20 text-red-400 text-sm">
          {error}
        </div>
      )}

      <div className="grid sm:grid-cols-2 gap-3">
        {config.available_voices.map((voice) => {
          const isCurrent = voice.id === config.current_voice_id;
          return (
            <div
              key={voice.id}
              className={`glass rounded-2xl p-5 transition-all ${
                isCurrent ? "ring-2 ring-primary" : ""
              }`}
            >
              <div className="flex items-center justify-between gap-2">
                <div className="min-w-0 flex-1">
                  <div className="flex items-center gap-2">
                    <p className="font-medium truncate">{voice.name}</p>
                    {isCurrent && (
                      <span className="text-xs bg-primary/20 text-primary px-2 py-0.5 rounded-full flex items-center gap-1">
                        <Check className="w-3 h-3" /> Current
                      </span>
                    )}
                  </div>
                  <p className="text-xs text-muted-foreground mt-0.5">{voice.gender}</p>
                </div>
                <button
                  onClick={(e) => {
                    e.stopPropagation();
                    playSample(voice);
                  }}
                  disabled={playing === voice.id}
                  className="w-9 h-9 rounded-full bg-muted flex items-center justify-center hover:bg-muted/70 flex-shrink-0"
                  title="Play sample"
                >
                  {playing === voice.id ? (
                    <Loader2 className="w-4 h-4 animate-spin" />
                  ) : (
                    <Volume2 className="w-4 h-4" />
                  )}
                </button>
              </div>
              <button
                onClick={() => pickVoice(voice)}
                disabled={isCurrent || saving === voice.id}
                className={`mt-3 w-full text-sm py-1.5 rounded-md transition-colors ${
                  isCurrent
                    ? "bg-muted text-muted-foreground cursor-default"
                    : "bg-primary/10 text-primary hover:bg-primary/20"
                }`}
              >
                {saving === voice.id ? <Loader2 className="w-3 h-3 animate-spin inline" /> : isCurrent ? "Selected" : "Use this voice"}
              </button>
            </div>
          );
        })}
      </div>
    </div>
  );
}
