"use client";

/**
 * /settings/credentials — v4.7.0
 *
 * The butler's vault: where the user connects services like
 * Spotify, Strava, Notion, Todoist, and Pocket. The user pastes
 * a personal key, the butler encrypts it at rest, and only the
 * skill runner can ever decrypt it (to make outbound API calls
 * on the user's behalf).
 *
 * Tone: a real butler hands you a key, not a SaaS settings panel.
 * - "Spotify connection" not "API key"
 * - "Disconnect" not "Revoke"
 * - "Add your Spotify key" not "Add your token"
 * - The butler never says "credential" / "secret" / "API key"
 *   in any user-facing copy.
 *
 * Security:
 * - The token is encrypted with a per-user Fernet key on save
 * - The token is never returned by any endpoint (including the
 *   one that created it)
 * - There is no "view my key" path. If the user lost the key,
 *   they paste a new one.
 */

import { useEffect, useState } from "react";
import { api, apiDelete, ApiError } from "../../api-client";
import { BackupWidget } from "../../../components/settings/BackupWidget";
import { CacheWidget } from "../../../components/settings/CacheWidget";
import { CredentialAgeWidget } from "../../../components/settings/CredentialAgeWidget";
import { CredentialExportWidget } from "../../../components/settings/CredentialExportWidget";
import { ExpiryPolicyWidget } from "../../../components/settings/ExpiryPolicyWidget";
import { OAuthClientsWidget } from "../../../components/settings/OAuthClientsWidget";
import { RefreshLogWidget } from "../../../components/settings/RefreshLogWidget";
import { RetentionWidget } from "../../../components/settings/RetentionWidget";
import { SchedulerAndVaultWidget } from "../../../components/settings/SchedulerAndVaultWidget";
import {
  Loader2,
  Key,
  Plus,
  Trash2,
  CheckCircle2,
  XCircle,
  AlertCircle,
  Info,
  LinkIcon,
} from "lucide-react";

type Integration = {
  service_id: string;
  display_name: string;
  key_format_hint: string;
  scope_description: string;
  max_calls_per_invocation: number;
};

type Connection = {
  id: string;
  service_id: string;
  label: string | null;
  created_at: string;
  last_used_at: string | null;
};

export default function CredentialsPage() {
  const [available, setAvailable] = useState<Integration[]>([]);
  const [active, setActive] = useState<Connection[]>([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [adding, setAdding] = useState<string | null>(null); // service_id being added
  const [revoking, setRevoking] = useState<string | null>(null); // credential_id being revoked

  const refresh = async () => {
    setLoading(true);
    setError(null);
    try {
      const [a, c] = await Promise.all([
        api.get<Integration[]>("/api/integrations/available"),
        api.get<Connection[]>("/api/credentials"),
      ]);
      setAvailable(a);
      setActive(c);
    } catch (e) {
      if (e instanceof ApiError) {
        setError(e.message);
      } else {
        setError("Couldn't load your connections.");
      }
    } finally {
      setLoading(false);
    }
  };

  useEffect(() => {
    refresh();
  }, []);

  const handleAdd = async (service_id: string, token: string, label: string | null) => {
    try {
      await api("/api/credentials", {
        method: "POST",
        body: JSON.stringify({
          service_id,
          token,
          label: label || null,
        }),
      });
      setAdding(null);
      await refresh();
    } catch (e) {
      if (e instanceof ApiError) {
        setError(e.message);
      } else {
        setError("Couldn't save that connection.");
      }
    }
  };

  const handleRevoke = async (credential_id: string) => {
    if (!confirm("Disconnect this service? The butler will stop using it.")) {
      return;
    }
    setRevoking(credential_id);
    try {
      await apiDelete(`/api/credentials/${credential_id}`);
      await refresh();
    } catch (e) {
      if (e instanceof ApiError) {
        setError(e.message);
      } else {
        setError("Couldn't disconnect that service.");
      }
    } finally {
      setRevoking(null);
    }
  };

  if (loading) {
    return (
      <div className="flex items-center gap-2 p-6 text-gray-500">
        <Loader2 className="w-4 h-4 animate-spin" />
        Loading your connections...
      </div>
    );
  }

  // Build a map of service_id -> connection for quick lookup
  const activeByService = new Map<string, Connection>();
  for (const c of active) {
    activeByService.set(c.service_id, c);
  }

  return (
    <div className="max-w-3xl mx-auto p-6 space-y-6">
      <div>
        <h1 className="text-2xl font-semibold text-gray-900 flex items-center gap-2">
          <Key className="w-6 h-6" />
          Your connections
        </h1>
        <p className="text-gray-600 mt-1">
          Connect a service and the butler can help with things like
          music, fitness, notes, and tasks — using your data, on your
          behalf. The butler will only ever read (never post, share,
          or change anything).
        </p>
      </div>

      {error && (
        <div className="bg-red-50 border border-red-200 text-red-800 rounded-md p-3 flex items-start gap-2">
          <AlertCircle className="w-4 h-4 mt-0.5" />
          <div>{error}</div>
        </div>
      )}

      <div className="bg-blue-50 border border-blue-200 text-blue-900 rounded-md p-3 flex items-start gap-2 text-sm">
        <Info className="w-4 h-4 mt-0.5" />
        <div>
          <strong>How this works:</strong> you paste your personal key
          (from the service's website), the butler encrypts it on
          your machine, and only the skill runner can ever decrypt it
          to make a read-only API call. The butler never sees your
          key again after you save it — if you lose it, paste a new
          one.
        </div>
      </div>

      {active.length === 0 && available.length > 0 && (
        <div className="text-center text-gray-500 py-8">
          No connections yet. The butler can help with things like
          music, fitness, and notes if you connect a service below.
        </div>
      )}

      <div className="space-y-3">
        {available.map((service) => {
          const isActive = activeByService.has(service.service_id);
          return (
            <div
              key={service.service_id}
              className="border border-gray-200 rounded-lg p-4 bg-white"
            >
              <div className="flex items-start justify-between gap-4">
                <div className="flex-1">
                  <div className="flex items-center gap-2">
                    <h2 className="font-semibold text-gray-900">
                      {service.display_name}
                    </h2>
                    {isActive ? (
                      <span className="text-xs bg-green-100 text-green-800 px-2 py-0.5 rounded-full flex items-center gap-1">
                        <CheckCircle2 className="w-3 h-3" />
                        Connected
                      </span>
                    ) : (
                      <span className="text-xs bg-gray-100 text-gray-600 px-2 py-0.5 rounded-full flex items-center gap-1">
                        <XCircle className="w-3 h-3" />
                        Not connected
                      </span>
                    )}
                  </div>
                  <p className="text-sm text-gray-600 mt-1">
                    {service.scope_description}
                  </p>
                  {isActive && (
                    <p className="text-xs text-gray-500 mt-2">
                      Connected {new Date(activeByService.get(service.service_id)!.created_at).toLocaleDateString()}
                      {activeByService.get(service.service_id)!.label && (
                        <> · {activeByService.get(service.service_id)!.label}</>
                      )}
                    </p>
                  )}
                </div>
                <div className="flex-shrink-0">
                  {isActive ? (
                    <button
                      onClick={() =>
                        handleRevoke(activeByService.get(service.service_id)!.id)
                      }
                      disabled={revoking === activeByService.get(service.service_id)!.id}
                      className="text-sm text-red-600 hover:text-red-800 px-3 py-1.5 border border-red-200 rounded-md hover:bg-red-50 disabled:opacity-50"
                    >
                      {revoking === activeByService.get(service.service_id)!.id ? (
                        <Loader2 className="w-3 h-3 animate-spin inline" />
                      ) : (
                        "Disconnect"
                      )}
                    </button>
                  ) : (
                    <button
                      onClick={() => setAdding(service.service_id)}
                      className="text-sm text-white bg-blue-600 hover:bg-blue-700 px-3 py-1.5 rounded-md flex items-center gap-1"
                    >
                      <Plus className="w-3 h-3" />
                      Add
                    </button>
                  )}
                </div>
              </div>
            </div>
          );
        })}
      </div>

      {adding && (
        <AddConnectionModal
          service={available.find((s) => s.service_id === adding)!}
          onClose={() => setAdding(null)}
          onSave={(token, label) => handleAdd(adding, token, label)}
        />
      )}

      {/* v5.5.0: Data management section — backup, cache,
          OAuth clients, retention widgets. */}
      <div className="border-t border-gray-200 pt-6 mt-6 space-y-4">
        <h2 className="text-lg font-semibold text-gray-900">Data management</h2>
        <p className="text-sm text-gray-500 -mt-2">
          Backups, cache, OAuth client registration, and retention
          policy. v5.5.0+ — the butler now ships React widgets
          for each of these so you can manage them without
          dropping to the CLI.
        </p>
        <BackupWidget />
        <OAuthClientsWidget />
        <CredentialAgeWidget />
        <RefreshLogWidget />
        <SchedulerAndVaultWidget />
        <ExpiryPolicyWidget />
        <CredentialExportWidget />
        <CacheWidget />
        <RetentionWidget />
      </div>
    </div>
  );
}

function AddConnectionModal({
  service,
  onClose,
  onSave,
}: {
  service: Integration;
  onClose: () => void;
  onSave: (token: string, label: string | null) => void;
}) {
  const [token, setToken] = useState("");
  const [label, setLabel] = useState("");
  const [saving, setSaving] = useState(false);

  const handleSave = async () => {
    if (!token.trim()) return;
    setSaving(true);
    try {
      await onSave(token.trim(), label.trim() || null);
    } finally {
      setSaving(false);
    }
  };

  return (
    <div className="fixed inset-0 bg-black/40 flex items-center justify-center z-50 p-4">
      <div className="bg-white rounded-lg max-w-md w-full p-6 space-y-4">
        <div>
          <h2 className="text-lg font-semibold text-gray-900 flex items-center gap-2">
            <LinkIcon className="w-5 h-5" />
            Connect {service.display_name}
          </h2>
          <p className="text-sm text-gray-600 mt-1">
            Paste your personal {service.display_name} key.
          </p>
        </div>

        <div className="bg-gray-50 border border-gray-200 rounded-md p-3 text-xs text-gray-700">
          <strong>Where to find it:</strong> {service.key_format_hint}
        </div>

        <div className="bg-amber-50 border border-amber-200 rounded-md p-3 text-xs text-amber-900">
          <strong>Heads up:</strong> after you save, the butler will
          not show this key to you again. If you lose it, paste a
          new one. The butler encrypts the key on your machine and
          only uses it to read your data — never to post, share, or
          change anything.
        </div>

        <div>
          <label className="block text-sm font-medium text-gray-700 mb-1">
            Your {service.display_name} key
          </label>
          <input
            type="password"
            value={token}
            onChange={(e) => setToken(e.target.value)}
            placeholder="Paste here"
            className="w-full px-3 py-2 border border-gray-300 rounded-md font-mono text-sm"
            autoFocus
          />
        </div>

        <div>
          <label className="block text-sm font-medium text-gray-700 mb-1">
            Label (optional)
          </label>
          <input
            type="text"
            value={label}
            onChange={(e) => setLabel(e.target.value)}
            placeholder={`e.g. "My ${service.display_name}"`}
            className="w-full px-3 py-2 border border-gray-300 rounded-md text-sm"
          />
        </div>

        <div className="flex gap-2 justify-end pt-2">
          <button
            onClick={onClose}
            disabled={saving}
            className="px-3 py-1.5 text-sm text-gray-700 hover:text-gray-900 disabled:opacity-50"
          >
            Cancel
          </button>
          <button
            onClick={handleSave}
            disabled={!token.trim() || saving}
            className="px-3 py-1.5 text-sm text-white bg-blue-600 hover:bg-blue-700 rounded-md disabled:opacity-50 flex items-center gap-1"
          >
            {saving ? (
              <Loader2 className="w-3 h-3 animate-spin" />
            ) : (
              "Save"
            )}
          </button>
        </div>
      </div>
    </div>
  );
}
