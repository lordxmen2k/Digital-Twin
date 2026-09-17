"use client";

import { useEffect, useState } from "react";
import Link from "next/link";
import { useAuth } from "../auth-context";
import { api } from "../api-client";
import { User, Brain, Mic, Database, MessageCircle, ArrowRight, Loader2, CheckCircle2, AlertCircle, Download, Trash2, Image as ImageIcon, Video as VideoIcon, BookOpen, Paperclip, Plug, Type, Bell } from "lucide-react";
import { useRouter } from "next/navigation";

type Profile = {
  id: string;
  email: string | null;
  name: string | null;
  telegram_id: number | null;
  telegram_username: string | null;
  tier: string;
  created_at: string;
};

type Persona = {
  name: string;
  total_messages: number;
  memory_count: number;
};

type Voice = {
  current_voice_id: string;
  current_voice_name: string;
};

type Look = {
  has_look: boolean;
  style_prompt?: string | null;
};

type VideoSettings = {
  daily_enabled: boolean;
  daily_time: string;
};

type PersonaMode = {
  mode: string;
};

type Journal = {
  enabled: boolean;
  in_video: boolean;
};

type AttachmentStats = {
  used_bytes: number;
  cap_bytes: number;
  percentage: number;
};

type McpStatus = {
  bind_address: string;
  bind_port: number;
  available_tools: string[];
  disabled_tools: string[];
  forbidden_tools: string[];
  manifest_url: string;
};

type StyleMirror = {
  enabled: boolean;
  last_profile: any;
};

type PingsSettings = {
  enabled: boolean;
  iso_week_now: string;
  max_pings_per_week: number;
};

function capitalize(s: string) {
  return s.charAt(0).toUpperCase() + s.slice(1);
}

function formatBytes(n: number) {
  if (n < 1024) return `${n} B`;
  if (n < 1024 * 1024) return `${(n / 1024).toFixed(1)} KB`;
  return `${(n / (1024 * 1024)).toFixed(1)} MB`;
}

export default function SettingsOverview() {
  const { user, loading: authLoading, logout } = useAuth();
  const router = useRouter();
  const [profile, setProfile] = useState<Profile | null>(null);
  const [persona, setPersona] = useState<Persona | null>(null);
  const [voice, setVoice] = useState<Voice | null>(null);
  const [look, setLook] = useState<Look | null>(null);
  const [video, setVideo] = useState<VideoSettings | null>(null);
  const [personaMode, setPersonaMode] = useState<string | null>(null);
  const [journal, setJournal] = useState<Journal | null>(null);
  const [attachmentStats, setAttachmentStats] = useState<AttachmentStats | null>(null);
  const [mcp, setMcp] = useState<McpStatus | null>(null);
  const [styleMirror, setStyleMirror] = useState<StyleMirror | null>(null);
  const [pings, setPings] = useState<PingsSettings | null>(null);
  const [loading, setLoading] = useState(true);
  const [exporting, setExporting] = useState(false);

  useEffect(() => {
    if (!authLoading && !user) {
      router.push("/login");
      return;
    }
    if (!user) return;

    (async () => {
      try {
        const [p, vo, lk, vd] = await Promise.allSettled([
          api<Profile>("/api/settings/profile"),
          api<Voice>("/api/settings/voice"),
          api<Look>("/api/look/current"),
          api<VideoSettings>("/api/video/settings"),
        ]);
        if (p.status === "fulfilled") setProfile(p.value);
        if (vo.status === "fulfilled") setVoice(vo.value);
        if (lk.status === "fulfilled") setLook(lk.value);
        if (vd.status === "fulfilled") setVideo(vd.value);
        if (user.has_twin) {
          try {
            const pe = await api<Persona>("/api/settings/persona");
            setPersona(pe);
          } catch {
            // persona not available
          }
          try {
            const pm = await api<PersonaMode>("/api/persona-mode");
            setPersonaMode(pm.mode);
          } catch {
            // mode not available
          }
          try {
            const j = await api<Journal>("/api/journal/settings");
            setJournal(j);
          } catch {
            // journal not available
          }
          try {
            const a = await api<AttachmentStats>("/api/memories/attachment/stats");
            setAttachmentStats(a);
          } catch {
            // attachment stats not available
          }
          try {
            const m = await api<McpStatus>("/api/mcp/status");
            setMcp(m);
          } catch {
            // mcp not available
          }
          try {
            const s = await api<StyleMirror>("/api/style-mirror");
            setStyleMirror(s);
          } catch {
            // style mirror not available
          }
          try {
            const p = await api<PingsSettings>("/api/pings/settings");
            setPings(p);
          } catch {
            // pings not available
          }
        }
      } finally {
        setLoading(false);
      }
    })();
  }, [user, authLoading, router]);

  async function handleExport() {
    setExporting(true);
    try {
      const res = await fetch(
        `${process.env.NEXT_PUBLIC_API_URL || "http://localhost:8000"}/api/me/export`,
        { credentials: "include" }
      );
      if (!res.ok) {
        throw new Error("Export failed");
      }
      const blob = await res.blob();
      const url = URL.createObjectURL(blob);
      const a = document.createElement("a");
      a.href = url;
      a.download = `digital-twin-export-${new Date().toISOString().slice(0, 10)}.json`;
      document.body.appendChild(a);
      a.click();
      document.body.removeChild(a);
      URL.revokeObjectURL(url);
    } catch (e) {
      alert("Couldn't export your data. Please try again.");
    } finally {
      setExporting(false);
    }
  }

  if (authLoading || loading) {
    return (
      <div className="flex items-center justify-center py-20">
        <Loader2 className="w-6 h-6 animate-spin text-muted-foreground" />
      </div>
    );
  }

  if (!user) return null;

  return (
    <div className="space-y-8">
      <header>
        <h1 className="text-3xl font-bold">Settings</h1>
        <p className="text-muted-foreground mt-1">
          Manage your account, your twin, and your data.
        </p>
      </header>

      {user.has_twin ? (
        <section className="space-y-3">
          <h2 className="text-lg font-semibold">Your twin</h2>
          <div className="grid sm:grid-cols-3 gap-3">
            <StatusCard
              icon={Brain}
              label="Persona"
              value={persona?.name || "—"}
              hint={persona ? `${persona.total_messages} messages · ${persona.memory_count} memories` : "Not generated yet"}
              href="/settings/persona"
            />
            <StatusCard
              icon={MessageCircle}
              label="Mode"
              value={personaMode ? capitalize(personaMode) : "Default"}
              hint="Focused · playful · sincere"
              href="/settings/persona/mode"
            />
            <StatusCard
              icon={BookOpen}
              label="Journal"
              value={journal?.enabled ? "On" : "Off"}
              hint={journal?.in_video ? "Hooks next video" : "Private to you"}
              href="/settings/journal"
            />
            <StatusCard
              icon={Paperclip}
              label="Attachments"
              value={
                attachmentStats
                  ? formatBytes(attachmentStats.used_bytes)
                  : "—"
              }
              hint={
                attachmentStats
                  ? `${attachmentStats.percentage}% of 100 MB cap`
                  : "No attachments"
              }
              href="/settings/memories"
            />
            <StatusCard
              icon={Plug}
              label="MCP"
              value={mcp ? `${mcp.available_tools.length} tools` : "—"}
              hint={mcp ? `Bound to ${mcp.bind_address}` : "Localhost only"}
              href="/settings/mcp"
            />
            <StatusCard
              icon={Type}
              label="Style mirror"
              value={styleMirror?.enabled ? "On" : "Off"}
              hint={styleMirror?.enabled ? "Mirrors your style" : "Opt-in"}
              href="/settings/style-mirror"
            />
            <StatusCard
              icon={Bell}
              label="Pings"
              value={pings?.enabled ? "On" : "Off"}
              hint={pings ? `Max ${pings.max_pings_per_week}/week` : "Weekly check-in"}
              href="/settings/pings"
            />
            <StatusCard
              icon={Mic}
              label="Voice"
              value={voice?.current_voice_name || "—"}
              hint="Tap to change"
              href="/settings/voice"
            />
            <StatusCard
              icon={ImageIcon}
              label="Look"
              value={look?.has_look ? "Set" : "Not set"}
              hint={look?.has_look ? "Tap to change" : "Pick a face for your twin"}
              href="/settings/look"
            />
            <StatusCard
              icon={VideoIcon}
              label="Video"
              value={video?.daily_enabled ? "Daily on" : "Off"}
              hint={video?.daily_enabled ? `Daily at ${video.daily_time}` : "Make videos on demand"}
              href="/settings/video"
            />
            <StatusCard
              icon={MessageCircle}
              label="Conversations"
              value={persona ? String(persona.total_messages) : "0"}
              hint="Past chats"
              href="/settings/conversations"
            />
          </div>
        </section>
      ) : (
        <section className="glass rounded-2xl p-6 flex items-start gap-3">
          <AlertCircle className="w-5 h-5 text-yellow-400 flex-shrink-0 mt-0.5" />
          <div>
            <p className="font-medium">No twin yet</p>
            <p className="text-sm text-muted-foreground mt-0.5">
              Create your twin to start chatting. Takes about 5 minutes.
            </p>
            <Link
              href="/onboarding"
              className="btn-primary inline-flex items-center gap-2 mt-3 text-sm"
            >
              Start onboarding
              <ArrowRight className="w-4 h-4" />
            </Link>
          </div>
        </section>
      )}

      <section className="space-y-3">
        <h2 className="text-lg font-semibold">Account</h2>
        <div className="grid sm:grid-cols-2 gap-3">
          <StatusCard
            icon={User}
            label="Profile"
            value={profile?.name || profile?.email || "—"}
            hint={profile?.email || ""}
            href="/settings/profile"
          />
          <StatusCard
            icon={Database}
            label="Memories"
            value={persona ? String(persona.memory_count) : "0"}
            hint="Things your twin remembers"
            href="/settings/memories"
          />
        </div>
      </section>

      <section className="space-y-3">
        <h2 className="text-lg font-semibold">Your data</h2>
        <div className="glass rounded-2xl p-5 space-y-4">
          <p className="text-sm text-muted-foreground">
            Everything you share with your twin stays on your computer. You can
            download a copy of all your data or delete your account at any time.
          </p>
          <div className="flex flex-wrap gap-2">
            <button
              onClick={handleExport}
              disabled={exporting}
              className="btn-ghost text-sm flex items-center gap-2"
            >
              {exporting ? (
                <Loader2 className="w-4 h-4 animate-spin" />
              ) : (
                <Download className="w-4 h-4" />
              )}
              Download my data
            </button>
            <button
              onClick={logout}
              className="btn-ghost text-sm flex items-center gap-2 text-muted-foreground"
            >
              Log out
            </button>
          </div>
        </div>
      </section>
    </div>
  );
}

function StatusCard({
  icon: Icon,
  label,
  value,
  hint,
  href,
}: {
  icon: React.ComponentType<{ className?: string }>;
  label: string;
  value: string;
  hint: string;
  href: string;
}) {
  return (
    <Link
      href={href}
      className="glass rounded-2xl p-5 hover:bg-muted/30 transition-colors group block"
    >
      <div className="flex items-center gap-2 mb-2">
        <Icon className="w-4 h-4 text-primary" />
        <span className="text-xs text-muted-foreground uppercase tracking-wider">
          {label}
        </span>
      </div>
      <p className="font-medium truncate">{value}</p>
      <p className="text-xs text-muted-foreground mt-0.5 truncate">{hint}</p>
      <div className="flex items-center gap-1 text-xs text-primary opacity-0 group-hover:opacity-100 transition-opacity mt-2">
        Manage
        <ArrowRight className="w-3 h-3" />
      </div>
    </Link>
  );
}
