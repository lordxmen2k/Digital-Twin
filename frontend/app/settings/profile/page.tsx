"use client";

import { useEffect, useState } from "react";
import { useAuth } from "../../auth-context";
import { api } from "../../api-client";
import { Loader2, Save, Check, MessageCircle, Trash2, AlertTriangle, Download } from "lucide-react";
import { useRouter } from "next/navigation";

type Profile = {
  id: string;
  email: string | null;
  name: string | null;
  telegram_id: number | null;
  telegram_username: string | null;
  tier: string;
  created_at: string;
  last_login_at: string | null;
};

type Voice = {
  id: string;
  name: string;
  gender: "male" | "female";
  f0: number;
};

export default function ProfilePage() {
  const { user, refresh, logout } = useAuth();
  const router = useRouter();
  const [profile, setProfile] = useState<Profile | null>(null);
  const [name, setName] = useState("");
  const [exporting, setExporting] = useState(false);
  const [deleting, setDeleting] = useState(false);
  const [telegramId, setTelegramId] = useState("");
  const [botUsername, setBotUsername] = useState<string | null>(null);
  const [loading, setLoading] = useState(true);
  const [saving, setSaving] = useState(false);
  const [linking, setLinking] = useState(false);
  const [saved, setSaved] = useState(false);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    (async () => {
      try {
        const p = await api<Profile>("/api/settings/profile");
        setProfile(p);
        setName(p.name || "");
      } catch (e: any) {
        setError(e.message);
      } finally {
        setLoading(false);
      }
    })();
  }, []);

  async function saveName() {
    setSaving(true);
    setSaved(false);
    setError(null);
    try {
      const p = await api<Profile>("/api/settings/profile", {
        method: "PATCH",
        body: JSON.stringify({ name }),
      });
      setProfile(p);
      await refresh();
      setSaved(true);
      setTimeout(() => setSaved(false), 2000);
    } catch (e: any) {
      setError(e.message);
    } finally {
      setSaving(false);
    }
  }

  async function linkTelegram() {
    setLinking(true);
    setError(null);
    try {
      const r = await api<{ success: boolean; telegram_id: number; bot_username: string | null }>(
        "/api/settings/link-telegram",
        {
          method: "POST",
          body: JSON.stringify({ telegram_id: parseInt(telegramId, 10) }),
        }
      );
      setBotUsername(r.bot_username);
      setTelegramId("");
      const p = await api<Profile>("/api/settings/profile");
      setProfile(p);
      await refresh();
    } catch (e: any) {
      setError(e.message);
    } finally {
      setLinking(false);
    }
  }

  async function exportData(format: "json" | "markdown" | "html" | "pdf") {
    setExporting(true);
    setError(null);
    try {
      const baseUrl = process.env.NEXT_PUBLIC_API_URL || "http://localhost:8000";
      const url =
        format === "json"
          ? `${baseUrl}/api/me/export`
          : `${baseUrl}/api/exports/${format}`;
      const res = await fetch(url, { credentials: "include" });
      if (!res.ok) throw new Error(`Export failed (${res.status})`);
      const blob = await res.blob();
      const objUrl = URL.createObjectURL(blob);
      const a = document.createElement("a");
      a.href = objUrl;
      // Pick the right extension + filename per format
      const ext =
        format === "markdown" ? "zip"
        : format === "json" ? "json"
        : format; // html, pdf
      a.download = `twin-export-${new Date().toISOString().slice(0, 10)}.${ext}`;
      document.body.appendChild(a);
      a.click();
      document.body.removeChild(a);
      URL.revokeObjectURL(objUrl);
    } catch (e: any) {
      setError(e.message);
    } finally {
      setExporting(false);
    }
  }

  async function deleteAccount() {
    if (!confirm(
      "Are you sure you want to permanently delete your account?\n\n" +
      "This will delete your account, your twin, all conversations, all " +
      "memories, and all voice profiles. This cannot be undone."
    )) {
      return;
    }
    // Double confirmation
    if (!confirm("Really delete? Type this in your head: yes, delete everything.")) {
      return;
    }
    setDeleting(true);
    setError(null);
    try {
      await fetch(
        `${process.env.NEXT_PUBLIC_API_URL || "http://localhost:8000"}/api/me`,
        { method: "DELETE", credentials: "include" }
      );
      // Log out locally and redirect to home
      await logout();
      router.push("/");
    } catch (e: any) {
      setError(e.message);
      setDeleting(false);
    }
  }

  if (loading) {
    return (
      <div className="flex items-center justify-center py-20">
        <Loader2 className="w-6 h-6 animate-spin text-muted-foreground" />
      </div>
    );
  }

  if (!profile) {
    return <div className="text-red-400">Failed to load profile</div>;
  }

  return (
    <div className="space-y-10">
      <header>
        <h1 className="text-3xl font-bold">Profile</h1>
        <p className="text-muted-foreground mt-1">Your account details and connections</p>
      </header>

      {error && (
        <div className="p-3 rounded-md bg-red-500/10 border border-red-500/20 text-red-400 text-sm">
          {error}
        </div>
      )}

      {/* Account */}
      <section className="space-y-4">
        <h2 className="text-lg font-semibold">Account</h2>
        <div className="glass rounded-2xl p-6 space-y-4">
          <Field label="Email" hint="Used to log in">
            <div className="text-sm text-muted-foreground py-2">{profile.email}</div>
          </Field>
          <Field label="Display name" hint="What should we call you?">
            <div className="flex gap-2">
              <input
                value={name}
                onChange={(e) => setName(e.target.value)}
                className="input flex-1"
                maxLength={100}
              />
              <button
                onClick={saveName}
                disabled={saving || name === profile.name}
                className="btn-primary flex items-center gap-2"
              >
                {saving ? (
                  <Loader2 className="w-4 h-4 animate-spin" />
                ) : saved ? (
                  <Check className="w-4 h-4" />
                ) : (
                  <Save className="w-4 h-4" />
                )}
                {saved ? "Saved" : "Save"}
              </button>
            </div>
          </Field>
          <div className="text-xs text-muted-foreground pt-2 border-t border-border/40">
            Member since {new Date(profile.created_at).toLocaleDateString()}
            {profile.last_login_at && (
              <> · Last login {new Date(profile.last_login_at).toLocaleString()}</>
            )}
          </div>
        </div>
      </section>

      {/* Telegram */}
      <section className="space-y-4">
        <h2 className="text-lg font-semibold">Telegram</h2>
        <div className="glass rounded-2xl p-6 space-y-4">
          {profile.telegram_id ? (
            <div className="space-y-2">
              <div className="flex items-center gap-2 text-sm">
                <Check className="w-4 h-4 text-green-400" />
                <span>
                  Connected as <code className="px-1.5 py-0.5 rounded bg-muted">
                    {profile.telegram_id}
                  </code>
                  {profile.telegram_username && ` (@${profile.telegram_username})`}
                </span>
              </div>
              <p className="text-xs text-muted-foreground">
                Send a voice message to your bot on Telegram and your twin will reply.
              </p>
            </div>
          ) : (
            <>
              <p className="text-sm text-muted-foreground">
                Link your Telegram account so you can talk to your twin from your phone.
              </p>
              <ol className="text-sm text-muted-foreground space-y-1 list-decimal list-inside">
                <li>
                  Open Telegram and message <a href="https://t.me/userinfobot" target="_blank" rel="noopener noreferrer" className="text-primary hover:underline">@userinfobot</a> to get your numeric user ID
                </li>
                <li>
                  Send <code className="px-1.5 py-0.5 rounded bg-muted">/start</code> to{" "}
                  {botUsername ? (
                    <a href={`https://t.me/${botUsername.replace("@", "")}`} target="_blank" rel="noopener noreferrer" className="text-primary hover:underline">@{botUsername.replace("@", "")}</a>
                  ) : (
                    "your bot"
                  )}
                </li>
                <li>Enter your Telegram user ID below</li>
              </ol>
              <div className="flex gap-2">
                <input
                  type="number"
                  value={telegramId}
                  onChange={(e) => setTelegramId(e.target.value)}
                  className="input flex-1"
                  placeholder="e.g. 123456789"
                />
                <button
                  onClick={linkTelegram}
                  disabled={linking || !telegramId}
                  className="btn-primary flex items-center gap-2"
                >
                  {linking ? <Loader2 className="w-4 h-4 animate-spin" /> : <MessageCircle className="w-4 h-4" />}
                  Link
                </button>
              </div>
            </>
          )}
        </div>
      </section>

      {/* Danger zone: delete account */}
      <section className="space-y-3 pt-6 border-t border-border/40">
        <h2 className="text-lg font-semibold text-red-400">Delete account</h2>
        <div className="glass rounded-2xl p-5 space-y-3 border border-red-500/20">
          <p className="text-sm text-muted-foreground">
            Permanently delete your account, your twin, all conversations, all
            memories, and all voice profiles. <strong className="text-foreground">This cannot be undone.</strong>
          </p>
          <p className="text-xs text-muted-foreground">
            We recommend downloading a copy of your data first.
          </p>
          <div className="flex flex-wrap gap-2 pt-2">
            <button
              onClick={() => exportData("json")}
              disabled={exporting}
              className="btn-ghost text-sm flex items-center gap-2"
            >
              {exporting === false || (exporting as any) === "json" ? null : (
                <Loader2 className="w-4 h-4 animate-spin" />
              )}
              <Download className="w-4 h-4" />
              JSON
            </button>
            <button
              onClick={() => exportData("markdown")}
              disabled={exporting}
              className="btn-ghost text-sm flex items-center gap-2"
              title="Zip of .md files — importable into Obsidian, Bear, Notion"
            >
              <Download className="w-4 h-4" />
              Markdown (.zip)
            </button>
            <button
              onClick={() => exportData("html")}
              disabled={exporting}
              className="btn-ghost text-sm flex items-center gap-2"
              title="Self-contained HTML — opens in any browser"
            >
              <Download className="w-4 h-4" />
              HTML
            </button>
            <button
              onClick={() => exportData("pdf")}
              disabled={exporting}
              className="btn-ghost text-sm flex items-center gap-2"
              title="Paginated PDF (requires fpdf2 installed server-side)"
            >
              <Download className="w-4 h-4" />
              PDF
            </button>
            <button
              onClick={deleteAccount}
              disabled={deleting}
              className="bg-red-500/10 hover:bg-red-500/20 text-red-400 border border-red-500/30 text-sm rounded-xl px-4 py-2 flex items-center gap-2 disabled:opacity-50"
            >
              {deleting ? (
                <Loader2 className="w-4 h-4 animate-spin" />
              ) : (
                <AlertTriangle className="w-4 h-4" />
              )}
              Delete my account
            </button>
          </div>
          <p className="text-xs text-muted-foreground/80 italic">
            Markdown = zip of .md files (Obsidian, Bear, Notion import).
            HTML = self-contained archive, opens in any browser.
            PDF requires the fpdf2 package on the server.
          </p>
        </div>
      </section>
    </div>
  );
}

function Field({ label, hint, children }: { label: string; hint?: string; children: React.ReactNode }) {
  return (
    <div>
      <label className="block text-sm font-medium mb-1">{label}</label>
      {hint && <p className="text-xs text-muted-foreground mb-2">{hint}</p>}
      {children}
    </div>
  );
}
