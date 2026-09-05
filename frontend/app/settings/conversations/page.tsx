"use client";

import { useEffect, useState } from "react";
import { api } from "../../api-client";
import { Loader2, Trash2, MessageCircle, ChevronRight, X } from "lucide-react";

type Conversation = {
  id: string;
  started_at: string;
  ended_at: string | null;
  message_count: number;
  topic_summary: string | null;
  user_rating: number | null;
};

type Turn = {
  id: string;
  user_text: string;
  twin_text: string;
  user_audio_duration_s: number | null;
  twin_voice_id: string;
  user_rating: number | null;
  user_feedback: string | null;
  created_at: string;
};

type ConversationDetail = {
  id: string;
  started_at: string;
  ended_at: string | null;
  message_count: number;
  topic_summary: string | null;
  user_rating: number | null;
  turns: Turn[];
};

export default function ConversationsPage() {
  const [conversations, setConversations] = useState<Conversation[]>([]);
  const [total, setTotal] = useState(0);
  const [loading, setLoading] = useState(true);
  const [selected, setSelected] = useState<ConversationDetail | null>(null);
  const [loadingDetail, setLoadingDetail] = useState(false);
  const [deleting, setDeleting] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    (async () => {
      try {
        const r = await api<{ total: number; conversations: Conversation[] }>("/api/conversations");
        setConversations(r.conversations);
        setTotal(r.total);
      } catch (e: any) {
        setError(e.message);
      } finally {
        setLoading(false);
      }
    })();
  }, []);

  async function open(id: string) {
    setLoadingDetail(true);
    setError(null);
    try {
      const c = await api<ConversationDetail>(`/api/conversations/${id}`);
      setSelected(c);
    } catch (e: any) {
      setError(e.message);
    } finally {
      setLoadingDetail(false);
    }
  }

  async function remove(id: string) {
    if (!confirm("Delete this conversation? Memories extracted from it will be forgotten too.")) return;
    setDeleting(id);
    try {
      await api(`/api/conversations/${id}`, { method: "DELETE" });
      setConversations((cs) => cs.filter((c) => c.id !== id));
      setTotal((t) => t - 1);
      if (selected?.id === id) setSelected(null);
    } catch (e: any) {
      setError(e.message);
    } finally {
      setDeleting(null);
    }
  }

  if (loading) {
    return (
      <div className="flex items-center justify-center py-20">
        <Loader2 className="w-6 h-6 animate-spin text-muted-foreground" />
      </div>
    );
  }

  if (selected) {
    return (
      <div className="space-y-6">
        <button
          onClick={() => setSelected(null)}
          className="btn-ghost flex items-center gap-2 text-sm"
        >
          ← Back to conversations
        </button>
        <header>
          <h1 className="text-2xl font-bold">
            {selected.topic_summary || "Conversation"}
          </h1>
          <p className="text-muted-foreground text-sm mt-1">
            {new Date(selected.started_at).toLocaleString()} · {selected.message_count} messages
          </p>
        </header>
        {loadingDetail ? (
          <div className="flex items-center justify-center py-12">
            <Loader2 className="w-6 h-6 animate-spin text-muted-foreground" />
          </div>
        ) : (
          <div className="space-y-4">
            {selected.turns.map((t) => (
              <div key={t.id} className="space-y-3">
                <div className="flex justify-end">
                  <div className="bg-primary/10 border border-primary/20 rounded-2xl px-4 py-2.5 max-w-[80%]">
                    <p className="text-sm">{t.user_text}</p>
                  </div>
                </div>
                <div className="flex justify-start">
                  <div className="glass rounded-2xl px-4 py-2.5 max-w-[80%]">
                    <p className="text-sm">{t.twin_text}</p>
                  </div>
                </div>
              </div>
            ))}
          </div>
        )}
      </div>
    );
  }

  return (
    <div className="space-y-8">
      <header>
        <h1 className="text-3xl font-bold">Conversations</h1>
        <p className="text-muted-foreground mt-1">
          Your past chats with your twin. {total} total.
        </p>
      </header>

      {error && (
        <div className="p-3 rounded-md bg-red-500/10 border border-red-500/20 text-red-400 text-sm">
          {error}
        </div>
      )}

      {conversations.length === 0 ? (
        <div className="glass rounded-2xl p-8 sm:p-12 text-center space-y-4">
          <MessageCircle className="w-12 h-12 text-muted-foreground mx-auto" />
          <div className="space-y-2 max-w-md mx-auto">
            <h3 className="text-lg font-medium">No conversations yet</h3>
            <p className="text-sm text-muted-foreground">
              Once you talk to your twin (in Telegram or on the web), your
              conversation history will show up here.
            </p>
          </div>
        </div>
      ) : (
        <div className="space-y-2">
          {conversations.map((c) => (
            <div
              key={c.id}
              className="glass rounded-xl p-4 flex items-center gap-3 hover:bg-muted/30 transition-colors group"
            >
              <button
                onClick={() => open(c.id)}
                className="flex-1 text-left min-w-0"
              >
                <p className="font-medium truncate">
                  {c.topic_summary || `Conversation from ${new Date(c.started_at).toLocaleDateString()}`}
                </p>
                <p className="text-xs text-muted-foreground mt-0.5">
                  {new Date(c.started_at).toLocaleString()} · {c.message_count} messages
                </p>
              </button>
              <button
                onClick={() => open(c.id)}
                className="text-muted-foreground hover:text-foreground p-2"
                title="Open"
              >
                <ChevronRight className="w-4 h-4" />
              </button>
              <button
                onClick={() => remove(c.id)}
                disabled={deleting === c.id}
                className="text-muted-foreground hover:text-red-400 p-2"
                title="Delete"
              >
                {deleting === c.id ? (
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
