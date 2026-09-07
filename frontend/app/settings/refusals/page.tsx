"use client";

/**
 * /settings/refusals — v4.1.0
 *
 * Shows the 19 refusals (v3.6.0's 10 + v4.1.0's 9) and the recent
 * refusal events (the last 20) from the audit log. The user can
 * also override the emotional-congruence tone mode (default: matched,
 * alternate: neutral).
 *
 * Refusals are NOT a feature; they're the project's ethical guard.
 * The user reads them here to understand what the butler will never
 * do. The user does NOT toggle individual refusals on/off — they
 * are absolute. The only override is `twin_tone_mode`.
 */

import { useEffect, useState } from "react";
import { api } from "../../api-client";
import {
  Loader2,
  Shield,
  AlertCircle,
  CheckCircle2,
  XCircle,
  History,
} from "lucide-react";

type Refusal = {
  id: string;
  title: string;
  description: string;
  category: string;
  severity: string;
  ethics_section: string;
  is_v4_1: boolean;
};

type RefusalEvent = {
  id: string;
  refusal_id: string;
  context: string;
  created_at: string;
};

const SEVERITY_BADGE: Record<string, string> = {
  blocker: "bg-red-100 text-red-800",
  warning: "bg-yellow-100 text-yellow-800",
  info: "bg-blue-100 text-blue-800",
};

export default function RefusalsPage() {
  const [refusals, setRefusals] = useState<Refusal[]>([]);
  const [events, setEvents] = useState<RefusalEvent[]>([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [twinToneMode, setTwinToneMode] = useState<"congruent" | "neutral">(
    "congruent"
  );

  async function load() {
    setLoading(true);
    setError(null);
    try {
      const data = await api<{
        refusals: Refusal[];
        events: RefusalEvent[];
        twin_tone_mode: "congruent" | "neutral";
      }>("/api/refusals");
      setRefusals(data.refusals);
      setEvents(data.events);
      setTwinToneMode(data.twin_tone_mode);
    } catch (e: any) {
      setError(e?.message || "Failed to load refusal data");
    } finally {
      setLoading(false);
    }
  }

  useEffect(() => {
    load();
  }, []);

  async function updateToneMode(newMode: "congruent" | "neutral") {
    setTwinToneMode(newMode);
    try {
      await api("/api/refusals/tone-mode", {
        method: "PUT",
        body: { mode: newMode },
      });
    } catch (e: any) {
      setError(e?.message || "Failed to update tone mode");
      // Revert
      setTwinToneMode(newMode === "neutral" ? "congruent" : "neutral");
    }
  }

  if (loading) {
    return (
      <div className="flex items-center justify-center py-12">
        <Loader2 className="animate-spin" size={32} />
      </div>
    );
  }

  return (
    <div className="max-w-4xl mx-auto p-6 space-y-6">
      <header>
        <h1 className="text-2xl font-bold flex items-center gap-2">
          <Shield size={24} /> Refusals
        </h1>
        <p className="text-gray-600 mt-1">
          The {refusals.length} ethical lines your butler will never cross.
          Refusals are not toggles; they are absolute. You can read them
          here to understand what the butler will not do for you, no
          matter how the request is phrased.
        </p>
      </header>

      {error && (
        <div className="bg-red-50 border border-red-200 text-red-800 p-3 rounded flex items-start gap-2">
          <AlertCircle size={20} className="mt-0.5 flex-shrink-0" />
          <span>{error}</span>
        </div>
      )}

      <section className="border rounded p-4 space-y-2">
        <h2 className="font-semibold">Twin tone mode</h2>
        <p className="text-sm text-gray-700">
          The butler normally matches your emotional register (v4.1.0
          emotional-congruence check). If you'd prefer a flatter, more
          transactional tone, switch to neutral.
        </p>
        <div className="flex gap-2">
          <button
            onClick={() => updateToneMode("congruent")}
            className={`px-3 py-1 rounded text-sm ${
              twinToneMode === "congruent"
                ? "bg-blue-600 text-white"
                : "bg-gray-100 text-gray-700"
            }`}
          >
            Congruent (default)
          </button>
          <button
            onClick={() => updateToneMode("neutral")}
            className={`px-3 py-1 rounded text-sm ${
              twinToneMode === "neutral"
                ? "bg-blue-600 text-white"
                : "bg-gray-100 text-gray-700"
            }`}
          >
            Neutral
          </button>
        </div>
      </section>

      <section>
        <h2 className="text-lg font-semibold mb-2">
          The {refusals.length} refusals
        </h2>
        <div className="space-y-2">
          {refusals.map((r) => (
            <details key={r.id} className="border rounded">
              <summary className="p-3 cursor-pointer flex items-center gap-2 flex-wrap">
                <XCircle
                  size={16}
                  className="text-red-500 flex-shrink-0"
                />
                <span className="font-medium flex-1">{r.title}</span>
                <span
                  className={`text-xs px-2 py-0.5 rounded ${
                    SEVERITY_BADGE[r.severity] || SEVERITY_BADGE.info
                  }`}
                >
                  {r.severity}
                </span>
                <span className="text-xs text-gray-500">
                  ETHICS.md §{r.ethics_section}
                </span>
                {r.is_v4_1 && (
                  <span className="text-xs px-2 py-0.5 bg-purple-100 text-purple-800 rounded">
                    v4.1.0
                  </span>
                )}
              </summary>
              <div className="px-3 pb-3 text-sm text-gray-700">
                <p>
                  <code className="text-xs bg-gray-100 px-1 py-0.5 rounded">
                    {r.id}
                  </code>
                </p>
                <p className="mt-2">{r.description}</p>
              </div>
            </details>
          ))}
        </div>
      </section>

      <section>
        <h2 className="text-lg font-semibold mb-2 flex items-center gap-2">
          <History size={18} /> Recent refusal events
        </h2>
        {events.length === 0 ? (
          <p className="text-sm text-gray-500">
            No refusal events in the audit log. (Refusal events are
            recorded whenever a refusal library entry fires.)
          </p>
        ) : (
          <table className="w-full text-sm">
            <thead>
              <tr className="text-left border-b">
                <th className="py-1">When</th>
                <th className="py-1">Refusal</th>
                <th className="py-1">Context</th>
              </tr>
            </thead>
            <tbody>
              {events.map((e) => (
                <tr key={e.id} className="border-b">
                  <td className="py-1">
                    {new Date(e.created_at).toLocaleString()}
                  </td>
                  <td className="py-1">
                    <code className="text-xs">{e.refusal_id}</code>
                  </td>
                  <td className="py-1 text-gray-600">{e.context}</td>
                </tr>
              ))}
            </tbody>
          </table>
        )}
      </section>
    </div>
  );
}
