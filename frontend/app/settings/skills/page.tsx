"use client";

/**
 * /settings/skills — v4.1.0
 *
 * Lists all installed skills (read from the skills DB table joined
 * with user_skill_preferences for per-user enable state), and lets
 * the user enable/disable each one, view the SKILL.md, and see the
 * last 10 invocations (cost, duration, refused status).
 *
 * In v4.1.0 the skills package is empty, so this page shows the
 * "no skills installed yet" empty state. Skills ship in v4.3.0+;
 * the page is built now so the UX is right when skills arrive.
 */

import { useEffect, useState } from "react";
import { api } from "../../api-client";
import {
  Loader2,
  Power,
  PowerOff,
  FileText,
  History,
  AlertCircle,
  Sparkles,
  Info,
} from "lucide-react";

type Skill = {
  id: string;
  version: string;
  name: string;
  description: string;
  category: string;
  sensitive_domain: string | null;
  enabled: boolean;
  requires_user_context: string[];
  cost_estimate: { min_usd?: number; typical_usd?: number; max_usd?: number };
};

type SkillInvocation = {
  id: string;
  skill_id: string;
  skill_version: string;
  cost_usd: number;
  duration_ms: number;
  refused: boolean;
  refusal_id: string | null;
  emotional_congruence: string | null;
  created_at: string;
};

const SENSITIVE_DOMAINS_WITH_DISCLAIMER = new Set([
  "money", "legal", "medical", "investment",
]);

export default function SkillsPage() {
  const [skills, setSkills] = useState<Skill[]>([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [viewingSkill, setViewingSkill] = useState<Skill | null>(null);
  const [skillMdContent, setSkillMdContent] = useState<string | null>(null);
  const [historySkillId, setHistorySkillId] = useState<string | null>(null);
  const [invocations, setInvocations] = useState<SkillInvocation[]>([]);

  async function load() {
    setLoading(true);
    setError(null);
    try {
      const data = await api<{ skills: Skill[] }>("/api/skills");
      setSkills(data.skills);
    } catch (e: any) {
      setError(e?.message || "Failed to load skills");
    } finally {
      setLoading(false);
    }
  }

  async function loadHistory(skillId: string) {
    setHistorySkillId(skillId);
    try {
      const data = await api<{ invocations: SkillInvocation[] }>(
        `/api/skills/${encodeURIComponent(skillId)}/invocations?limit=10`
      );
      setInvocations(data.invocations);
    } catch (e: any) {
      setError(e?.message || "Failed to load history");
    }
  }

  useEffect(() => {
    load();
  }, []);

  async function toggleSkill(skill: Skill) {
    const newEnabled = !skill.enabled;
    // Optimistic update
    setSkills((prev) =>
      prev.map((s) => (s.id === skill.id ? { ...s, enabled: newEnabled } : s))
    );
    try {
      await api(`/api/skills/${encodeURIComponent(skill.id)}/enabled`, {
        method: "PUT",
        body: { enabled: newEnabled },
      });
    } catch (e: any) {
      // Revert
      setSkills((prev) =>
        prev.map((s) => (s.id === skill.id ? { ...s, enabled: skill.enabled } : s))
      );
      setError(e?.message || "Failed to toggle skill");
    }
  }

  async function viewSkillMd(skill: Skill) {
    setViewingSkill(skill);
    setSkillMdContent(null);
    try {
      const data = await api<{ content: string }>(
        `/api/skills/${encodeURIComponent(skill.id)}/md`
      );
      setSkillMdContent(data.content);
    } catch (e: any) {
      setSkillMdContent(`Error: ${e?.message}`);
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
    <div className="max-w-3xl mx-auto p-6 space-y-6">
      <header>
        <h1 className="text-2xl font-bold flex items-center gap-2">
          <Sparkles size={24} /> Skills
        </h1>
        <p className="text-gray-600 mt-1">
          Skills are reusable instructions your butler follows for specific
          tasks (recipes from fridge photos, stock research, logo design, etc.).
          They ship disabled by default. Enable a skill to let your butler
          use it.
        </p>
      </header>

      {error && (
        <div className="bg-red-50 border border-red-200 text-red-800 p-3 rounded flex items-start gap-2">
          <AlertCircle size={20} className="mt-0.5 flex-shrink-0" />
          <span>{error}</span>
        </div>
      )}

      {skills.length === 0 ? (
        <div className="border border-dashed border-gray-300 rounded p-8 text-center text-gray-500">
          <Info size={32} className="mx-auto mb-2" />
          <p className="font-medium">No skills installed yet</p>
          <p className="text-sm mt-1">
            Skills will appear here as they're added in future versions.
            The first skill (fridge-recipe) ships in v4.3.0.
          </p>
        </div>
      ) : (
        <div className="space-y-3">
          {skills.map((skill) => (
            <div
              key={skill.id}
              className="border rounded p-4 flex items-start gap-4"
            >
              <div className="flex-1 min-w-0">
                <div className="flex items-center gap-2 flex-wrap">
                  <h3 className="font-semibold">{skill.name}</h3>
                  <span className="text-xs text-gray-500">
                    v{skill.version}
                  </span>
                  <span className="text-xs px-2 py-0.5 bg-gray-100 rounded">
                    {skill.category}
                  </span>
                  {SENSITIVE_DOMAINS_WITH_DISCLAIMER.has(
                    skill.sensitive_domain || ""
                  ) && (
                    <span
                      className="text-xs px-2 py-0.5 bg-amber-100 text-amber-800 rounded"
                      title="This skill adds a 'not X advice' disclaimer to every response"
                    >
                      {skill.sensitive_domain} disclaimer
                    </span>
                  )}
                  {skill.requires_user_context.length > 0 && (
                    <span
                      className="text-xs px-2 py-0.5 bg-yellow-100 text-yellow-800 rounded"
                      title="This skill needs additional setup before it can run"
                    >
                      needs: {skill.requires_user_context.join(", ")}
                    </span>
                  )}
                </div>
                <p className="text-sm text-gray-700 mt-1">
                  {skill.description}
                </p>
                {skill.cost_estimate.max_usd !== undefined && (
                  <p className="text-xs text-gray-500 mt-1">
                    Max cost per run: $
                    {skill.cost_estimate.max_usd.toFixed(3)}
                    {skill.cost_estimate.typical_usd !== undefined && (
                      <> (typical: ${skill.cost_estimate.typical_usd.toFixed(3)})</>
                    )}
                  </p>
                )}
              </div>
              <div className="flex flex-col gap-2 items-end flex-shrink-0">
                <button
                  onClick={() => toggleSkill(skill)}
                  className={`flex items-center gap-1 px-3 py-1 rounded text-sm ${
                    skill.enabled
                      ? "bg-green-100 text-green-800 hover:bg-green-200"
                      : "bg-gray-100 text-gray-600 hover:bg-gray-200"
                  }`}
                  title={skill.enabled ? "Disable" : "Enable"}
                >
                  {skill.enabled ? (
                    <>
                      <Power size={14} /> Enabled
                    </>
                  ) : (
                    <>
                      <PowerOff size={14} /> Disabled
                    </>
                  )}
                </button>
                <button
                  onClick={() => viewSkillMd(skill)}
                  className="flex items-center gap-1 text-xs text-blue-600 hover:underline"
                >
                  <FileText size={12} /> View SKILL.md
                </button>
                <button
                  onClick={() => loadHistory(skill.id)}
                  className="flex items-center gap-1 text-xs text-blue-600 hover:underline"
                >
                  <History size={12} /> History
                </button>
              </div>
            </div>
          ))}
        </div>
      )}

      {viewingSkill && (
        <div className="fixed inset-0 bg-black/50 flex items-center justify-center p-4 z-50">
          <div className="bg-white rounded max-w-3xl w-full max-h-[80vh] flex flex-col">
            <div className="p-4 border-b flex items-center justify-between">
              <h2 className="font-semibold">
                SKILL.md: {viewingSkill.name}
              </h2>
              <button
                onClick={() => setViewingSkill(null)}
                className="text-sm text-gray-500 hover:text-gray-800"
              >
                Close
              </button>
            </div>
            <pre className="p-4 overflow-auto text-xs font-mono whitespace-pre-wrap flex-1">
              {skillMdContent ?? "Loading..."}
            </pre>
          </div>
        </div>
      )}

      {historySkillId && (
        <div className="fixed inset-0 bg-black/50 flex items-center justify-center p-4 z-50">
          <div className="bg-white rounded max-w-3xl w-full max-h-[80vh] flex flex-col">
            <div className="p-4 border-b flex items-center justify-between">
              <h2 className="font-semibold">
                Last 10 invocations: {historySkillId}
              </h2>
              <button
                onClick={() => setHistorySkillId(null)}
                className="text-sm text-gray-500 hover:text-gray-800"
              >
                Close
              </button>
            </div>
            <div className="p-4 overflow-auto flex-1">
              {invocations.length === 0 ? (
                <p className="text-gray-500 text-sm">No invocations yet.</p>
              ) : (
                <table className="w-full text-xs">
                  <thead>
                    <tr className="text-left">
                      <th className="p-1">When</th>
                      <th className="p-1">v</th>
                      <th className="p-1">Cost</th>
                      <th className="p-1">Duration</th>
                      <th className="p-1">Status</th>
                    </tr>
                  </thead>
                  <tbody>
                    {invocations.map((inv) => (
                      <tr key={inv.id} className="border-t">
                        <td className="p-1">
                          {new Date(inv.created_at).toLocaleString()}
                        </td>
                        <td className="p-1">{inv.skill_version}</td>
                        <td className="p-1">${inv.cost_usd.toFixed(4)}</td>
                        <td className="p-1">{inv.duration_ms}ms</td>
                        <td className="p-1">
                          {inv.refused ? (
                            <span className="text-red-600">
                              refused: {inv.refusal_id}
                            </span>
                          ) : (
                            <span className="text-green-600">ok</span>
                          )}
                        </td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              )}
            </div>
          </div>
        </div>
      )}
    </div>
  );
}
