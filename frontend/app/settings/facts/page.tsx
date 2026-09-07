"use client";

/**
 * /settings/facts — v5.0
 *
 * "Things you've told me" — the page where the user can see
 * what the butler remembers. Each fact is a (key, value, source)
 * triple the user has stated at some point. The butler uses
 * these facts in reservoir scenarios (bill-due-reminder,
 * warranty-return-window, birthday-gift-lead-time, etc.).
 *
 * Tone: butler-style. "Things you've told me" not "User
 * state" or "Memory entries" or "Facts DB". The butler is
 * just remembering what you said.
 *
 * Security: facts are stored as plain JSON in the database
 * (no encryption needed — they're not secrets, they're the
 * user's own stated preferences and dates). The butler never
 * shares facts with any 3rd party.
 */

import { useEffect, useState } from "react";
import { api, apiDelete, ApiError } from "../../api-client";
import {
  Loader2,
  Brain,
  Plus,
  Trash2,
  XCircle,
  AlertCircle,
  Info,
  HelpCircle,
  ChevronDown,
  ChevronUp,
} from "lucide-react";

type Fact = {
  id: string;
  fact_key: string;
  fact_value: any;
  fact_source: string;
  source_turn_id: string | null;
  created_at: string;
  last_confirmed_at: string;
  expires_at: string | null;
};

export default function FactsPage() {
  const [facts, setFacts] = useState<Fact[]>([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [adding, setAdding] = useState(false);
  const [deleting, setDeleting] = useState<string | null>(null);

  const refresh = async () => {
    setLoading(true);
    setError(null);
    try {
      const data = await api<Fact[]>("/api/facts");
      setFacts(data);
    } catch (e) {
      if (e instanceof ApiError) {
        setError(e.message);
      } else {
        setError("Couldn't load the things you've told me.");
      }
    } finally {
      setLoading(false);
    }
  };

  useEffect(() => {
    refresh();
  }, []);

  const handleAdd = async (fact_key: string, fact_value: any) => {
    try {
      await api("/api/facts", {
        method: "POST",
        body: JSON.stringify({ fact_key, fact_value }),
      });
      setAdding(false);
      await refresh();
    } catch (e) {
      if (e instanceof ApiError) {
        setError(e.message);
      } else {
        setError("Couldn't save that.");
      }
    }
  };

  const handleDelete = async (fact_id: string) => {
    if (!confirm("Forget that? The butler will stop remembering it.")) {
      return;
    }
    setDeleting(fact_id);
    try {
      await apiDelete(`/api/facts/${fact_id}`);
      await refresh();
    } catch (e) {
      if (e instanceof ApiError) {
        setError(e.message);
      } else {
        setError("Couldn't forget that.");
      }
    } finally {
      setDeleting(null);
    }
  };

  if (loading) {
    return (
      <div className="flex items-center gap-2 p-6 text-gray-500">
        <Loader2 className="w-4 h-4 animate-spin" />
        Loading...
      </div>
    );
  }

  // Group facts by namespace
  const groups: Record<string, Fact[]> = {};
  for (const f of facts) {
    const ns = f.fact_key.split(".")[0];
    if (!groups[ns]) groups[ns] = [];
    groups[ns].push(f);
  }

  return (
    <div className="max-w-3xl mx-auto p-6 space-y-6">
      <div>
        <h1 className="text-2xl font-semibold text-gray-900 flex items-center gap-2">
          <Brain className="w-6 h-6" />
          Things you've told me
        </h1>
        <p className="text-gray-600 mt-1">
          The butler remembers things you've mentioned so it can help
          you later — like reminding you about a bill that's due, or
          flagging a return window that's closing. You can add things
          here, or just mention them in chat and the butler will catch
          them.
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
          <strong>How this works:</strong> when you say "my electric
          bill is due on the 15th" in chat, the butler stores
          <code className="mx-1 px-1 bg-white rounded text-xs">
            bills.electric.due_day = 15
          </code>
          and uses it to remind you a few days before the 15th. You
          can also add facts directly here. The butler never shares
          these with any 3rd party.
        </div>
      </div>

      {facts.length === 0 && (
        <div className="text-center text-gray-500 py-8 border border-dashed border-gray-300 rounded-md">
          You haven't told the butler anything yet. Mention something
          in chat (a bill, a trip, a birthday) and it'll show up here.
        </div>
      )}

      <div className="flex justify-end">
        <button
          onClick={() => setAdding(true)}
          className="text-sm text-white bg-blue-600 hover:bg-blue-700 px-3 py-1.5 rounded-md flex items-center gap-1"
        >
          <Plus className="w-3 h-3" />
          Add something
        </button>
      </div>

      <div className="space-y-4">
        {Object.entries(groups).map(([ns, groupFacts]) => (
          <div key={ns} className="border border-gray-200 rounded-lg bg-white p-4">
            <h2 className="text-sm font-semibold text-gray-700 uppercase tracking-wide mb-2">
              {ns}
            </h2>
            <div className="space-y-2">
              {groupFacts.map((f) => (
                <div
                  key={f.id}
                  className="flex items-start justify-between gap-3 py-1.5 border-b border-gray-100 last:border-b-0"
                >
                  <div className="flex-1 min-w-0">
                    <div className="text-sm text-gray-900">
                      <span className="font-mono text-xs text-gray-500">
                        {f.fact_key}
                      </span>
                      <span className="mx-2 text-gray-400">=</span>
                      <span className="font-medium">
                        {JSON.stringify(f.fact_value)}
                      </span>
                    </div>
                    <div className="text-xs text-gray-500 mt-0.5">
                      {f.fact_source === "user_stated" ? "You told me" : f.fact_source}
                      {" "}
                      {new Date(f.last_confirmed_at).toLocaleDateString()}
                      {f.expires_at && (
                        <> · expires {new Date(f.expires_at).toLocaleDateString()}</>
                      )}
                    </div>
                  </div>
                  <button
                    onClick={() => handleDelete(f.id)}
                    disabled={deleting === f.id}
                    className="text-xs text-red-600 hover:text-red-800 px-2 py-1 disabled:opacity-50"
                    title="Forget this"
                  >
                    {deleting === f.id ? (
                      <Loader2 className="w-3 h-3 animate-spin" />
                    ) : (
                      "Forget"
                    )}
                  </button>
                </div>
              ))}
            </div>
          </div>
        ))}
      </div>

      {adding && (
        <AddFactModal onClose={() => setAdding(false)} onSave={handleAdd} />
      )}

      <HelpSection />
    </div>
  );
}

function AddFactModal({
  onClose,
  onSave,
}: {
  onClose: () => void;
  onSave: (key: string, value: any) => void;
}) {
  const [factKey, setFactKey] = useState("");
  const [factValue, setFactValue] = useState("");
  const [saving, setSaving] = useState(false);

  const handleSave = async () => {
    if (!factKey.trim() || !factValue.trim()) return;
    setSaving(true);
    // Try to parse the value as JSON if it looks like a number/bool
    let parsed: any = factValue.trim();
    if (factValue.trim() === "true") parsed = true;
    else if (factValue.trim() === "false") parsed = false;
    else if (/^-?\d+(\.\d+)?$/.test(factValue.trim())) {
      parsed = Number(factValue.trim());
    }
    try {
      await onSave(factKey.trim(), parsed);
    } finally {
      setSaving(false);
    }
  };

  return (
    <div className="fixed inset-0 bg-black/40 flex items-center justify-center z-50 p-4">
      <div className="bg-white rounded-lg max-w-md w-full p-6 space-y-4">
        <div>
          <h2 className="text-lg font-semibold text-gray-900 flex items-center gap-2">
            <Brain className="w-5 h-5" />
            Add something for the butler to remember
          </h2>
        </div>

        <div>
          <label className="block text-sm font-medium text-gray-700 mb-1">
            Key (e.g. <code>bills.electric.due_day</code>)
          </label>
          <input
            type="text"
            value={factKey}
            onChange={(e) => setFactKey(e.target.value)}
            placeholder="namespace.subkey"
            className="w-full px-3 py-2 border border-gray-300 rounded-md font-mono text-sm"
            autoFocus
          />
          <p className="text-xs text-gray-500 mt-1">
            Lowercase, dot-separated. The first part is the
            "namespace" (bills, people, trips, etc.).
          </p>
        </div>

        <div>
          <label className="block text-sm font-medium text-gray-700 mb-1">
            Value
          </label>
          <input
            type="text"
            value={factValue}
            onChange={(e) => setFactValue(e.target.value)}
            placeholder="e.g. 15 or 03-04 or true"
            className="w-full px-3 py-2 border border-gray-300 rounded-md text-sm"
          />
          <p className="text-xs text-gray-500 mt-1">
            Numbers, booleans (true / false), and short strings.
            For longer text, mention it in chat and the butler will
            ask you to confirm.
          </p>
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
            disabled={!factKey.trim() || !factValue.trim() || saving}
            className="px-3 py-1.5 text-sm text-white bg-blue-600 hover:bg-blue-700 rounded-md disabled:opacity-50 flex items-center gap-1"
          >
            {saving ? <Loader2 className="w-3 h-3 animate-spin" /> : "Save"}
          </button>
        </div>
      </div>
    </div>
  );
}

// ---------------------------------------------------------------------------
// Help + FAQ
// ---------------------------------------------------------------------------

const FAQ_ITEMS: { q: string; a: string | JSX.Element }[] = [
  {
    q: "What kinds of things can the butler remember?",
    a: (
      <>
        Anything you tell it in plain language. The most common ones
        are dates and recurring items:
        <ul className="list-disc ml-5 mt-2 space-y-1">
          <li>Bill due dates (electric, internet, rent, etc.)</li>
          <li>Return / warranty deadlines (laptop, appliance, etc.)</li>
          <li>Birthdays and anniversaries (people you care about)</li>
          <li>Upcoming trips (destination + dates)</li>
          <li>Anything with a deadline you want a heads-up on</li>
        </ul>
        You can mention any of these in chat, or add them directly
        here. The butler will use them in the relevant reservoir
        scenarios (bill_due_reminder, warranty_return_window, etc.)
        when they fire.
      </>
    ),
  },
  {
    q: "What is a fact key?",
    a: (
      <>
        A fact key is the butler's internal name for what it's
        remembering. It looks like <code>bills.electric.due_day</code>{" "}
        or <code>people.maria.birthday</code>. The first part (before
        the first dot) is the "namespace" — it groups related facts
        together on this page.
      </>
    ),
  },
  {
    q: "How does the butler decide when to surface a fact?",
    a: (
      <>
        Each reservoir scenario has its own trigger and timing. The
        butler doesn't ping you the day a bill is due — it pings you
        a few days before, with a tone-checked message and an explicit
        opt-out. If you opt out, the butler backs off for that
        scenario.
      </>
    ),
  },
  {
    q: "Can I see what's stored?",
    a: (
      <>
        Yes — this whole page is what's stored. Every fact is listed
        here, in plain language, with the value, the source, and when
        it was last confirmed. You can delete any fact at any time
        with the "Forget" button.
      </>
    ),
  },
  {
    q: "Is this data shared with anyone?",
    a: (
      <>
        No. Facts are private to you. The butler does not share facts
        with any 3rd party, does not include them in any API call to
        any service you've connected, and does not include them in
        the language model's context unless the scenario specifically
        needs them (and even then, only the value, not your full
        history).
      </>
    ),
  },
  {
    q: "What if I forget to mention something in chat?",
    a: (
      <>
        That's what this page is for. Click "Add something" and
        type the key (e.g. <code>bills.electric.due_day</code>) and
        the value (e.g. <code>15</code>). The butler will pick it up
        the next time the relevant scenario fires.
      </>
    ),
  },
  {
    q: "Can the butler auto-detect facts from what I say?",
    a: (
      <>
        Not yet in v5.0. The current behavior is: you mention
        something in chat, the butler notices it MIGHT be a fact, and
        asks "want me to remember that?" before storing it. v5.1 will
        add a soft auto-detect that stores low-risk facts
        (recurring dates, names) without prompting.
      </>
    ),
  },
  {
    q: "What's the difference between this and the journal?",
    a: (
      <>
        The journal is a free-form log of moments and feelings. Facts
        are specific (key, value) pairs the butler uses to help you
        later. You journal to remember; the butler stores facts to
        act on.
      </>
    ),
  },
  {
    q: "How do I delete a fact I no longer want remembered?",
    a: (
      <>
        Click the "Forget" button next to it. The butler confirms,
        then removes the fact. There's no undo, but you can always
        re-add it later.
      </>
    ),
  },
  {
    q: "Does this cost anything?",
    a: (
      <>
        No. Facts are stored locally in your preferences (or in the
        database if you're running a multi-user install). They don't
        use any external API, so there's no per-fact cost. The
        reservoir scenarios that USE facts (bill-due-reminder, etc.)
        have their own cost caps and they all stay well under a
        cent.
      </>
    ),
  },
];

function HelpSection() {
  const [openIdx, setOpenIdx] = useState<number | null>(null);
  return (
    <div className="mt-8 border-t pt-6">
      <h2 className="text-lg font-semibold text-gray-900 flex items-center gap-2 mb-3">
        <HelpCircle className="w-5 h-5" />
        Help & FAQ
      </h2>

      <div className="space-y-2">
        {FAQ_ITEMS.map((item, idx) => {
          const isOpen = openIdx === idx;
          return (
            <div
              key={idx}
              className="border border-gray-200 rounded-md bg-white"
            >
              <button
                onClick={() => setOpenIdx(isOpen ? null : idx)}
                className="w-full flex items-center justify-between gap-2 px-3 py-2 text-left hover:bg-gray-50"
              >
                <span className="font-medium text-gray-900 text-sm">
                  {item.q}
                </span>
                {isOpen ? (
                  <ChevronUp className="w-4 h-4 text-gray-500 flex-shrink-0" />
                ) : (
                  <ChevronDown className="w-4 h-4 text-gray-500 flex-shrink-0" />
                )}
              </button>
              {isOpen && (
                <div className="px-3 pb-3 text-sm text-gray-700 leading-relaxed">
                  {item.a}
                </div>
              )}
            </div>
          );
        })}
      </div>

      <div className="mt-4 bg-gray-50 border border-gray-200 rounded-md p-3 text-xs text-gray-600">
        <strong>Privacy summary:</strong> facts are stored as plain
        JSON in your local database. The butler never shares them
        with any 3rd party. You can review and delete any fact at
        any time on this page.
      </div>
    </div>
  );
}
