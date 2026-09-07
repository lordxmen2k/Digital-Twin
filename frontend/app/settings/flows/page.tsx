"use client";

/**
 * /settings/flows — v4.2.0
 *
 * Lists the user's proactive flows. The butler only starts a flow
 * if you've mentioned an event, asked something we couldn't fully
 * answer, etc. Pause a flow to stop further messages.
 */

import { useEffect, useState } from "react";
import { api } from "../../api-client";
import { Loader2, Pause, Bell } from "lucide-react";

type Flow = {
  id: string;
  trigger: string;
  state: string;
  messages_sent: number;
  paused: boolean;
  created_at: string;
  finished_at: string | null;
};

const TRIGGER_LABELS: Record<string, string> = {
  user_mentioned_event: "You mentioned an event",
  user_asked_unanswered: "You asked something we couldn't fully answer",
  user_inactive_too_long: "You haven't talked in a while",
  task_awaiting_user: "A background task needs your input",
  skill_proposal_pending: "We have a skill proposal for you",
  memory_recall_needed: "From your old memories",
};

export default function FlowsSettingsPage() {
  const [flows, setFlows] = useState<Flow[]>([]);
  const [loading, setLoading] = useState(true);
  const [pausing, setPausing] = useState<string | null>(null);

  useEffect(() => {
    api<Flow[]>("/api/v42/flows")
      .then((r) => setFlows(r || []))
      .catch((e) => console.error("flows_load_failed", e))
      .finally(() => setLoading(false));
  }, []);

  const pause = async (id: string) => {
    setPausing(id);
    try {
      await api(`/api/v42/flows/${id}/pause`, { method: "POST" });
      setFlows((fs) =>
        fs.map((f) => (f.id === id ? { ...f, paused: true, state: "cancelled" } : f))
      );
    } catch (e) {
      console.error("flow_pause_failed", e);
    } finally {
      setPausing(null);
    }
  };

  if (loading) {
    return (
      <div className="p-8 flex items-center gap-2 text-gray-500">
        <Loader2 className="w-4 h-4 animate-spin" /> Loading flows…
      </div>
    );
  }

  return (
    <div className="p-8 max-w-3xl mx-auto">
      <h1 className="text-2xl font-semibold mb-2">Proactive reminders</h1>
      <p className="text-gray-600 mb-6 text-sm">
        The butler only nudges you for these reasons — never marketing.
        Max 1 message per week.
      </p>

      {flows.length === 0 ? (
        <div className="border rounded p-8 text-center text-gray-500 bg-gray-50">
          <Bell className="w-8 h-8 mx-auto mb-2 text-gray-400" />
          No active reminders right now.
        </div>
      ) : (
        <div className="border rounded divide-y">
          {flows.map((f) => {
            const isActive = !["done", "expired", "cancelled"].includes(f.state);
            return (
              <div key={f.id} className="p-4 flex items-center justify-between">
                <div>
                  <div className="font-medium">
                    {TRIGGER_LABELS[f.trigger] || f.trigger}
                  </div>
                  <div className="text-sm text-gray-500">
                    {f.state} · {f.messages_sent} messages sent
                  </div>
                </div>
                {isActive && (
                  <button
                    onClick={() => pause(f.id)}
                    disabled={pausing === f.id}
                    className="px-3 py-1 text-sm border rounded hover:bg-gray-50 flex items-center gap-1"
                  >
                    {pausing === f.id ? (
                      <Loader2 className="w-3 h-3 animate-spin" />
                    ) : (
                      <Pause className="w-3 h-3" />
                    )}
                    Pause
                  </button>
                )}
              </div>
            );
          })}
        </div>
      )}
    </div>
  );
}
