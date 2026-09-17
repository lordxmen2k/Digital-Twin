"use client";

import { useEffect, useState } from "react";
import { api } from "../../api-client";
import { Loader2, Trash2, Pin, Database, Calendar, Sparkles, AlertCircle } from "lucide-react";

type Memory = {
  id: string;
  content: string;
  category: string;
  confidence: number;
  source_type: string;
  created_at: string;
  last_accessed_at: string | null;
  access_count: number;
  is_pinned: boolean;
  // v1.2 episodic memory fields
  is_episodic: boolean;
  event_date: string | null;
  decay_rate: number;
};

type MemoriesResponse = {
  total: number;
  memories: Memory[];
};

const CATEGORIES = ["", "fact", "preference", "event", "relationship", "habit", "goal"];

export default function MemoriesPage() {
  const [memories, setMemories] = useState<Memory[]>([]);
  const [total, setTotal] = useState(0);
  const [category, setCategory] = useState<string>("");
  const [loading, setLoading] = useState(true);
  const [forgetting, setForgetting] = useState<string | null>(null);
  const [togglingPin, setTogglingPin] = useState<string | null>(null);
  const [togglingEpisodic, setTogglingEpisodic] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);

  // Cleanup section state
  const [prunePreviewCount, setPrunePreviewCount] = useState<number | null>(null);
  const [pruneDays, setPruneDays] = useState(90);
  const [pruning, setPruning] = useState(false);
  const [consolidatePreview, setConsolidatePreview] = useState<{
    merges: any[];
    duplicates: any[];
    unrelated_count: number;
  } | null>(null);
  const [consolidating, setConsolidating] = useState(false);
  const [actionMessage, setActionMessage] = useState<string | null>(null);

  useEffect(() => {
    loadMemories();
  }, [category]);

  async function loadMemories() {
    setLoading(true);
    try {
      const params = new URLSearchParams();
      if (category) params.set("category", category);
      const r = await api<MemoriesResponse>(`/api/memories?${params}`);
      setMemories(r.memories);
      setTotal(r.total);
    } catch (e: any) {
      setError(e.message);
    } finally {
      setLoading(false);
    }
  }

  async function forget(id: string) {
    if (!confirm("Forget this memory? Your twin won't remember it anymore.")) return;
    setForgetting(id);
    try {
      await api(`/api/memories/${id}`, { method: "DELETE" });
      setMemories((m) => m.filter((mem) => mem.id !== id));
      setTotal((t) => t - 1);
    } catch (e: any) {
      setError(e.message);
    } finally {
      setForgetting(null);
    }
  }

  async function togglePin(m: Memory) {
    setTogglingPin(m.id);
    try {
      if (m.is_pinned) {
        await api(`/api/memories/${m.id}/unpin`, { method: "POST" });
      } else {
        await api(`/api/memories/${m.id}/pin`, { method: "POST" });
      }
      await loadMemories();
    } catch (e: any) {
      setError(e.message);
    } finally {
      setTogglingPin(null);
    }
  }

  async function toggleEpisodic(m: Memory) {
    let eventDate = m.event_date;
    let decayRate = m.decay_rate || 1.0;
    if (!m.is_episodic) {
      // Going episodic — ask for event date
      const today = new Date().toISOString().split("T")[0];
      eventDate = prompt(
        `When did this happen? (YYYY-MM-DD, or 'today' = ${today})`,
        today
      );
      if (!eventDate) return;
      if (eventDate === "today") eventDate = today;
      // Validate format
      if (!/^\d{4}-\d{2}-\d{2}$/.test(eventDate)) {
        alert("Please use YYYY-MM-DD format");
        return;
      }
      const rateInput = prompt(
        "How fast should this memory fade?\n0.3 = slow (years)\n1.0 = default (months)\n2.0 = fast (weeks)",
        "1.0"
      );
      if (rateInput === null) return;
      decayRate = parseFloat(rateInput) || 1.0;
    }
    setTogglingEpisodic(m.id);
    try {
      await api(`/api/memories/${m.id}/toggle-episodic`, {
        method: "POST",
        body: JSON.stringify({
          is_episodic: !m.is_episodic,
          event_date: m.is_episodic ? null : eventDate,
          decay_rate: decayRate,
        }),
      });
      await loadMemories();
    } catch (e: any) {
      setError(e.message);
    } finally {
      setTogglingEpisodic(null);
    }
  }

  // ----- Cleanup section handlers -----

  async function loadPrunePreview() {
    setActionMessage(null);
    try {
      const r = await api<{ total: number }>(
        `/api/memories/prune/preview?days=${pruneDays}`
      );
      setPrunePreviewCount(r.total);
    } catch (e: any) {
      setError(e.message);
    }
  }

  async function runPrune() {
    if (prunePreviewCount === 0) {
      setActionMessage("No memories match the prune criteria. Nothing to do.");
      return;
    }
    if (!confirm(`Archive ${prunePreviewCount} memories that haven't been used in ${pruneDays} days? Pinned memories are protected.`)) {
      return;
    }
    setPruning(true);
    try {
      const r = await api<{ archived: number; kept: number }>(`/api/memories/prune`, {
        method: "POST",
        body: JSON.stringify({ days: pruneDays, confirm: true }),
      });
      setActionMessage(`Archived ${r.archived} memories. ${r.kept} kept.`);
      setPrunePreviewCount(null);
      await loadMemories();
    } catch (e: any) {
      setError(e.message);
    } finally {
      setPruning(false);
    }
  }

  async function loadConsolidatePreview() {
    setActionMessage(null);
    try {
      const r = await api<{ merges: any[]; duplicates: any[]; unrelated_count: number }>(
        `/api/memories/consolidate/preview`,
        {
          method: "POST",
          body: JSON.stringify({ batch_size: 30 }),
        }
      );
      setConsolidatePreview(r);
    } catch (e: any) {
      setError(e.message);
    }
  }

  async function runConsolidate() {
    if (!consolidatePreview) return;
    if (consolidatePreview.merges.length === 0 && consolidatePreview.duplicates.length === 0) {
      setActionMessage("Nothing to consolidate. Your memories look clean!");
      return;
    }
    if (!confirm(
      `Consolidate your memories?\n` +
      `• Create ${consolidatePreview.merges.length} merged memories\n` +
      `• Archive ${consolidatePreview.duplicates.length} duplicates\n` +
      `• Leave ${consolidatePreview.unrelated_count} as-is\n\n` +
      `Originals will be archived (recoverable).`
    )) {
      return;
    }
    setConsolidating(true);
    try {
      const r = await api<{ new_memories_created: number; originals_archived: number; duplicates_archived: number }>(
        `/api/memories/consolidate/apply`,
        {
          method: "POST",
          body: JSON.stringify({ batch_size: 30, confirm: true }),
        }
      );
      setActionMessage(
        `Consolidation complete. Created ${r.new_memories_created} new merged memories, archived ${r.originals_archived} originals + ${r.duplicates_archived} duplicates.`
      );
      setConsolidatePreview(null);
      await loadMemories();
    } catch (e: any) {
      setError(e.message);
    } finally {
      setConsolidating(false);
    }
  }

  if (loading) {
    return (
      <div className="flex items-center justify-center py-20">
        <Loader2 className="w-6 h-6 animate-spin text-muted-foreground" />
      </div>
    );
  }

  return (
    <div className="space-y-8">
      <header>
        <h1 className="text-3xl font-bold">Memories</h1>
        <p className="text-muted-foreground mt-1">
          What your twin remembers about you. {total} total.
        </p>
      </header>

      {error && (
        <div className="p-3 rounded-md bg-red-500/10 border border-red-500/20 text-red-400 text-sm flex items-start gap-2">
          <AlertCircle className="w-4 h-4 mt-0.5 shrink-0" />
          <span>{error}</span>
        </div>
      )}

      {actionMessage && (
        <div className="p-3 rounded-md bg-green-500/10 border border-green-500/20 text-green-300 text-sm">
          {actionMessage}
        </div>
      )}

      {/* Category filter */}
      <div className="flex flex-wrap gap-2">
        {CATEGORIES.map((c) => (
          <button
            key={c || "all"}
            onClick={() => setCategory(c)}
            className={`text-sm px-3 py-1.5 rounded-full transition-colors ${
              category === c
                ? "bg-primary text-primary-foreground"
                : "bg-muted text-muted-foreground hover:bg-muted/70"
            }`}
          >
            {c || "All"}
          </button>
        ))}
      </div>

      {/* Memory list */}
      {memories.length === 0 ? (
        <div className="glass rounded-2xl p-8 sm:p-12 text-center space-y-4">
          <Database className="w-12 h-12 text-muted-foreground mx-auto" />
          <div className="space-y-2 max-w-md mx-auto">
            <h3 className="text-lg font-medium">No memories yet</h3>
            <p className="text-sm text-muted-foreground">
              As you chat with your twin, it picks up on things about you —
              your preferences, habits, important people. They&apos;ll appear
              here so you can review, edit, or delete them anytime.
            </p>
          </div>
        </div>
      ) : (
        <div className="space-y-2">
          {memories.map((m) => (
            <div key={m.id} className="glass rounded-xl p-4">
              <div className="flex items-start gap-3">
                <div className="flex-1 min-w-0">
                  <div className="flex items-center gap-2 flex-wrap mb-1">
                    <span className="text-xs bg-muted px-2 py-0.5 rounded-full text-muted-foreground">
                      {m.category}
                    </span>
                    {m.is_pinned && (
                      <span className="text-xs bg-primary/20 text-primary px-2 py-0.5 rounded-full flex items-center gap-1">
                        <Pin className="w-3 h-3" /> pinned
                      </span>
                    )}
                    {m.is_episodic && (
                      <span
                        className="text-xs bg-blue-500/20 text-blue-300 px-2 py-0.5 rounded-full flex items-center gap-1"
                        title={`Dated event${m.event_date ? ` on ${m.event_date}` : ""}. Decay rate: ${m.decay_rate}.`}
                      >
                        <Calendar className="w-3 h-3" /> event
                        {m.event_date && (
                          <span className="text-blue-300/70">
                            · {new Date(m.event_date).toLocaleDateString()}
                          </span>
                        )}
                      </span>
                    )}
                    <span className="text-xs text-muted-foreground">
                      {Math.round(m.confidence * 100)}% confidence
                    </span>
                    {m.access_count > 0 && (
                      <span className="text-xs text-muted-foreground">
                        · used {m.access_count}×
                      </span>
                    )}
                  </div>
                  <p className="text-sm leading-relaxed">{m.content}</p>
                  <p className="text-xs text-muted-foreground mt-2">
                    Created {new Date(m.created_at).toLocaleDateString()}
                    {m.last_accessed_at && (
                      <>
                        {" "}· Last used {new Date(m.last_accessed_at).toLocaleDateString()}
                      </>
                    )}
                  </p>
                </div>
                <div className="flex flex-col gap-1 shrink-0">
                  <button
                    onClick={() => togglePin(m)}
                    disabled={togglingPin === m.id}
                    className="text-muted-foreground hover:text-primary p-1.5"
                    title={m.is_pinned ? "Unpin (allow auto-prune)" : "Pin (protect from auto-prune)"}
                  >
                    <Pin className={`w-4 h-4 ${m.is_pinned ? "fill-primary text-primary" : ""}`} />
                  </button>
                  <button
                    onClick={() => toggleEpisodic(m)}
                    disabled={togglingEpisodic === m.id}
                    className="text-muted-foreground hover:text-blue-400 p-1.5"
                    title={m.is_episodic ? "Convert to timeless fact" : "Convert to dated event"}
                  >
                    {togglingEpisodic === m.id ? (
                      <Loader2 className="w-4 h-4 animate-spin" />
                    ) : (
                      <Calendar className="w-4 h-4" />
                    )}
                  </button>
                  <button
                    onClick={() => forget(m.id)}
                    disabled={forgetting === m.id}
                    className="text-muted-foreground hover:text-red-400 p-1.5"
                    title="Forget this memory"
                  >
                    {forgetting === m.id ? (
                      <Loader2 className="w-4 h-4 animate-spin" />
                    ) : (
                      <Trash2 className="w-4 h-4" />
                    )}
                  </button>
                </div>
              </div>
            </div>
          ))}
        </div>
      )}

      {/* Cleanup section — auto-prune + consolidation */}
      <div className="glass rounded-2xl p-6 space-y-6">
        <div>
          <h2 className="text-lg font-semibold text-zinc-100 flex items-center gap-2">
            <Sparkles className="w-4 h-4" />
            Memory cleanup
          </h2>
          <p className="text-sm text-muted-foreground mt-1">
            Keep your twin&apos;s memory sharp. Auto-prune stale facts and merge related ones.
          </p>
        </div>

        {/* Auto-prune */}
        <div className="space-y-2 pt-3 border-t border-zinc-800">
          <h3 className="text-sm font-medium text-zinc-200">Auto-prune stale memories</h3>
          <p className="text-xs text-muted-foreground">
            Archive memories that haven&apos;t been used in N days AND aren&apos;t pinned.
            Brand-new memories (under N days old) are protected regardless.
          </p>
          <div className="flex items-center gap-2 flex-wrap">
            <label className="text-xs text-muted-foreground">Threshold:</label>
            <input
              type="number"
              min={7}
              max={365}
              value={pruneDays}
              onChange={(e) => {
                setPruneDays(parseInt(e.target.value) || 90);
                setPrunePreviewCount(null);
              }}
              className="w-20 px-2 py-1 text-sm bg-zinc-900 border border-zinc-800 rounded text-zinc-100"
            />
            <span className="text-xs text-muted-foreground">days</span>
            <button
              onClick={loadPrunePreview}
              className="text-xs px-3 py-1.5 rounded-md bg-zinc-800 hover:bg-zinc-700 text-zinc-200"
            >
              Preview
            </button>
            <button
              onClick={runPrune}
              disabled={prunePreviewCount === null || prunePreviewCount === 0 || pruning}
              className="text-xs px-3 py-1.5 rounded-md bg-red-500/20 hover:bg-red-500/30 text-red-300 disabled:opacity-40"
            >
              {pruning ? (
                <>
                  <Loader2 className="w-3 h-3 inline animate-spin mr-1" /> Pruning...
                </>
              ) : prunePreviewCount === null ? (
                "Preview first"
              ) : prunePreviewCount === 0 ? (
                "Nothing to prune"
              ) : (
                `Archive ${prunePreviewCount} memories`
              )}
            </button>
          </div>
        </div>

        {/* Consolidate */}
        <div className="space-y-2 pt-3 border-t border-zinc-800">
          <h3 className="text-sm font-medium text-zinc-200">Consolidate related memories</h3>
          <p className="text-xs text-muted-foreground">
            Find groups of related facts and merge them into one cleaner memory.
            Originals are archived (recoverable) so you can undo if it goes wrong.
          </p>
          <div className="flex items-center gap-2 flex-wrap">
            <button
              onClick={loadConsolidatePreview}
              className="text-xs px-3 py-1.5 rounded-md bg-zinc-800 hover:bg-zinc-700 text-zinc-200"
            >
              Preview consolidation
            </button>
            <button
              onClick={runConsolidate}
              disabled={!consolidatePreview || consolidating}
              className="text-xs px-3 py-1.5 rounded-md bg-blue-500/20 hover:bg-blue-500/30 text-blue-300 disabled:opacity-40"
            >
              {consolidating ? (
                <>
                  <Loader2 className="w-3 h-3 inline animate-spin mr-1" /> Consolidating...
                </>
              ) : consolidatePreview ? (
                `Apply (${consolidatePreview.merges.length} merges, ${consolidatePreview.duplicates.length} dups)`
              ) : (
                "Preview first"
              )}
            </button>
          </div>
          {consolidatePreview && (
            <div className="mt-2 p-3 rounded-md bg-zinc-900/60 text-xs text-zinc-300 space-y-2">
              {consolidatePreview.merges.length === 0 && consolidatePreview.duplicates.length === 0 ? (
                <p className="text-zinc-500">Your memories look clean — nothing to merge.</p>
              ) : (
                <>
                  {consolidatePreview.merges.length > 0 && (
                    <div>
                      <div className="font-medium text-zinc-200">
                        {consolidatePreview.merges.length} merge{consolidatePreview.merges.length === 1 ? "" : "s"}:
                      </div>
                      <ul className="mt-1 space-y-1 list-disc list-inside text-zinc-400">
                        {consolidatePreview.merges.slice(0, 5).map((m, i) => (
                          <li key={i} className="line-clamp-2">
                            <span className="line-through text-zinc-500">
                              {m.source_contents?.join(" / ")}
                            </span>
                            {" → "}
                            <span className="text-zinc-200">{m.merged_content}</span>
                          </li>
                        ))}
                        {consolidatePreview.merges.length > 5 && (
                          <li className="text-zinc-500">
                            ...and {consolidatePreview.merges.length - 5} more
                          </li>
                        )}
                      </ul>
                    </div>
                  )}
                  {consolidatePreview.duplicates.length > 0 && (
                    <div>
                      <span className="font-medium text-zinc-200">
                        {consolidatePreview.duplicates.length} duplicate{consolidatePreview.duplicates.length === 1 ? "" : "s"}{" "}
                      </span>
                      will be archived.
                    </div>
                  )}
                </>
              )}
            </div>
          )}
        </div>
      </div>
    </div>
  );
}
