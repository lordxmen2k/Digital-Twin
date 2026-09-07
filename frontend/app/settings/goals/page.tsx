"use client";

/**
 * /settings/goals — v4.2.0
 *
 * Manage your active life goals. The butler uses these as context
 * for the morning brief, event-outfit skill, and the goals-aware
 * ProactiveFlow. The butler does NOT snitch on your goals to
 * anyone.
 */

import { useEffect, useState } from "react";
import { api } from "../../api-client";
import { Loader2, Plus, Target } from "lucide-react";

type Goal = {
  id: string;
  title: string;
  description: string | null;
  why_matters: string | null;
  state: string;
  created_at: string;
};

export default function GoalsSettingsPage() {
  const [goals, setGoals] = useState<Goal[]>([]);
  const [loading, setLoading] = useState(true);
  const [newTitle, setNewTitle] = useState("");
  const [adding, setAdding] = useState(false);

  const load = () => {
    api<Goal[]>("/api/v42/goals")
      .then((r) => setGoals(r || []))
      .catch((e) => console.error("goals_load_failed", e))
      .finally(() => setLoading(false));
  };

  useEffect(() => { load(); }, []);

  const add = async () => {
    if (!newTitle.trim()) return;
    setAdding(true);
    try {
      await api("/api/v42/goals", {
        method: "POST",
        body: JSON.stringify({ title: newTitle.trim() }),
      });
      setNewTitle("");
      load();
    } catch (e) {
      console.error("goal_add_failed", e);
    } finally {
      setAdding(false);
    }
  };

  if (loading) {
    return (
      <div className="p-8 flex items-center gap-2 text-gray-500">
        <Loader2 className="w-4 h-4 animate-spin" /> Loading goals…
      </div>
    );
  }

  return (
    <div className="p-8 max-w-3xl mx-auto">
      <h1 className="text-2xl font-semibold mb-2">Life goals</h1>
      <p className="text-gray-600 mb-6 text-sm">
        The butler uses your active goals as context for the morning
        brief, outfit picks, and reminders. They're private.
      </p>

      <div className="border rounded p-4 mb-6 flex gap-2">
        <input
          type="text"
          value={newTitle}
          onChange={(e) => setNewTitle(e.target.value)}
          onKeyDown={(e) => e.key === "Enter" && add()}
          placeholder="e.g. Run a 5k this year"
          className="flex-1 border rounded px-3 py-2 text-sm"
          maxLength={200}
        />
        <button
          onClick={add}
          disabled={adding || !newTitle.trim()}
          className="px-4 py-2 bg-blue-600 text-white rounded text-sm flex items-center gap-1 disabled:opacity-50"
        >
          {adding ? <Loader2 className="w-4 h-4 animate-spin" /> : <Plus className="w-4 h-4" />}
          Add
        </button>
      </div>

      {goals.length === 0 ? (
        <div className="border rounded p-8 text-center text-gray-500 bg-gray-50">
          <Target className="w-8 h-8 mx-auto mb-2 text-gray-400" />
          No goals yet. The butler will track anything you mention.
        </div>
      ) : (
        <div className="border rounded divide-y">
          {goals.map((g) => (
            <div key={g.id} className="p-4">
              <div className="font-medium">{g.title}</div>
              {g.description && (
                <div className="text-sm text-gray-600 mt-1">{g.description}</div>
              )}
              {g.why_matters && (
                <div className="text-sm text-gray-500 italic mt-1">
                  Why it matters: {g.why_matters}
                </div>
              )}
            </div>
          ))}
        </div>
      )}
    </div>
  );
}
