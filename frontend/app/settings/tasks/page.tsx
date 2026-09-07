"use client";

/**
 * /settings/tasks — v4.2.0
 *
 * Lists the user's background tasks (max 1 active per user) and
 * lets them cancel any non-terminal task. Read-only for terminal
 * states (done, failed, cancelled, expired).
 */

import { useEffect, useState } from "react";
import { api } from "../../api-client";
import { Loader2, X, CheckCircle2, AlertCircle, Clock } from "lucide-react";

type Task = {
  id: string;
  skill_id: string;
  state: string;
  error: string | null;
  cost_usd: number;
  duration_ms: number;
  created_at: string;
  finished_at: string | null;
};

export default function TasksSettingsPage() {
  const [tasks, setTasks] = useState<Task[]>([]);
  const [loading, setLoading] = useState(true);
  const [cancelling, setCancelling] = useState<string | null>(null);

  useEffect(() => {
    api<Task[]>("/api/v42/tasks")
      .then((r) => setTasks(r || []))
      .catch((e) => console.error("tasks_load_failed", e))
      .finally(() => setLoading(false));
  }, []);

  const cancel = async (id: string) => {
    setCancelling(id);
    try {
      await api(`/api/v42/tasks/${id}/cancel`, { method: "POST" });
      setTasks((ts) =>
        ts.map((t) =>
          t.id === id ? { ...t, state: "cancelled", finished_at: new Date().toISOString() } : t
        )
      );
    } catch (e) {
      console.error("task_cancel_failed", e);
    } finally {
      setCancelling(null);
    }
  };

  if (loading) {
    return (
      <div className="p-8 flex items-center gap-2 text-gray-500">
        <Loader2 className="w-4 h-4 animate-spin" /> Loading tasks…
      </div>
    );
  }

  return (
    <div className="p-8 max-w-3xl mx-auto">
      <h1 className="text-2xl font-semibold mb-2">Background tasks</h1>
      <p className="text-gray-600 mb-6 text-sm">
        The butler can run long jobs in the background. Max 1 active at a time.
        Tasks auto-expire after 14 days.
      </p>

      {tasks.length === 0 ? (
        <div className="border rounded p-8 text-center text-gray-500 bg-gray-50">
          <Clock className="w-8 h-8 mx-auto mb-2 text-gray-400" />
          No background tasks yet. Try asking "help me plan a trip to Japan."
        </div>
      ) : (
        <div className="border rounded divide-y">
          {tasks.map((t) => {
            const isActive = ["pending", "running", "awaiting_user"].includes(t.state);
            const stateIcon = {
              running: "🏃", awaiting_user: "❓", pending: "⏳",
              done: "✅", failed: "❌", cancelled: "🚫", expired: "⏱️",
            }[t.state] || "❔";
            return (
              <div key={t.id} className="p-4 flex items-center justify-between">
                <div>
                  <div className="font-medium">
                    {stateIcon} <code className="text-sm">{t.skill_id}</code>
                  </div>
                  <div className="text-sm text-gray-500">
                    {t.state} · ${t.cost_usd.toFixed(4)} · {t.duration_ms}ms
                  </div>
                  {t.error && (
                    <div className="text-sm text-red-600 mt-1">
                      <AlertCircle className="w-3 h-3 inline mr-1" />
                      {t.error}
                    </div>
                  )}
                </div>
                {isActive && (
                  <button
                    onClick={() => cancel(t.id)}
                    disabled={cancelling === t.id}
                    className="px-3 py-1 text-sm border rounded hover:bg-red-50 hover:border-red-300 flex items-center gap-1"
                  >
                    {cancelling === t.id ? (
                      <Loader2 className="w-3 h-3 animate-spin" />
                    ) : (
                      <X className="w-3 h-3" />
                    )}
                    Cancel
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
