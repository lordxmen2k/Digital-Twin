/**
 * BroadcastChannel hook — v5.8.0
 *
 * Cross-tab synchronization via the BroadcastChannel
 * API. When the user has /settings/credentials open in
 * multiple tabs (e.g. a register flow in one tab and
 * the audit log in another), they need to stay in sync
 * without polling.
 *
 * The hook subscribes to a named channel and exposes
 * a `post()` function for sending messages. All tabs
 * subscribed to the same channel receive the messages.
 *
 * Fallback: if BroadcastChannel is not supported (older
 * browsers), the hook falls back to a no-op (the
 * existing polling mechanisms still work).
 *
 * Channels used in v5.8.0:
 * - "butler-credentials" — credential revocation events
 * - "butler-refresh-log" — refresh log updates
 * - "butler-scheduler" — scheduler start/stop events
 */
"use client";

import { useEffect, useRef, useCallback } from "react";

export type BroadcastMessage =
  | { kind: "credentials.changed"; userId: string }
  | { kind: "credentials.revoked"; userId: string; credentialId: string }
  | { kind: "refresh-log.updated"; userId: string; serviceId?: string }
  | { kind: "scheduler.started"; userId: string }
  | { kind: "scheduler.stopped"; userId: string }
  | { kind: "scheduler.sweep-complete"; userId: string; refreshed: number };

export function useBroadcastChannel(
  channelName: string,
  onMessage: (msg: BroadcastMessage) => void,
) {
  const channelRef = useRef<BroadcastChannel | null>(null);
  const isSupported = typeof window !== "undefined"
    && "BroadcastChannel" in window;

  useEffect(() => {
    if (!isSupported) return;
    const ch = new BroadcastChannel(channelName);
    channelRef.current = ch;
    ch.onmessage = (e: MessageEvent) => {
      onMessage(e.data as BroadcastMessage);
    };
    return () => {
      ch.close();
      channelRef.current = null;
    };
    // We intentionally don't include onMessage in the
    // dep array; the caller is expected to pass a
    // stable callback (e.g. via useCallback or a
    // module-level function).
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [channelName, isSupported]);

  const post = useCallback((msg: BroadcastMessage) => {
    if (channelRef.current) {
      channelRef.current.postMessage(msg);
    }
  }, []);

  return { post, isSupported };
}

/**
 * Helper to send a one-off message without setting up
 * a full subscription. Useful for action handlers
 * (e.g. onRevoke).
 */
export function postBroadcast(
  channelName: string,
  msg: BroadcastMessage,
) {
  if (typeof window === "undefined" || !("BroadcastChannel" in window)) {
    return;
  }
  const ch = new BroadcastChannel(channelName);
  ch.postMessage(msg);
  ch.close();
}
