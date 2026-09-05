"use client";

import Link from "next/link";
import { useAuth } from "../auth-context";
import { LogOut, Settings, User as UserIcon, HelpCircle, Activity } from "lucide-react";
import { APP_VERSION } from "../version";

export function Nav() {
  const { user, loading, logout } = useAuth();

  return (
    <nav className="border-b border-border/40 bg-background/50 backdrop-blur-sm sticky top-0 z-50">
      <div className="max-w-6xl mx-auto px-6 h-14 flex items-center justify-between">
        <Link href="/" className="font-semibold text-lg flex items-center gap-2">
          <span className="w-7 h-7 rounded-lg bg-primary flex items-center justify-center text-primary-foreground text-sm">
            ◆
          </span>
          Twin
          <span className="text-xs text-muted-foreground/60 font-mono hidden sm:inline">
            v{APP_VERSION}
          </span>
        </Link>

        <div className="flex items-center gap-2">
          <Link
            href="/help"
            className="text-sm text-muted-foreground hover:text-foreground flex items-center gap-1.5 px-3 py-1.5 rounded-md hover:bg-muted"
            title="Setup guide"
          >
            <HelpCircle className="w-4 h-4" />
            <span className="hidden sm:inline">Help</span>
          </Link>
          <Link
            href="/status"
            className="text-sm text-muted-foreground hover:text-foreground flex items-center gap-1.5 px-3 py-1.5 rounded-md hover:bg-muted"
            title="Service health"
          >
            <Activity className="w-4 h-4" />
            <span className="hidden sm:inline">Status</span>
          </Link>
          {loading ? (
            <span className="text-sm text-muted-foreground">…</span>
          ) : user ? (
            <>
              <Link
                href="/settings/profile"
                className="text-sm text-muted-foreground hover:text-foreground flex items-center gap-1.5 px-3 py-1.5 rounded-md hover:bg-muted"
              >
                <Settings className="w-4 h-4" />
                Settings
              </Link>
              <div className="flex items-center gap-2 pl-3 border-l border-border/40">
                <div className="w-7 h-7 rounded-full bg-primary/20 flex items-center justify-center text-primary text-xs font-medium">
                  {(user.name || user.email || "?").charAt(0).toUpperCase()}
                </div>
                <span className="text-sm text-muted-foreground hidden sm:inline">
                  {user.name || user.email}
                </span>
              </div>
              <button
                onClick={logout}
                className="text-sm text-muted-foreground hover:text-foreground flex items-center gap-1.5 px-3 py-1.5 rounded-md hover:bg-muted"
                title="Log out"
              >
                <LogOut className="w-4 h-4" />
              </button>
            </>
          ) : (
            <>
              <Link
                href="/login"
                className="text-sm text-muted-foreground hover:text-foreground px-3 py-1.5"
              >
                Log in
              </Link>
              <Link
                href="/signup"
                className="text-sm bg-primary text-primary-foreground px-4 py-1.5 rounded-md hover:bg-primary/90"
              >
                Sign up
              </Link>
            </>
          )}
        </div>
      </div>
    </nav>
  );
}
