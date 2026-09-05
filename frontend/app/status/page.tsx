"use client";

import { useEffect, useState } from "react";
import Link from "next/link";
import { CheckCircle2, AlertCircle, Loader2, Server, Mic, Volume2, Globe, Cpu } from "lucide-react";

type ServiceStatus = "ok" | "degraded" | "unknown";

type ServiceHealth = {
  ollama: string;
  searxng: string;
  tts: string;
  whisper: string;
  telegram_bot: string;
};

const ICON_MAP: Record<keyof ServiceHealth, any> = {
  ollama: Cpu,
  searxng: Globe,
  tts: Volume2,
  whisper: Mic,
  telegram_bot: Server,
};

const LABEL_MAP: Record<keyof ServiceHealth, string> = {
  ollama: "Local LLM (Ollama)",
  searxng: "Web search (SearXNG)",
  tts: "Voice synthesis (MiniMax)",
  whisper: "Speech recognition (Whisper)",
  telegram_bot: "Telegram bot",
};

const HELP_MAP: Record<keyof ServiceHealth, string> = {
  ollama: "Runs the AI that generates your twin's responses. If this is down, your twin can't think.",
  searxng: "Used when your twin needs to look something up online. App works without it.",
  tts: "Turns your twin's text replies into audio. If this is down, your twin can't speak.",
  whisper: "Transcribes your voice messages. If this is down, voice messages won't work.",
  telegram_bot: "The bot that talks to you on Telegram. If this is down, web chat still works.",
};

function parseStatus(s: string): ServiceStatus {
  if (s === "ok") return "ok";
  if (s === "unknown") return "unknown";
  return "degraded";
}

export default function StatusPage() {
  const [health, setHealth] = useState<ServiceHealth | null>(null);
  const [loading, setLoading] = useState(true);
  const [lastChecked, setLastChecked] = useState<Date | null>(null);

  async function check() {
    setLoading(true);
    try {
      const res = await fetch(
        `${process.env.NEXT_PUBLIC_API_URL || "http://localhost:8000"}/api/services/status`
      );
      if (res.ok) {
        const data = await res.json();
        setHealth(data);
        setLastChecked(new Date());
      } else {
        setHealth(null);
      }
    } catch {
      setHealth(null);
    } finally {
      setLoading(false);
    }
  }

  useEffect(() => {
    check();
    const interval = setInterval(check, 30000);  // refresh every 30s
    return () => clearInterval(interval);
  }, []);

  const allOk = health && Object.values(health).every((s) => s === "ok");
  const anyDown = health && Object.values(health).some((s) => s !== "ok" && s !== "unknown");

  return (
    <main className="min-h-screen px-4 sm:px-6 py-10">
      <div className="max-w-2xl mx-auto space-y-8">
        <header className="space-y-2">
          <Link href="/" className="text-sm text-muted-foreground hover:text-foreground">
            ← Back to home
          </Link>
          <h1 className="text-4xl font-bold">Status</h1>
          <p className="text-muted-foreground">
            Live health check of all the services your twin depends on.
          </p>
        </header>

        {loading && !health && (
          <div className="flex items-center justify-center py-12">
            <Loader2 className="w-6 h-6 animate-spin text-muted-foreground" />
          </div>
        )}

        {health && (
          <div className="glass rounded-2xl p-6 space-y-4">
            <div className="flex items-center gap-3">
              {allOk ? (
                <>
                  <CheckCircle2 className="w-6 h-6 text-green-400" />
                  <div>
                    <h2 className="text-lg font-semibold text-green-400">All systems operational</h2>
                    <p className="text-sm text-muted-foreground">
                      Everything is working normally.
                    </p>
                  </div>
                </>
              ) : anyDown ? (
                <>
                  <AlertCircle className="w-6 h-6 text-yellow-400" />
                  <div>
                    <h2 className="text-lg font-semibold text-yellow-400">Some services are down</h2>
                    <p className="text-sm text-muted-foreground">
                      Your twin will still partially work — see below.
                    </p>
                  </div>
                </>
              ) : (
                <>
                  <AlertCircle className="w-6 h-6 text-red-400" />
                  <div>
                    <h2 className="text-lg font-semibold text-red-400">Most services are down</h2>
                    <p className="text-sm text-muted-foreground">
                      Check that the backend is running.
                    </p>
                  </div>
                </>
              )}
            </div>
            {lastChecked && (
              <p className="text-xs text-muted-foreground/70">
                Last checked: {lastChecked.toLocaleTimeString()} · auto-refreshes every 30s
              </p>
            )}
          </div>
        )}

        {health && (
          <div className="space-y-2">
            {Object.entries(health).map(([key, value]) => {
              const Icon = ICON_MAP[key as keyof ServiceHealth];
              const status = parseStatus(value);
              return (
                <div key={key} className="glass rounded-xl p-4 flex items-start gap-3">
                  <Icon className="w-5 h-5 text-muted-foreground flex-shrink-0 mt-0.5" />
                  <div className="flex-1 min-w-0">
                    <div className="flex items-center gap-2 flex-wrap">
                      <h3 className="font-medium">{LABEL_MAP[key as keyof ServiceHealth]}</h3>
                      <StatusBadge status={status} />
                    </div>
                    <p className="text-xs text-muted-foreground mt-0.5">
                      {HELP_MAP[key as keyof ServiceHealth]}
                    </p>
                  </div>
                </div>
              );
            })}
          </div>
        )}

        {!health && !loading && (
          <div className="glass rounded-2xl p-6 text-center space-y-3">
            <AlertCircle className="w-8 h-8 text-red-400 mx-auto" />
            <p className="text-sm text-muted-foreground">
              Can't reach the backend at all. Is it running?
            </p>
            <button
              onClick={check}
              className="btn-ghost text-sm"
            >
              Retry
            </button>
          </div>
        )}

        <div className="pt-4 text-xs text-muted-foreground/70">
          <p>
            Status updates every 30 seconds. For deeper diagnostics, see the
            backend logs.
          </p>
        </div>
      </div>
    </main>
  );
}

function StatusBadge({ status }: { status: ServiceStatus }) {
  if (status === "ok") {
    return (
      <span className="inline-flex items-center gap-1 text-xs bg-green-500/10 text-green-400 px-2 py-0.5 rounded-full">
        <CheckCircle2 className="w-3 h-3" />
        OK
      </span>
    );
  }
  if (status === "unknown") {
    return (
      <span className="inline-flex items-center gap-1 text-xs bg-muted text-muted-foreground px-2 py-0.5 rounded-full">
        Unknown
      </span>
    );
  }
  return (
    <span className="inline-flex items-center gap-1 text-xs bg-red-500/10 text-red-400 px-2 py-0.5 rounded-full">
      <AlertCircle className="w-3 h-3" />
      Down
    </span>
  );
}
