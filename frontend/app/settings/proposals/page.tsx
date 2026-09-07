"use client";

/**
 * /settings/proposals — v4.2.0
 *
 * Review skill proposals the butler has suggested. A proposal
 * appears when you've asked the same thing 3+ times in 30 days,
 * or after enough negative feedback on an existing skill.
 *
 * Max 3 proposals per month. Always show the diff before accepting.
 */

import { useEffect, useState } from "react";
import { api } from "../../api-client";
import { Loader2, Check, X, Lightbulb } from "lucide-react";

type Proposal = {
  id: string;
  rationale: string;
  evidence_count: number;
  target_skill_id: string | null;
  diff_text: string | null;
  state: string;
  created_at: string;
};

export default function ProposalsSettingsPage() {
  const [proposals, setProposals] = useState<Proposal[]>([]);
  const [loading, setLoading] = useState(true);
  const [acting, setActing] = useState<string | null>(null);

  const load = () => {
    api<Proposal[]>("/api/v42/proposals")
      .then((r) => setProposals(r || []))
      .catch((e) => console.error("proposals_load_failed", e))
      .finally(() => setLoading(false));
  };

  useEffect(() => { load(); }, []);

  const act = async (id: string, action: "accept" | "reject") => {
    setActing(id);
    try {
      await api(`/api/v42/proposals/${id}/${action}`, { method: "POST" });
      load();
    } catch (e) {
      console.error(`proposal_${action}_failed`, e);
    } finally {
      setActing(null);
    }
  };

  if (loading) {
    return (
      <div className="p-8 flex items-center gap-2 text-gray-500">
        <Loader2 className="w-4 h-4 animate-spin" /> Loading proposals…
      </div>
    );
  }

  return (
    <div className="p-8 max-w-3xl mx-auto">
      <h1 className="text-2xl font-semibold mb-2">Skill proposals</h1>
      <p className="text-gray-600 mb-6 text-sm">
        The butler quietly notices when you ask the same thing 3+ times
        in 30 days and proposes a skill. You decide. Max 3 per month.
      </p>

      {proposals.length === 0 ? (
        <div className="border rounded p-8 text-center text-gray-500 bg-gray-50">
          <Lightbulb className="w-8 h-8 mx-auto mb-2 text-gray-400" />
          No pending proposals. The butler is watching and waiting.
        </div>
      ) : (
        <div className="space-y-4">
          {proposals.map((p) => (
            <div key={p.id} className="border rounded p-4">
              <div className="font-medium mb-1">{p.rationale}</div>
              <div className="text-sm text-gray-500 mb-2">
                Based on {p.evidence_count} similar request{p.evidence_count !== 1 ? "s" : ""}.
                {p.target_skill_id && (
                  <> Updating <code className="text-xs">{p.target_skill_id}</code>.</>
                )}
              </div>
              {p.diff_text && (
                <pre className="text-xs bg-gray-50 p-2 rounded overflow-auto max-h-48 mb-2">
                  {p.diff_text}
                </pre>
              )}
              <div className="flex gap-2">
                <button
                  onClick={() => act(p.id, "accept")}
                  disabled={acting === p.id}
                  className="px-3 py-1 bg-green-600 text-white rounded text-sm flex items-center gap-1 disabled:opacity-50"
                >
                  {acting === p.id ? <Loader2 className="w-3 h-3 animate-spin" /> : <Check className="w-3 h-3" />}
                  Accept
                </button>
                <button
                  onClick={() => act(p.id, "reject")}
                  disabled={acting === p.id}
                  className="px-3 py-1 border rounded text-sm flex items-center gap-1 hover:bg-gray-50 disabled:opacity-50"
                >
                  <X className="w-3 h-3" />
                  Reject
                </button>
              </div>
            </div>
          ))}
        </div>
      )}
    </div>
  );
}
