"use client";

import { useEffect, useState, useRef } from "react";
import { api, apiPost } from "../../api-client";
import { Loader2, RefreshCw, Check, Edit3, Save, X, Plus, Trash2, Sparkles } from "lucide-react";

type Persona = {
  name: string;
  answers: Record<string, Record<string, any>>;
  persona_summary: string;
  persona_traits: Record<string, any>;
  total_messages: number;
  memory_count: number;
};

export default function PersonaPage() {
  const [persona, setPersona] = useState<Persona | null>(null);
  const [loading, setLoading] = useState(true);
  const [regenerating, setRegenerating] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [regenOk, setRegenOk] = useState(false);
  // Tracks which (roundId, questionId) answers have been edited on this page.
  // Used to surface a "your persona may be out of date" banner.
  const [dirtyAnswers, setDirtyAnswers] = useState<Set<string>>(new Set());
  const [bannerDismissed, setBannerDismissed] = useState(false);

  function markAnswerDirty(roundId: string, questionId: string) {
    setDirtyAnswers((s) => {
      const next = new Set(s);
      next.add(`${roundId}.${questionId}`);
      return next;
    });
    // Re-show the banner if it was previously dismissed
    setBannerDismissed(false);
  }

  useEffect(() => {
    (async () => {
      try {
        const p = await api<Persona>("/api/settings/persona");
        setPersona(p);
      } catch (e: any) {
        setError(e.message);
      } finally {
        setLoading(false);
      }
    })();
  }, []);

  async function regenerate() {
    if (!confirm("Regenerate the persona from your current answers? Any manual edits will be lost.")) return;
    setRegenerating(true);
    setError(null);
    setRegenOk(false);
    try {
      const p = await api<Persona>("/api/settings/persona/regenerate", { method: "POST" });
      setPersona(p);
      setRegenOk(true);
      setDirtyAnswers(new Set());
      setBannerDismissed(false);
      setTimeout(() => setRegenOk(false), 2500);
    } catch (e: any) {
      setError(e.message);
    } finally {
      setRegenerating(false);
    }
  }

  async function updateCustom(
    summary?: string,
    traits?: Record<string, any>,
    roundId?: string,
    questionId?: string,
    value?: any,
  ) {
    setError(null);
    try {
      const body: any = {};
      if (summary !== undefined) body.persona_summary = summary;
      if (traits !== undefined) body.persona_traits = traits;
      if (roundId && questionId && value !== undefined) {
        body.answer_update = { round_id: roundId, question_id: questionId, value };
      }
      const p = await api<Persona>("/api/settings/persona/custom", {
        method: "PATCH",
        body: JSON.stringify(body),
      });
      setPersona(p);
    } catch (e: any) {
      setError(e.message);
    }
  }

  if (loading) {
    return (
      <div className="flex items-center justify-center py-20">
        <Loader2 className="w-6 h-6 animate-spin text-muted-foreground" />
      </div>
    );
  }

  if (!persona) {
    return (
      <div className="space-y-4">
        <h1 className="text-3xl font-bold">Persona</h1>
        <p className="text-muted-foreground">
          No twin yet. <a href="/onboarding" className="text-primary hover:underline">Create your twin</a> to set up a persona.
        </p>
      </div>
    );
  }

  return (
    <div className="space-y-10">
      <header>
        <h1 className="text-3xl font-bold">Persona</h1>
        <p className="text-muted-foreground mt-1">
          How your twin thinks and talks. Edit anything you want — your twin will use it.
        </p>
      </header>

      <div className="bg-white/5 border border-white/10 rounded-xl p-4 flex flex-wrap items-center justify-between gap-3">
        <div>
          <h2 className="font-medium">Persona mode</h2>
          <p className="text-xs text-muted-foreground mt-0.5">
            Change how the twin sounds — focused, playful, sincere, or the default tone.
          </p>
        </div>
        <a
          href="/settings/persona/mode"
          className="btn-ghost text-sm flex items-center gap-2"
        >
          Choose mode
        </a>
      </div>

      {error && (
        <div className="p-3 rounded-md bg-red-500/10 border border-red-500/20 text-red-400 text-sm">
          {error}
        </div>
      )}

      <SummarySection
        summary={persona.persona_summary}
        onSave={(s) => updateCustom(s, undefined)}
      />

      <TraitsSection
        traits={persona.persona_traits || {}}
        onSave={(t) => updateCustom(undefined, t)}
      />

      <div className="flex items-center justify-between pt-4 border-t border-border/40">
        <p className="text-xs text-muted-foreground">
          {persona.total_messages} messages sent · {persona.memory_count} memories stored
        </p>
        <button
          onClick={regenerate}
          disabled={regenerating}
          className="btn-ghost flex items-center gap-2 text-sm"
          title="Re-generate from your questionnaire answers (overwrites your edits)"
        >
          {regenerating ? (
            <Loader2 className="w-4 h-4 animate-spin" />
          ) : regenOk ? (
            <Check className="w-4 h-4 text-green-400" />
          ) : (
            <RefreshCw className="w-4 h-4" />
          )}
          {regenOk ? "Regenerated" : "Regenerate from answers"}
        </button>
      </div>

      {dirtyAnswers.size > 0 && !bannerDismissed && (
        <div className="flex items-start gap-3 p-4 rounded-xl bg-primary/10 border border-primary/20">
          <Sparkles className="w-4 h-4 text-primary flex-shrink-0 mt-0.5" />
          <div className="flex-1">
            <p className="text-sm font-medium text-foreground">
              {dirtyAnswers.size === 1
                ? "You changed 1 answer"
                : `You changed ${dirtyAnswers.size} answers`}
            </p>
            <p className="text-xs text-muted-foreground mt-0.5">
              Your persona summary and traits were generated from your original answers.
              They may not match your new answers anymore.
            </p>
            <div className="flex items-center gap-2 mt-2">
              <button
                onClick={regenerate}
                disabled={regenerating}
                className="btn-primary text-xs flex items-center gap-1"
              >
                {regenerating ? (
                  <Loader2 className="w-3 h-3 animate-spin" />
                ) : (
                  <RefreshCw className="w-3 h-3" />
                )}
                Regenerate persona
              </button>
              <button
                onClick={() => setBannerDismissed(true)}
                className="btn-ghost text-xs"
              >
                Not now
              </button>
            </div>
          </div>
        </div>
      )}

      <AnswersSection
        answers={persona.answers}
        onCommit={async (roundId, qId, value) => {
          await updateCustom(undefined, undefined, roundId, qId, value);
        }}
        onDirty={(roundId, qId) => {
          markAnswerDirty(roundId, qId);
        }}
      />

      <DriftTimelineSection />
    </div>
  );
}

// -------- Summary section --------

function SummarySection({
  summary,
  onSave,
}: {
  summary: string;
  onSave: (s: string) => Promise<void>;
}) {
  const [editing, setEditing] = useState(false);
  const [draft, setDraft] = useState(summary);
  const [saving, setSaving] = useState(false);

  async function save() {
    setSaving(true);
    try {
      await onSave(draft);
      setEditing(false);
    } finally {
      setSaving(false);
    }
  }

  function cancel() {
    setDraft(summary);
    setEditing(false);
  }

  return (
    <section className="space-y-3">
      <div className="flex items-center justify-between">
        <h2 className="text-lg font-semibold">Persona summary</h2>
        {!editing && (
          <button
            onClick={() => { setDraft(summary); setEditing(true); }}
            className="btn-ghost flex items-center gap-2 text-sm"
          >
            <Edit3 className="w-4 h-4" />
            Edit
          </button>
        )}
        {editing && (
          <div className="flex items-center gap-2">
            <button onClick={cancel} disabled={saving} className="btn-ghost text-sm flex items-center gap-1">
              <X className="w-4 h-4" /> Cancel
            </button>
            <button onClick={save} disabled={saving} className="btn-primary text-sm flex items-center gap-1">
              {saving ? <Loader2 className="w-4 h-4 animate-spin" /> : <Save className="w-4 h-4" />}
              Save
            </button>
          </div>
        )}
      </div>
      {editing ? (
        <textarea
          value={draft}
          onChange={(e) => setDraft(e.target.value)}
          className="input w-full min-h-[200px] font-mono text-sm leading-relaxed"
          placeholder="Describe how your twin should talk and what they should know about you…"
          autoFocus
        />
      ) : (
        <div className="glass rounded-2xl p-6 text-sm leading-relaxed whitespace-pre-wrap">
          {summary || (
            <span className="text-muted-foreground italic">
              No summary yet. Click Edit to add one.
            </span>
          )}
        </div>
      )}
      <p className="text-xs text-muted-foreground">
        This is the system prompt fed to your twin. Plain text or markdown, your call.
      </p>
    </section>
  );
}

// -------- Traits section --------

function TraitsSection({
  traits,
  onSave,
}: {
  traits: Record<string, any>;
  onSave: (t: Record<string, any>) => Promise<void>;
}) {
  // Local working copy so we don't fire a request on every keystroke.
  // We only call onSave when the user clicks "Save".
  const [editing, setEditing] = useState(false);
  // The draft stores the full original value (string | array | any) per key,
  // so we can preserve shape and use the same normalize/denormalize logic
  // as the answers section.
  const [draft, setDraft] = useState<Record<string, any>>(traits);
  const [saving, setSaving] = useState(false);

  function startEdit() {
    setDraft(traits);
    setEditing(true);
  }

  async function save() {
    setSaving(true);
    try {
      // Drop empty keys
      const cleaned: Record<string, any> = {};
      for (const [k, v] of Object.entries(draft)) {
        const kk = k.trim();
        if (!kk) continue;
        // If the value is a list and is now empty, drop it
        if (Array.isArray(v) && v.length === 0) continue;
        cleaned[kk] = v;
      }
      await onSave(cleaned);
      setEditing(false);
    } finally {
      setSaving(false);
    }
  }

  function cancel() {
    setEditing(false);
  }

  function setValue(key: string, value: any) {
    setDraft({ ...draft, [key]: value });
  }

  function addTrait() {
    // Add a new trait. The key is a friendly label like "New trait".
    // The user types the value(s).
    let i = 1;
    let key = "new trait";
    while (key in draft) {
      i += 1;
      key = `new trait ${i}`;
    }
    setDraft({ ...draft, [key]: "" });
  }

  function removeTrait(key: string) {
    const next = { ...draft };
    delete next[key];
    setDraft(next);
  }

  const entries = Object.entries(draft);
  const displayEntries = Object.entries(traits);

  return (
    <section className="space-y-3">
      <div className="flex items-center justify-between">
        <h2 className="text-lg font-semibold">Traits</h2>
        {!editing ? (
          <button onClick={startEdit} className="btn-ghost flex items-center gap-2 text-sm">
            <Edit3 className="w-4 h-4" />
            Edit
          </button>
        ) : (
          <div className="flex items-center gap-2">
            <button onClick={cancel} disabled={saving} className="btn-ghost text-sm flex items-center gap-1">
              <X className="w-4 h-4" /> Cancel
            </button>
            <button onClick={save} disabled={saving} className="btn-primary text-sm flex items-center gap-1">
              {saving ? <Loader2 className="w-4 h-4 animate-spin" /> : <Save className="w-4 h-4" />}
              Save
            </button>
          </div>
        )}
      </div>

      {editing ? (
        <div className="space-y-3">
          {entries.length === 0 ? (
            <div className="glass rounded-2xl p-8 text-center space-y-3">
              <Sparkles className="w-8 h-8 text-muted-foreground mx-auto" />
              <p className="text-sm text-muted-foreground">
                No traits yet. Add a few words to describe how your twin should sound.
              </p>
              <button
                onClick={addTrait}
                className="btn-primary inline-flex items-center gap-2"
              >
                <Plus className="w-4 h-4" />
                Add your first trait
              </button>
            </div>
          ) : (
            <>
              {entries.map(([k, v], i) => (
                <TraitCard
                  key={`${k}-${i}`}
                  name={k}
                  value={v}
                  onValueChange={(newValue) => setValue(k, newValue)}
                  onRemove={() => removeTrait(k)}
                />
              ))}
              <button
                onClick={addTrait}
                className="btn-ghost text-sm flex items-center gap-2 w-full justify-center py-3 border border-dashed border-border/40 rounded-xl hover:border-primary/40"
              >
                <Plus className="w-4 h-4" />
                Add another trait
              </button>
            </>
          )}
        </div>
      ) : displayEntries.length === 0 ? (
        <div className="glass rounded-2xl p-8 text-center space-y-2">
          <Sparkles className="w-8 h-8 text-muted-foreground mx-auto" />
          <p className="text-sm text-muted-foreground">
            No traits yet. Click <span className="font-medium">Edit</span> to describe how your twin should sound.
          </p>
        </div>
      ) : (
        <div className="grid sm:grid-cols-2 gap-3">
          {displayEntries.map(([k, v]) => (
            <div key={k} className="glass rounded-xl p-4">
              <div className="text-xs text-muted-foreground uppercase tracking-wider">{prettifyKey(k)}</div>
              <div className="mt-1 text-sm">{String(v)}</div>
            </div>
          ))}
        </div>
      )}
      <p className="text-xs text-muted-foreground">
        Things like <span className="text-foreground">tone</span>, <span className="text-foreground">humor</span>,
        {' '}<span className="text-foreground">how chatty</span>, <span className="text-foreground">pet peeves</span>…
        anything that helps your twin sound like you.
      </p>
    </section>
  );
}

function prettifyKey(key: string): string {
  // "tone_of_voice" → "Tone of voice", "humor" → "Humor"
  return key
    .replace(/_/g, " ")
    .replace(/\b\w/g, (c) => c.toUpperCase());
}

function formatAnswer(answer: any): React.ReactNode {
  // Arrays render as inline pills.
  // Strings that look like JSON arrays get parsed first (handles legacy
  // data that was stored as a JSON-encoded string).
  // Otherwise: plain text. Empty values render as a dash.
  let value: any = answer;

  if (typeof value === "string") {
    const trimmed = value.trim();
    if (
      (trimmed.startsWith("[") && trimmed.endsWith("]")) ||
      (trimmed.startsWith('["') && trimmed.endsWith('"]'))
    ) {
      try {
        const parsed = JSON.parse(trimmed);
        if (Array.isArray(parsed)) {
          value = parsed;
        }
      } catch {
        // Not valid JSON, just leave it as a string
      }
    }
  }

  if (Array.isArray(value)) {
    if (value.length === 0) return <span className="text-muted-foreground italic">—</span>;
    return (
      <div className="flex flex-wrap gap-1.5 mt-1">
        {value.map((item, i) => (
          <span
            key={i}
            className="inline-flex items-center px-2 py-0.5 rounded-full bg-primary/10 text-primary text-xs"
          >
            {String(item)}
          </span>
        ))}
      </div>
    );
  }
  if (value === null || value === undefined || value === "") {
    return <span className="text-muted-foreground italic">—</span>;
  }
  return String(value);
}

// -------- Answers section --------
//
// The questionnaire stored values as arbitrary shapes (text, number, JSON-encoded
// arrays). To make this friendly for editing, we treat everything as a list:
//   - A plain text answer is a list with one item.
//   - A JSON-array string is a list with N items.
//   - A real array is a list with N items.
//
// The user can add, edit, or remove items in the list. We save it as a string
// for single-item answers (so the answer shape stays stable for the LLM) and
// as a real array for multi-item answers.

function normalizeToList(answer: any): string[] {
  if (answer === null || answer === undefined || answer === "") return [];
  if (Array.isArray(answer)) {
    return answer.map((x) => String(x)).filter((s) => s.length > 0);
  }
  if (typeof answer === "string") {
    const trimmed = answer.trim();
    // Try to parse as JSON array first
    if (trimmed.startsWith("[") && trimmed.endsWith("]")) {
      try {
        const parsed = JSON.parse(trimmed);
        if (Array.isArray(parsed)) {
          return parsed.map((x) => String(x)).filter((s) => s.length > 0);
        }
      } catch {
        // fall through
      }
    }
    // Try to split on common delimiters: comma, semicolon, newline
    if (/[,\n;]/.test(trimmed)) {
      return trimmed
        .split(/[,\n;]/)
        .map((s) => s.trim().replace(/^["'\[]+|["'\],]+$/g, "").trim())
        .filter((s) => s.length > 0);
    }
    return [trimmed];
  }
  if (typeof answer === "number") return [String(answer)];
  return [String(answer)];
}

function denormalizeFromList(items: string[]): any {
  const cleaned = items.map((s) => s.trim()).filter((s) => s.length > 0);
  if (cleaned.length === 0) return "";
  if (cleaned.length === 1) return cleaned[0];
  return cleaned;
}

function AnswersSection({
  answers,
  onCommit,
  onDirty,
}: {
  answers: Record<string, Record<string, any>>;
  onCommit: (roundId: string, questionId: string, value: any) => Promise<void>;
  onDirty: (roundId: string, questionId: string) => void;
}) {
  return (
    <section className="space-y-3">
      <h2 className="text-lg font-semibold">Your answers</h2>
      <div className="space-y-4">
        {Object.entries(answers).map(([roundId, qs]) => (
          <AnswerGroup
            key={roundId}
            roundId={roundId}
            questions={qs}
            onCommit={onCommit}
            onDirty={onDirty}
          />
        ))}
      </div>
      <p className="text-xs text-muted-foreground">
        Edit anything. Single items stay as plain text; multiple items become a list. Click Save to apply your changes.
      </p>
    </section>
  );
}

function AnswerGroup({
  roundId,
  questions,
  onCommit,
  onDirty,
}: {
  roundId: string;
  questions: Record<string, any>;
  onCommit: (roundId: string, questionId: string, value: any) => Promise<void>;
  onDirty: (roundId: string, questionId: string) => void;
}) {
  // Own the draft state for all questions in this round. Edits stay local
  // until the user clicks Save. The Save button commits all dirty questions
  // and flags them in the parent's dirty-answers set.
  const [draft, setDraft] = useState<Record<string, string[]>>(() => {
    const init: Record<string, string[]> = {};
    for (const [qId, answer] of Object.entries(questions)) {
      init[qId] = normalizeToList(answer);
    }
    return init;
  });
  // Track which questions differ from their server value
  const [dirty, setDirty] = useState<Set<string>>(new Set());
  const [saving, setSaving] = useState(false);

  function setDraftValue(qId: string, next: string[]) {
    setDraft((d) => ({ ...d, [qId]: next }));
    setDirty((s) => {
      const next2 = new Set(s);
      next2.add(qId);
      return next2;
    });
  }

  async function saveAll() {
    if (dirty.size === 0) return;
    setSaving(true);
    try {
      for (const qId of dirty) {
        const items = draft[qId] || [];
        const value = denormalizeFromList(items);
        await onCommit(roundId, qId, value);
        onDirty(roundId, qId);
      }
      setDirty(new Set());
    } finally {
      setSaving(false);
    }
  }

  function discardAll() {
    // Revert to server values
    const reverted: Record<string, string[]> = {};
    for (const [qId, answer] of Object.entries(questions)) {
      reverted[qId] = normalizeToList(answer);
    }
    setDraft(reverted);
    setDirty(new Set());
  }

  return (
    <div className="glass rounded-2xl p-5 space-y-4">
      <div className="flex items-center justify-between">
        <h3 className="text-sm font-semibold text-foreground">{prettifyKey(roundId)}</h3>
        {dirty.size > 0 && (
          <div className="flex items-center gap-2">
            <button
              onClick={discardAll}
              disabled={saving}
              type="button"
              className="btn-ghost text-xs flex items-center gap-1"
            >
              <X className="w-3 h-3" />
              Cancel
            </button>
            <button
              onClick={saveAll}
              disabled={saving}
              className="btn-primary text-xs flex items-center gap-1"
              type="button"
            >
              {saving ? (
                <Loader2 className="w-3 h-3 animate-spin" />
              ) : (
                <Save className="w-3 h-3" />
              )}
              Save{dirty.size > 1 ? ` (${dirty.size})` : ""}
            </button>
          </div>
        )}
      </div>
      <div className="space-y-3">
        {Object.entries(questions).map(([qId, _answer]) => (
          <EditableAnswer
            key={qId}
            questionId={qId}
            value={draft[qId] || []}
            onChange={(next) => setDraftValue(qId, next)}
          />
        ))}
      </div>
    </div>
  );
}

function EditableAnswer({
  questionId,
  value,
  onChange,
}: {
  questionId: string;
  value: string[];
  onChange: (next: string[]) => void;
}) {
  // The parent (AnswerGroup) owns the draft state. We just render and bubble
  // changes up. No autosave — the parent's Save button commits everything.

  function updateItem(idx: number, newValue: string) {
    const next = value.slice();
    next[idx] = newValue;
    onChange(next);
  }

  function removeItem(idx: number) {
    onChange(value.filter((_, i) => i !== idx));
  }

  function addItem() {
    onChange([...value, ""]);
  }

  return (
    <div className="space-y-1.5">
      <div className="text-xs font-medium text-muted-foreground">{prettifyKey(questionId)}</div>
      <div className="flex flex-wrap gap-1.5">
        {value.length === 0 ? (
          <span className="text-sm text-muted-foreground italic">No answer yet</span>
        ) : (
          value.map((item, i) => (
            <div
              key={i}
              className="group inline-flex items-center gap-1 pl-2.5 pr-1 py-1 rounded-full bg-primary/10 text-primary text-sm"
            >
              <input
                value={item}
                onChange={(e) => updateItem(i, e.target.value)}
                className="bg-transparent border-none outline-none text-primary text-sm w-auto min-w-[2ch]"
                style={{ width: `${Math.max(item.length, 2)}ch` }}
                placeholder="empty"
              />
              <button
                onClick={() => removeItem(i)}
                className="text-primary/60 hover:text-red-400 p-0.5 rounded-full"
                title="Remove"
              >
                <X className="w-3 h-3" />
              </button>
            </div>
          ))
        )}
        <button
          onClick={addItem}
          type="button"
          className="inline-flex items-center gap-1 px-2.5 py-1 rounded-full text-xs bg-primary/20 text-primary hover:bg-primary/30"
          title="Add a new entry"
        >
          <Plus className="w-3 h-3" />
          Add
        </button>
      </div>
    </div>
  );
}

function TraitCard({
  name,
  value,
  onValueChange,
  onRemove,
}: {
  name: string;
  value: any;
  onValueChange: (v: any) => void;
  onRemove: () => void;
}) {
  const placeholder = smartPlaceholder(name);
  const commitTimerRef = useRef<ReturnType<typeof setTimeout> | null>(null);

  // Determine the value's shape and render accordingly:
  // 1. Complex object → render each top-level key as a labeled pill, with
  //    nested values shown inline (e.g. "openness: 3", "tone: casual")
  // 2. Simple value (string | number | array | null) → list of editable pills

  if (isComplexObject(value)) {
    return <ObjectTraitCard
      name={name}
      value={value}
      onValueChange={onValueChange}
      onRemove={onRemove}
    />;
  }

  // Otherwise: render as a list of pills (same UX as the answers section).
  const items = normalizeToList(value);

  function commit(next: string[]) {
    onValueChange(denormalizeFromList(next));
  }

  function commitDebounced(next: string[]) {
    if (commitTimerRef.current) clearTimeout(commitTimerRef.current);
    commitTimerRef.current = setTimeout(() => commit(next), 400);
  }

  function updateItem(idx: number, newValue: string) {
    const next = items.slice();
    next[idx] = newValue;
    commitDebounced(next);
  }

  function removeItem(idx: number) {
    if (commitTimerRef.current) clearTimeout(commitTimerRef.current);
    const next = items.filter((_, i) => i !== idx);
    commit(next);
  }

  function addItem() {
    if (commitTimerRef.current) clearTimeout(commitTimerRef.current);
    const next = [...items, ""];
    commit(next);
  }

  return (
    <div className="glass rounded-2xl p-4 group">
      <div className="flex items-start gap-3">
        <div className="flex-1 space-y-2">
          <div className="text-sm font-medium text-foreground">{prettifyKey(name)}</div>
          <div className="flex flex-wrap gap-1.5">
            {items.length === 0 ? (
              <span className="text-sm text-muted-foreground italic">Empty</span>
            ) : (
              items.map((item, i) => (
                <div
                  key={i}
                  className="group inline-flex items-center gap-1 pl-2.5 pr-1 py-1 rounded-full bg-primary/10 text-primary text-sm"
                >
                  <input
                    value={item}
                    onChange={(e) => updateItem(i, e.target.value)}
                    className="bg-transparent border-none outline-none text-primary text-sm w-auto min-w-[2ch]"
                    style={{ width: `${Math.max(item.length, 2)}ch` }}
                    placeholder={placeholder}
                  />
                  <button
                    onClick={() => removeItem(i)}
                    className="text-primary/60 hover:text-red-400 p-0.5 rounded-full"
                    title="Remove"
                  >
                    <X className="w-3 h-3" />
                  </button>
                </div>
              ))
            )}
            <button
              onClick={addItem}
              type="button"
              className="inline-flex items-center gap-1 px-2.5 py-1 rounded-full text-xs bg-primary/20 text-primary hover:bg-primary/30"
              title="Add a new value"
            >
              <Plus className="w-3 h-3" />
              Add
            </button>
          </div>
        </div>
        <button
          onClick={onRemove}
          className="text-muted-foreground hover:text-red-400 p-2 -mt-1 -mr-1 opacity-60 group-hover:opacity-100 transition-opacity"
          title="Remove this trait"
        >
          <Trash2 className="w-4 h-4" />
        </button>
      </div>
    </div>
  );
}

// -------- Object-shaped trait card --------
//
// Used when the trait value is a JSON object (not a string, array, or number).
// We render each top-level key as its own labeled pill showing key: value.
// The user can edit the value inline. Nested values are shown comma-separated
// (e.g. "peaks: the weekend, saturdays").

function isComplexObject(v: any): boolean {
  return v !== null && v !== undefined &&
    typeof v === "object" && !Array.isArray(v);
}

function formatObjectValue(v: any): string {
  if (v === null || v === undefined) return "";
  if (typeof v === "string") return v;
  if (typeof v === "number" || typeof v === "boolean") return String(v);
  if (Array.isArray(v)) return v.map((x) => String(x)).join(", ");
  if (typeof v === "object") {
    // nested object → render as "k1: v1, k2: v2"
    return Object.entries(v).map(([k, val]) => `${k}: ${formatObjectValue(val)}`).join(", ");
  }
  return String(v);
}

function ObjectTraitCard({
  name,
  value,
  onValueChange,
  onRemove,
}: {
  name: string;
  value: Record<string, any>;
  onValueChange: (v: any) => void;
  onRemove: () => void;
}) {
  const [newKey, setNewKey] = useState("");
  const [newValue, setNewValue] = useState("");

  function setValue(key: string, newVal: string) {
    onValueChange({ ...value, [key]: newVal });
  }

  function removeField(key: string) {
    const next = { ...value };
    delete next[key];
    onValueChange(next);
  }

  function addField() {
    const kk = newKey.trim();
    if (!kk || kk in value) return;
    onValueChange({ ...value, [kk]: newValue.trim() });
    setNewKey("");
    setNewValue("");
  }

  return (
    <div className="glass rounded-2xl p-4 group">
      <div className="flex items-start gap-3">
        <div className="flex-1 space-y-2">
          <div className="text-sm font-medium text-foreground">{prettifyKey(name)}</div>
          <div className="flex flex-wrap gap-1.5">
            {Object.entries(value).map(([k, v]) => {
              const display = formatObjectValue(v);
              return (
                <div
                  key={k}
                  className="group inline-flex items-center gap-1 pl-2.5 pr-1 py-1 rounded-full bg-primary/10 text-primary text-sm"
                  title={`${k}: ${display}`}
                >
                  <span className="text-primary/60 font-medium select-none">{prettifyKey(k)}:</span>
                  <input
                    value={display}
                    onChange={(e) => setValue(k, e.target.value)}
                    className="bg-transparent border-none outline-none text-primary text-sm w-auto min-w-[2ch]"
                    style={{ width: `${Math.max(display.length, 2)}ch` }}
                    placeholder="…"
                  />
                  <button
                    onClick={() => removeField(k)}
                    className="text-primary/60 hover:text-red-400 p-0.5 rounded-full"
                    title={`Remove ${prettifyKey(k)}`}
                  >
                    <X className="w-3 h-3" />
                  </button>
                </div>
              );
            })}
            <div className="inline-flex items-center gap-1">
              <input
                value={newKey}
                onChange={(e) => setNewKey(e.target.value)}
                placeholder="name"
                className="px-2.5 py-1 rounded-full border border-dashed border-border text-sm bg-transparent w-20 focus:w-32 transition-all focus:border-primary focus:outline-none"
              />
              <span className="text-muted-foreground text-sm">:</span>
              <input
                value={newValue}
                onChange={(e) => setNewValue(e.target.value)}
                onKeyDown={(e) => {
                  if (e.key === "Enter") {
                    e.preventDefault();
                    addField();
                  }
                }}
                placeholder="value"
                className="px-2.5 py-1 rounded-full border border-dashed border-border text-sm bg-transparent w-20 focus:w-32 transition-all focus:border-primary focus:outline-none"
              />
            </div>
          </div>
        </div>
        <button
          onClick={onRemove}
          className="text-muted-foreground hover:text-red-400 p-2 -mt-1 -mr-1 opacity-60 group-hover:opacity-100 transition-opacity"
          title="Remove this trait"
        >
          <Trash2 className="w-4 h-4" />
        </button>
      </div>
    </div>
  );
}

function smartPlaceholder(name: string): string {
  const n = name.toLowerCase();
  if (n.includes("humor")) return "e.g. dry, witty, dad jokes";
  if (n.includes("tone")) return "e.g. casual, formal, warm";
  if (n.includes("chatty") || n.includes("verbose") || n.includes("length")) {
    return "e.g. concise, detailed, only when asked";
  }
  if (n.includes("patience") || n.includes("patiant")) return "e.g. high, low, depends on topic";
  if (n.includes("energy") || n.includes("enthusiasm")) return "e.g. calm, energetic, mellow";
  if (n.includes("loyalty") || n.includes("friendship")) return "e.g. ride-or-die, honest, supportive";
  if (n.includes("freedom") || n.includes("independence")) return "e.g. values alone time, needs people";
  if (n.includes("health") || n.includes("fitness")) return "e.g. gym rat, runner, home cook";
  if (n.includes("money") || n.includes("finance")) return "e.g. saver, spender, investor";
  if (n.includes("family")) return "e.g. close-knit, distant, big family";
  if (n.includes("work") || n.includes("career")) return "e.g. ambitious, balanced, 9-to-5";
  return "Describe it in a few words";
}

// ============================================================================
// Drift Timeline — v1.2: shows the audit trail of persona changes from
// negative feedback. Each entry is a JSON patch that the LLM proposed
// (e.g. {"communication_style": {"humor": "more dry"}}).
// Users can review each change and revert if it was a mistake.
// ============================================================================

type LearningSignal = {
  type: string;
  user_text: string;
  twin_text: string;
  feedback: string;
  patch: Record<string, any>;
  at: string;
};

function DriftTimelineSection() {
  const [signals, setSignals] = useState<LearningSignal[]>([]);
  const [loading, setLoading] = useState(true);
  const [reverting, setReverting] = useState<number | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [expanded, setExpanded] = useState<Record<number, boolean>>({});

  useEffect(() => {
    loadSignals();
  }, []);

  async function loadSignals() {
    setLoading(true);
    try {
      const data = await api<{ total: number; signals: LearningSignal[] }>(
        "/api/settings/persona/learning-history"
      );
      setSignals(data.signals);
      setError(null);
    } catch (e: any) {
      // 404 means no twin yet — that's fine, show empty state
      if (e.status === 404) {
        setSignals([]);
      } else {
        setError(e.message || "Failed to load learning history");
      }
    } finally {
      setLoading(false);
    }
  }

  async function revert(index: number) {
    if (!confirm("Revert this persona change? The patch will be removed from history, but you'll need to click 'Regenerate persona' for the prompt to actually reflect the rewind.")) {
      return;
    }
    setReverting(index);
    try {
      await apiPost(`/api/settings/persona/learning-history/${index}/revert`, {});
      // Reload to show the new state
      await loadSignals();
    } catch (e: any) {
      setError(e.message || "Failed to revert");
    } finally {
      setReverting(null);
    }
  }

  function toggleExpand(index: number) {
    setExpanded((prev) => ({ ...prev, [index]: !prev[index] }));
  }

  function formatPatch(patch: Record<string, any>): string {
    return Object.entries(patch)
      .map(([key, value]) => {
        const v = typeof value === "object" && value !== null ? JSON.stringify(value) : String(value);
        return `  ${key} → ${v}`;
      })
      .join("\n");
  }

  function formatDate(iso: string): string {
    if (!iso) return "";
    const d = new Date(iso);
    return d.toLocaleString(undefined, {
      month: "short",
      day: "numeric",
      hour: "numeric",
      minute: "2-digit",
    });
  }

  if (loading) {
    return (
      <div className="rounded-2xl border border-zinc-800 bg-zinc-900/40 p-6">
        <h2 className="text-lg font-semibold text-zinc-100 mb-3">Persona drift</h2>
        <div className="flex items-center gap-2 text-sm text-zinc-400">
          <Loader2 className="w-4 h-4 animate-spin" />
          Loading...
        </div>
      </div>
    );
  }

  if (signals.length === 0) {
    return (
      <div className="rounded-2xl border border-zinc-800 bg-zinc-900/40 p-6">
        <h2 className="text-lg font-semibold text-zinc-100 mb-2">Persona drift</h2>
        <p className="text-sm text-zinc-400">
          No persona changes yet. When you rate a reply with "not me" and explain why,
          your twin will learn — and the change will show up here for review.
        </p>
      </div>
    );
  }

  return (
    <div className="rounded-2xl border border-zinc-800 bg-zinc-900/40 p-6">
      <div className="flex items-baseline justify-between mb-3">
        <div>
          <h2 className="text-lg font-semibold text-zinc-100">Persona drift</h2>
          <p className="text-xs text-zinc-500 mt-1">
            {signals.length} change{signals.length === 1 ? "" : "s"} from feedback. Click any to see the diff.
          </p>
        </div>
      </div>

      {error && (
        <div className="text-sm text-red-400 mb-3">{error}</div>
      )}

      <div className="space-y-2">
        {signals.map((s, idx) => {
          const isExpanded = expanded[idx];
          const patchLines = Object.keys(s.patch || {}).length;
          return (
            <div
              key={idx}
              className="rounded-lg border border-zinc-800 bg-zinc-950/40 overflow-hidden"
            >
              <button
                onClick={() => toggleExpand(idx)}
                className="w-full px-4 py-3 text-left flex items-start gap-3 hover:bg-zinc-900/60"
              >
                <span className="text-zinc-500 text-xs mt-0.5 shrink-0 w-24">
                  {formatDate(s.at)}
                </span>
                <div className="flex-1 min-w-0">
                  <div className="text-sm text-zinc-200 line-clamp-1">
                    &ldquo;{s.feedback || "(no feedback text)"}&rdquo;
                  </div>
                  <div className="text-xs text-zinc-500 mt-1">
                    {patchLines} field{patchLines === 1 ? "" : "s"} changed
                  </div>
                </div>
                <span className="text-zinc-500 text-xs shrink-0">
                  {isExpanded ? "▾" : "▸"}
                </span>
              </button>

              {isExpanded && (
                <div className="border-t border-zinc-800 px-4 py-3 space-y-3 text-sm">
                  <div>
                    <div className="text-xs text-zinc-500 mb-1">You said:</div>
                    <div className="text-zinc-300 italic">&ldquo;{s.user_text}&rdquo;</div>
                  </div>
                  <div>
                    <div className="text-xs text-zinc-500 mb-1">Twin replied:</div>
                    <div className="text-zinc-400 italic">&ldquo;{s.twin_text}&rdquo;</div>
                  </div>
                  <div>
                    <div className="text-xs text-zinc-500 mb-1">Your feedback:</div>
                    <div className="text-zinc-300 italic">&ldquo;{s.feedback}&rdquo;</div>
                  </div>
                  <div>
                    <div className="text-xs text-zinc-500 mb-1">Persona patch applied:</div>
                    <pre className="text-xs text-zinc-300 bg-zinc-900 rounded p-2 overflow-x-auto">
                      {formatPatch(s.patch)}
                    </pre>
                  </div>
                  <div className="flex justify-end pt-2">
                    <button
                      onClick={() => revert(idx)}
                      disabled={reverting === idx}
                      className="inline-flex items-center gap-1.5 px-3 py-1.5 text-xs rounded-md bg-zinc-800 hover:bg-zinc-700 text-zinc-200 disabled:opacity-50"
                    >
                      {reverting === idx ? (
                        <>
                          <Loader2 className="w-3 h-3 animate-spin" /> Reverting...
                        </>
                      ) : (
                        <>↺ Revert this change</>
                      )}
                    </button>
                  </div>
                </div>
              )}
            </div>
          );
        })}
      </div>
    </div>
  );
}
