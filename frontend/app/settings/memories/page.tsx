"use client";

import { useEffect, useState } from "react";
import { api } from "../../api-client";
import { Loader2, Trash2, Pin, Database } from "lucide-react";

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
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    (async () => {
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
    })();
  }, [category]);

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
        <div className="p-3 rounded-md bg-red-500/10 border border-red-500/20 text-red-400 text-sm">
          {error}
        </div>
      )}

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

      {memories.length === 0 ? (
        <div className="glass rounded-2xl p-8 sm:p-12 text-center space-y-4">
          <Database className="w-12 h-12 text-muted-foreground mx-auto" />
          <div className="space-y-2 max-w-md mx-auto">
            <h3 className="text-lg font-medium">No memories yet</h3>
            <p className="text-sm text-muted-foreground">
              As you chat with your twin, it picks up on things about you —
              your preferences, habits, important people. They'll appear here
              so you can review, edit, or delete them anytime.
            </p>
          </div>
        </div>
      ) : (
        <div className="space-y-2">
          {memories.map((m) => (
            <div key={m.id} className="glass rounded-xl p-4 flex items-start gap-3">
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
                  <span className="text-xs text-muted-foreground">
                    {Math.round(m.confidence * 100)}% confidence
                  </span>
                </div>
                <p className="text-sm leading-relaxed">{m.content}</p>
                <p className="text-xs text-muted-foreground mt-2">
                  Created {new Date(m.created_at).toLocaleDateString()}
                  {m.last_accessed_at && (
                    <> · Last used {new Date(m.last_accessed_at).toLocaleDateString()}</>
                  )}
                </p>
              </div>
              <button
                onClick={() => forget(m.id)}
                disabled={forgetting === m.id}
                className="text-muted-foreground hover:text-red-400 p-2 flex-shrink-0"
                title="Forget this memory"
              >
                {forgetting === m.id ? (
                  <Loader2 className="w-4 h-4 animate-spin" />
                ) : (
                  <Trash2 className="w-4 h-4" />
                )}
              </button>
            </div>
          ))}
        </div>
      )}
    </div>
  );
}
