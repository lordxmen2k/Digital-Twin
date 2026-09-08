/**
 * ShareModeWidget — v6.0
 *
 * Settings widget for the v6.0 share mode. The
 * user can:
 * - See all their active shares
 * - Create a new share (with type, label, email)
 * - Revoke a share
 * - See the access count for each share
 */
"use client";

import { useEffect, useState } from "react";
import { api, apiPost, apiDelete, ApiError } from "../../app/api-client";
import { Loader2, Plus, Trash2, Copy, Check, Link as LinkIcon } from "lucide-react";

type Share = {
  share_id: string;
  owner_user_id: string;
  share_type: "read-only" | "interact" | "full";
  shared_with_email: string | null;
  label: string | null;
  created_at: number;
  expires_at: number | null;
  revoked_at: number | null;
  is_active: boolean;
  access_count: number;
  last_accessed_at: number | null;
};

type SharesData = {
  shares: Share[];
};

export function ShareModeWidget({ userId = "default" }: { userId?: string }) {
  const [data, setData] = useState<SharesData | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const [showCreate, setShowCreate] = useState(false);

  async function load() {
    try {
      const result = await api<SharesData>(
        `/api/shares?owner_user_id=${userId}`,
      );
      setData(result);
      setError(null);
    } catch (e) {
      setError(e instanceof ApiError ? e.message : String(e));
    }
  }

  async function revoke(shareId: string) {
    if (!confirm("Revoke this share? Anyone with the link will no longer have access.")) {
      return;
    }
    setBusy(true);
    try {
      await apiDelete(
        `/api/shares/${shareId}?owner_user_id=${userId}`,
      );
      await load();
    } catch (e) {
      setError(e instanceof ApiError ? e.message : String(e));
    } finally {
      setBusy(false);
    }
  }

  useEffect(() => {
    load();
  }, [userId]);

  if (error) {
    return (
      <div className="rounded-lg border border-red-200 bg-red-50 p-4">
        <p className="text-sm text-red-800">Share error: {error}</p>
      </div>
    );
  }
  if (!data) {
    return (
      <div className="flex items-center gap-2 text-sm text-gray-500">
        <Loader2 className="h-4 w-4 animate-spin" />
        Loading shares…
      </div>
    );
  }

  return (
    <div className="rounded-lg border border-gray-200 bg-white p-4 space-y-3">
      <div className="flex items-center justify-between">
        <h3 className="text-base font-semibold text-gray-900">
          Share with friends &amp; family
        </h3>
        <button
          onClick={() => setShowCreate(!showCreate)}
          className="inline-flex items-center gap-1 rounded-md bg-blue-600 px-2 py-1 text-xs font-medium text-white hover:bg-blue-700"
        >
          <Plus className="h-3 w-3" /> New share
        </button>
      </div>
      <p className="text-sm text-gray-500">
        Open your butler to others. Read-only shares
        let friends see your facts + journal entries.
        Interact shares let them chat with your twin.
        Full shares are like a separate account on
        your butler.
      </p>
      {showCreate && (
        <CreateShareForm
          userId={userId}
          onCreated={() => {
            setShowCreate(false);
            load();
          }}
        />
      )}
      {data.shares.length === 0 ? (
        <p className="text-sm text-gray-500 italic">
          No active shares. Click &quot;New share&quot;
          to create one.
        </p>
      ) : (
        <ul className="divide-y">
          {data.shares.map((s) => (
            <ShareRow
              key={s.share_id}
              share={s}
              onRevoke={() => revoke(s.share_id)}
              busy={busy}
            />
          ))}
        </ul>
      )}
    </div>
  );
}

function ShareRow({
  share,
  onRevoke,
  busy,
}: {
  share: Share;
  onRevoke: () => void;
  busy: boolean;
}) {
  const [copied, setCopied] = useState(false);
  const url = `${typeof window !== "undefined" ? window.location.origin : ""}/share/${share.share_id}`;

  function copyUrl() {
    if (typeof navigator !== "undefined" && navigator.clipboard) {
      navigator.clipboard.writeText(url);
      setCopied(true);
      setTimeout(() => setCopied(false), 2000);
    }
  }

  return (
    <li className="py-3 space-y-1">
      <div className="flex items-center justify-between gap-2">
        <div>
          <span className="font-medium text-gray-900">
            {share.label || `Share ${share.share_id.slice(0, 6)}`}
          </span>
          <span className={
            share.share_type === "read-only"
              ? "ml-2 inline-flex items-center rounded-full bg-gray-100 px-2 py-0.5 text-xs font-medium text-gray-700"
              : share.share_type === "interact"
                ? "ml-2 inline-flex items-center rounded-full bg-blue-100 px-2 py-0.5 text-xs font-medium text-blue-700"
                : "ml-2 inline-flex items-center rounded-full bg-amber-100 px-2 py-0.5 text-xs font-medium text-amber-700"
          }>
            {share.share_type}
          </span>
          {share.revoked_at && (
            <span className="ml-2 inline-flex items-center rounded-full bg-red-100 px-2 py-0.5 text-xs font-medium text-red-700">
              revoked
            </span>
          )}
        </div>
        <div className="flex items-center gap-1">
          {!share.revoked_at && (
            <button
              onClick={copyUrl}
              className="inline-flex items-center gap-1 rounded-md border border-gray-300 bg-white px-2 py-1 text-xs font-medium text-gray-700 hover:bg-gray-50"
            >
              {copied ? (
                <>
                  <Check className="h-3 w-3 text-green-500" />
                  Copied
                </>
              ) : (
                <>
                  <Copy className="h-3 w-3" />
                  Copy link
                </>
              )}
            </button>
          )}
          <button
            onClick={onRevoke}
            disabled={busy || !!share.revoked_at}
            className="inline-flex items-center gap-1 rounded-md border border-gray-300 bg-white px-2 py-1 text-xs font-medium text-gray-700 hover:bg-gray-50 disabled:opacity-50"
          >
            <Trash2 className="h-3 w-3" /> Revoke
          </button>
        </div>
      </div>
      <div className="text-xs text-gray-500 flex items-center gap-2">
        <LinkIcon className="h-3 w-3" />
        <code className="text-xs">
          /share/{share.share_id.slice(0, 8)}…
        </code>
        <span>·</span>
        <span>{share.access_count} accesses</span>
        {share.expires_at && (
          <>
            <span>·</span>
            <span>
              Expires {formatRelativeTime(share.expires_at)}
            </span>
          </>
        )}
      </div>
    </li>
  );
}

function CreateShareForm({
  userId,
  onCreated,
}: {
  userId: string;
  onCreated: () => void;
}) {
  const [shareType, setShareType] = useState<"read-only" | "interact" | "full">("read-only");
  const [label, setLabel] = useState("");
  const [email, setEmail] = useState("");
  const [expiresInDays, setExpiresInDays] = useState(30);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);

  async function create() {
    setBusy(true);
    try {
      await apiPost("/api/shares", {
        owner_user_id: userId,
        share_type: shareType,
        label: label || null,
        shared_with_email: email || null,
        expires_in_days: expiresInDays,
      });
      onCreated();
    } catch (e) {
      setError(e instanceof ApiError ? e.message : String(e));
    } finally {
      setBusy(false);
    }
  }

  return (
    <div className="rounded-md border border-gray-200 bg-gray-50 p-3 space-y-2">
      <select
        value={shareType}
        onChange={(e) => setShareType(e.target.value as "read-only" | "interact" | "full")}
        className="block w-full rounded-md border border-gray-300 px-2 py-1 text-sm"
      >
        <option value="read-only">Read-only (see facts + journal)</option>
        <option value="interact">Interact (chat with the twin)</option>
        <option value="full">Full (separate account)</option>
      </select>
      <input
        type="text"
        value={label}
        onChange={(e) => setLabel(e.target.value)}
        placeholder="Label (e.g. 'For mom')"
        className="block w-full rounded-md border border-gray-300 px-2 py-1 text-sm"
      />
      <input
        type="email"
        value={email}
        onChange={(e) => setEmail(e.target.value)}
        placeholder="Friend's email (optional)"
        className="block w-full rounded-md border border-gray-300 px-2 py-1 text-sm"
      />
      <input
        type="number"
        value={expiresInDays}
        onChange={(e) => setExpiresInDays(parseInt(e.target.value, 10))}
        min={1}
        max={365}
        className="block w-full rounded-md border border-gray-300 px-2 py-1 text-sm"
      />
      {error && (
        <p className="text-xs text-red-700">{error}</p>
      )}
      <button
        onClick={create}
        disabled={busy}
        className="inline-flex items-center gap-1 rounded-md bg-blue-600 px-3 py-1.5 text-sm font-medium text-white hover:bg-blue-700 disabled:opacity-50"
      >
        Create share
      </button>
    </div>
  );
}

function formatRelativeTime(timestamp: number): string {
  const now = Date.now() / 1000;
  const seconds = Math.floor(now - timestamp);
  if (seconds < 0) {
    const future = -seconds;
    if (future < 86400) return `in ${Math.floor(future / 3600)}h`;
    return `in ${Math.floor(future / 86400)}d`;
  }
  if (seconds < 60) return "just now";
  if (seconds < 3600) return `${Math.floor(seconds / 60)}m ago`;
  if (seconds < 86400) return `${Math.floor(seconds / 3600)}h ago`;
  return `${Math.floor(seconds / 86400)}d ago`;
}
