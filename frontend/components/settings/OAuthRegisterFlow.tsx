/**
 * OAuthRegisterFlow — v5.6.0, v5.7.0 update
 *
 * Multi-step OAuth registration flow. The user clicks
 * "Register" on a dynamic service (Spotify), gets
 * redirected to the provider, comes back, and the
 * butler walks them through the steps.
 *
 * Steps:
 * 1. "Start" — call POST /api/oauth/{service}/register
 *    → returns an authorize URL. The widget opens the
 *    URL in a new tab.
 * 2. "Waiting for callback" — the user comes back after
 *    approving on the provider's site. The widget polls
 *    /api/oauth/{service}/callback-completed every
 *    500ms (v5.7.0; was 3s in v5.6.0). When the
 *    callback tab has recorded completion, the widget
 *    transitions to "Done" without waiting for the
 *    3s poll.
 * 3. "Done" — the credential is active. Show the expiry
 *    and a "Refresh now" button.
 *
 * For manual services, the widget shows the steps inline
 * (no multi-step dance; the user pastes the client_id +
 * client_secret).
 */
"use client";

import { useEffect, useState } from "react";
import { api, apiPost, ApiError } from "../../app/api-client";
import { Loader2, ExternalLink, CheckCircle2, XCircle, RefreshCw, BookOpen } from "lucide-react";

type ServiceStatus = {
  service_id: string;
  display_name: string;
  registration_method: "dynamic" | "manual";
  supports_oauth: boolean;
  client_id_configured: boolean;
  client_secret_configured: boolean | null;
  client_id_preview: string;
  instructions: string[];
};

type Step = "idle" | "starting" | "waiting" | "done" | "error";

type Props = {
  service: ServiceStatus;
  onSuccess: () => void;
};

export function OAuthRegisterFlow({ service, onSuccess }: Props) {
  const [step, setStep] = useState<Step>("idle");
  const [error, setError] = useState<string | null>(null);
  const [authorizeUrl, setAuthorizeUrl] = useState<string | null>(null);
  const [pollCount, setPollCount] = useState(0);

  async function startDynamic() {
    setStep("starting");
    setError(null);
    try {
      const result = await apiPost<{ authorize_url?: string }>(
        `/api/oauth/${service.service_id}/start`,
        {},
      );
      // The /start endpoint may redirect directly. For
      // services with dynamic registration, we expect
      // the butler to have already done the registration
      // and now we just need the user to authorize the
      // access. Try /register first.
      try {
        const regResult = await apiPost<{
          client_id_preview: string;
          client_secret_written_to_env: boolean;
        }>(`/api/oauth/${service.service_id}/register`, {});
        setStep("waiting");
        // Open the authorize URL in a new tab
        if (result.authorize_url) {
          setAuthorizeUrl(result.authorize_url);
          window.open(result.authorize_url, "_blank", "noopener");
        }
        // Start polling for completion
        pollForCompletion(regResult.client_id_preview);
      } catch (regErr) {
        // /register may not exist for this service. Fall
        // back to /start flow (which returns authorize_url)
        if (result.authorize_url) {
          setAuthorizeUrl(result.authorize_url);
          window.open(result.authorize_url, "_blank", "noopener");
          setStep("waiting");
          pollForCompletion("");
        } else {
          throw regErr;
        }
      }
    } catch (e) {
      setError(e instanceof ApiError ? e.message : String(e));
      setStep("error");
    }
  }

  async function pollForCompletion(expectedClientId: string) {
    // v5.7.0: poll /api/oauth/{service}/callback-completed
    // every 500ms for up to 60s. This is the fast path:
    // when the callback tab records completion, we know
    // within 500ms instead of 3s.
    const fastMaxPolls = 120;
    for (let i = 0; i < fastMaxPolls; i++) {
      setPollCount(i + 1);
      await new Promise((r) => setTimeout(r, 500));
      try {
        const cb = await api<{
          completed: boolean;
          success: boolean;
          error: string | null;
        }>(
          `/api/oauth/${service.service_id}/callback-completed?user_id=default`,
        );
        if (cb.completed) {
          if (cb.success) {
            setStep("done");
            onSuccess();
            return;
          }
          setError(cb.error || "Provider rejected the OAuth callback");
          setStep("error");
          return;
        }
      } catch {
        // Network error — keep polling
      }
    }
    setError("Timed out waiting for callback. Did you approve on the provider's site?");
    setStep("error");
  }

  // Dynamic service: multi-step flow
  if (service.registration_method === "dynamic" && service.supports_oauth) {
    return (
      <div className="rounded-lg border border-gray-200 bg-white p-3 space-y-2">
        {step === "idle" && (
          <button
            onClick={startDynamic}
            className="inline-flex items-center gap-1.5 rounded-md bg-blue-600 px-3 py-1.5 text-sm font-medium text-white hover:bg-blue-700"
          >
            <ExternalLink className="h-4 w-4" />
            Register with {service.display_name}
          </button>
        )}
        {step === "starting" && (
          <div className="flex items-center gap-2 text-sm text-gray-700">
            <Loader2 className="h-4 w-4 animate-spin" />
            Starting registration…
          </div>
        )}
        {step === "waiting" && (
          <div className="space-y-2">
            <div className="flex items-center gap-2 text-sm text-gray-700">
              <Loader2 className="h-4 w-4 animate-spin" />
              Waiting for you to approve on the provider's site…
            </div>
            {authorizeUrl && (
              <a
                href={authorizeUrl}
                target="_blank"
                rel="noopener noreferrer"
                className="inline-flex items-center gap-1 text-sm text-blue-600 hover:underline"
              >
                <ExternalLink className="h-3 w-3" />
                Reopen the authorization window
              </a>
            )}
            <p className="text-xs text-gray-500">
              Polled {pollCount} time{pollCount === 1 ? "" : "s"}…
            </p>
          </div>
        )}
        {step === "done" && (
          <div className="flex items-center gap-2 text-sm text-green-700">
            <CheckCircle2 className="h-4 w-4" />
            {service.display_name} is connected.
          </div>
        )}
        {step === "error" && (
          <div className="flex items-start gap-2 text-sm text-red-700">
            <XCircle className="h-4 w-4 mt-0.5" />
            <div>
              <strong>Registration failed.</strong>
              <p className="text-xs text-red-600">{error}</p>
              <button
                onClick={() => {
                  setStep("idle");
                  setError(null);
                }}
                className="mt-1 text-xs text-blue-600 hover:underline"
              >
                Try again
              </button>
            </div>
          </div>
        )}
      </div>
    );
  }
  // Manual service: render instructions inline (handled
  // by the parent component)
  return null;
}

/**
 * RefreshNowButton — v5.6.0
 *
 * Renders a "Refresh now" button that calls
 * /api/oauth/{service}/refresh-now. Shows the result.
 */
export function RefreshNowButton({ serviceId }: { serviceId: string }) {
  const [refreshing, setRefreshing] = useState(false);
  const [result, setResult] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);

  async function refresh() {
    setRefreshing(true);
    setResult(null);
    setError(null);
    try {
      const r = await apiPost<{
        refreshed: boolean;
        expires_in_seconds: number | null;
      }>(`/api/oauth/${serviceId}/refresh-now`, {});
      if (r.refreshed) {
        if (r.expires_in_seconds !== null) {
          const hours = Math.floor(r.expires_in_seconds / 3600);
          const minutes = Math.floor((r.expires_in_seconds % 3600) / 60);
          setResult(
            `Refreshed. New expiry: ${hours}h ${minutes}m from now.`,
          );
        } else {
          setResult("Refreshed. New expiry: never.");
        }
      } else {
        setResult("Token was still fresh — no refresh needed.");
      }
    } catch (e) {
      setError(e instanceof ApiError ? e.message : String(e));
    } finally {
      setRefreshing(false);
    }
  }

  return (
    <div className="space-y-1">
      <button
        onClick={refresh}
        disabled={refreshing}
        className="inline-flex items-center gap-1.5 rounded-md border border-gray-200 bg-white px-3 py-1.5 text-sm font-medium text-gray-700 hover:bg-gray-50 disabled:opacity-50"
      >
        {refreshing ? <Loader2 className="h-4 w-4 animate-spin" /> : <RefreshCw className="h-4 w-4" />}
        Refresh now
      </button>
      {result && <p className="text-xs text-green-700">{result}</p>}
      {error && <p className="text-xs text-red-700">{error}</p>}
    </div>
  );
}
