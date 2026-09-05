"use client";

import Link from "next/link";
import { ArrowRight, Loader2 } from "lucide-react";
import { useAuth } from "../auth-context";

export function HomeCta() {
  const { user, loading } = useAuth();

  if (loading) {
    return (
      <div className="flex items-center justify-center h-14">
        <Loader2 className="w-5 h-5 animate-spin text-muted-foreground" />
      </div>
    );
  }

  if (user) {
    return (
      <div className="flex items-center justify-center gap-4">
        <Link
          href={user.has_twin ? "/settings/profile" : "/onboarding"}
          className="btn-primary inline-flex items-center gap-2 text-lg"
        >
          {user.has_twin ? "Open settings" : "Continue setting up your twin"}
          <ArrowRight className="w-5 h-5" />
        </Link>
        {user.has_twin && (
          <Link href="/settings/conversations" className="btn-ghost text-muted-foreground">
            View conversations
          </Link>
        )}
      </div>
    );
  }

  return (
    <div className="flex items-center justify-center gap-4">
      <Link
        href="/onboarding"
        className="btn-primary inline-flex items-center gap-2 text-lg"
      >
        Create your twin
        <ArrowRight className="w-5 h-5" />
      </Link>
      <Link href="/login" className="btn-ghost text-muted-foreground">
        Log in
      </Link>
    </div>
  );
}
