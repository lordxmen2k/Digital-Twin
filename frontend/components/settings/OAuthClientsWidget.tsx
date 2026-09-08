/**
 * OAuthClientsWidget — v5.5.0
 *
 * Renders the OAuth client status on /settings. Shows:
 * - Per-service registration method (dynamic / manual)
 * - Whether client_id is configured
 * - For manual services: expandable "How to register" steps
 * - "Register" button for dynamic services
 *
 * Tone: butler is helpful but doesn't lecture. The
 * manual instructions are short, scannable, and use
 * "you" not "the user".
 */
"use client";

import { useEffect, useState } from "react";
import { api, apiPost, ApiError } from "../../app/api-client";
import { Loader2, CheckCircle2, XCircle, Zap, BookOpen, ChevronDown, ChevronRight } from "lucide-react";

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

type WidgetData = {
  services: ServiceStatus[];
};

export function OAuthClientsWidget() {
  const [data, setData] = useState<WidgetData | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [expandedId, setExpandedId] = useState<string | null>(null);
  const [registering, setRegistering] = useState<string | null>(null);
  const [lastResult, setLastResult] = useState<string | null>(null);

  async function load() {
    try {
      const result = await api<WidgetData>("/api/settings/oauth-clients/widget");
      setData(result);
      setError(null);
    } catch (e) {
      setError(e instanceof ApiError ? e.message : String(e));
    }
  }

  useEffect(() => {
    load();
  }, []);

  async function registerService(serviceId: string) {
    setRegistering(serviceId);
    setLastResult(null);
    try {
      const result = await apiPost<{ client_id_preview: string; client_secret_written_to_env: boolean }>(
        `/api/oauth/${serviceId}/register`,
        {},
      );
      setLastResult(
        `${serviceId} registered (client ${result.client_id_preview}, secret ${
          result.client_secret_written_to_env ? "written to .env" : "missing"
        })`,
      );
      await load();
    } catch (e) {
      setLastResult(`Registration failed: ${e instanceof ApiError ? e.message : String(e)}`);
    } finally {
      setRegistering(null);
    }
  }

  if (error) {
    return (
      <div className="rounded-lg border border-red-200 bg-red-50 p-4">
        <p className="text-sm text-red-800">Couldn't load OAuth clients: {error}</p>
      </div>
    );
  }
  if (!data) {
    return (
      <div className="flex items-center gap-2 text-sm text-gray-500">
        <Loader2 className="h-4 w-4 animate-spin" />
        Loading OAuth clients…
      </div>
    );
  }

  return (
    <div className="rounded-lg border border-gray-200 bg-white">
      <div className="border-b px-4 py-3">
        <h3 className="text-base font-semibold text-gray-900">OAuth clients</h3>
        <p className="text-sm text-gray-500 mt-0.5">
          The butler can register itself with services that support RFC 7591, or guide you through manual setup for the rest.
        </p>
      </div>
      <ul className="divide-y">
        {data.services.map((s) => {
          const isExpanded = expandedId === s.service_id;
          const isRegistering = registering === s.service_id;
          return (
            <li key={s.service_id} className="px-4 py-3">
              <div className="flex items-center justify-between">
                <div className="flex items-center gap-2">
                  {s.client_id_configured ? (
                    <CheckCircle2 className="h-4 w-4 text-green-500" />
                  ) : (
                    <XCircle className="h-4 w-4 text-gray-300" />
                  )}
                  <span className="font-medium text-gray-900">{s.display_name}</span>
                  <span className="inline-flex items-center gap-1 rounded-full bg-gray-50 border border-gray-200 px-2 py-0.5 text-xs text-gray-600">
                    {s.registration_method === "dynamic" ? (
                      <>
                        <Zap className="h-3 w-3" />
                        auto-register
                      </>
                    ) : (
                      <>
                        <BookOpen className="h-3 w-3" />
                        manual setup
                      </>
                    )}
                  </span>
                  {s.client_id_preview && (
                    <span className="font-mono text-xs text-gray-500">
                      ({s.client_id_preview})
                    </span>
                  )}
                </div>
                <div className="flex items-center gap-2">
                  {s.registration_method === "dynamic" && !s.client_id_configured && (
                    <button
                      onClick={() => registerService(s.service_id)}
                      disabled={isRegistering}
                      className="inline-flex items-center gap-1 rounded-md bg-blue-600 px-3 py-1.5 text-sm font-medium text-white hover:bg-blue-700 disabled:opacity-50"
                    >
                      {isRegistering && <Loader2 className="h-4 w-4 animate-spin" />}
                      Register
                    </button>
                  )}
                  {s.registration_method === "manual" && s.instructions.length > 0 && (
                    <button
                      onClick={() => setExpandedId(isExpanded ? null : s.service_id)}
                      className="inline-flex items-center gap-1 rounded-md border border-gray-200 bg-white px-3 py-1.5 text-sm font-medium text-gray-700 hover:bg-gray-50"
                    >
                      {isExpanded ? <ChevronDown className="h-4 w-4" /> : <ChevronRight className="h-4 w-4" />}
                      {isExpanded ? "Hide" : "Show"} steps
                    </button>
                  )}
                </div>
              </div>
              {isExpanded && (
                <ol className="mt-3 ml-6 space-y-1 text-sm text-gray-700 list-decimal">
                  {s.instructions.map((line, i) => (
                    <li key={i} className={line === "" ? "list-none h-2" : ""}>
                      {line}
                    </li>
                  ))}
                </ol>
              )}
            </li>
          );
        })}
      </ul>
      {lastResult && (
        <p className="border-t px-4 py-2 text-sm text-gray-700">{lastResult}</p>
      )}
    </div>
  );
}
