"use client";

import { useEffect } from "react";
import { useRouter, usePathname } from "next/navigation";
import Link from "next/link";
import { User, Brain, Mic, Database, MessageCircle, AlertCircle, Image as ImageIcon, Video as VideoIcon, Sparkles, Shield, Key, ListChecks } from "lucide-react";
import { useAuth } from "../auth-context";

const SECTIONS = [
  { href: "/settings/profile", label: "Profile", icon: User },
  { href: "/settings/persona", label: "Persona", icon: Brain },
  { href: "/settings/voice", label: "Voice", icon: Mic },
  { href: "/settings/look", label: "Look", icon: ImageIcon },
  { href: "/settings/video", label: "Video", icon: VideoIcon },
  { href: "/settings/memories", label: "Memories", icon: Database },
  { href: "/settings/conversations", label: "Conversations", icon: MessageCircle },
  { href: "/settings/skills", label: "Skills", icon: Sparkles },
  { href: "/settings/credentials", label: "Connections", icon: Key },
  { href: "/settings/facts", label: "Things you've told me", icon: ListChecks },
  { href: "/settings/refusals", label: "Refusals", icon: Shield },
];

export default function SettingsLayout({ children }: { children: React.ReactNode }) {
  const { user, loading } = useAuth();
  const router = useRouter();
  const pathname = usePathname();

  useEffect(() => {
    if (!loading && !user) {
      router.push("/login");
    }
  }, [user, loading, router]);

  if (loading) {
    return (
      <main className="min-h-screen flex items-center justify-center">
        <div className="text-muted-foreground">Loading…</div>
      </main>
    );
  }

  if (!user) return null;

  return (
    <main className="min-h-screen px-4 sm:px-6 py-6 sm:py-10">
      <div className="max-w-5xl mx-auto lg:grid lg:grid-cols-[220px_1fr] lg:gap-10">
        {/* Mobile: horizontal scrollable nav. Desktop: vertical sidebar. */}
        <aside className="lg:space-y-1 -mx-4 sm:mx-0 lg:mx-0 mb-4 lg:mb-0">
          <h2 className="hidden lg:block text-xs font-semibold text-muted-foreground uppercase tracking-wider mb-3 px-3">
            Settings
          </h2>
          <nav
            className="flex lg:flex-col gap-1 overflow-x-auto lg:overflow-x-visible px-4 sm:px-0 pb-1 lg:pb-0 scrollbar-thin"
            aria-label="Settings sections"
          >
            {SECTIONS.map((s) => {
              const active = pathname === s.href;
              const Icon = s.icon;
              return (
                <Link
                  key={s.href}
                  href={s.href}
                  className={`flex items-center gap-2 px-3 py-2 rounded-md text-sm transition-colors whitespace-nowrap flex-shrink-0 ${
                    active
                      ? "bg-primary/10 text-primary font-medium"
                      : "text-muted-foreground hover:text-foreground hover:bg-muted"
                  }`}
                >
                  <Icon className="w-4 h-4" />
                  {s.label}
                </Link>
              );
            })}
          </nav>
        </aside>

        <div className="min-w-0">{children}</div>
      </div>
    </main>
  );
}
