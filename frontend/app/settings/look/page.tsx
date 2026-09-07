"use client";

import { useEffect, useState } from "react";
import { api } from "../../../api-client";
import { Loader2, Image as ImageIcon, Sparkles, Trash2, AlertTriangle, Check } from "lucide-react";

type LookOptions = {
  gender_presentations: string[];
  age_ranges: string[];
  style_vibes: string[];
  regen_daily_cap: number;
};

type LookCurrent = {
  has_look: boolean;
  style_prompt?: string | null;
  chosen_at?: string | null;
  image_base64?: string | null;
  image_mime?: string;
};

type LookCandidate = {
  index: number;
  asset_id: string;
  image_base64: string;
  image_mime: string;
};

type LookGenerateResponse = {
  candidates: LookCandidate[];
  style_prompt: string;
  regens_remaining_today: number;
};

const GENDER_LABELS: Record<string, string> = {
  woman: "👩 Woman",
  man: "👨 Man",
  "non-binary": "🧑 Non-binary",
};
const STYLE_LABELS: Record<string, string> = {
  "casual and warm": "☕ Casual & warm",
  "polished and professional": "💼 Polished & pro",
  "creative and a little weird": "🎨 Creative & weird",
  "athletic and outdoorsy": "🥾 Athletic & outdoorsy",
  "classic and understated": "🕊️ Classic & understated",
  "bold and expressive": "🔥 Bold & expressive",
};

export default function LookPage() {
  const [options, setOptions] = useState<LookOptions | null>(null);
  const [current, setCurrent] = useState<LookCurrent | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);

  // Picker state
  const [gender, setGender] = useState<string | null>(null);
  const [ageRange, setAgeRange] = useState<string | null>(null);
  const [styleVibe, setStyleVibe] = useState<string | null>(null);
  const [freeText, setFreeText] = useState("");

  // Grid state
  const [candidates, setCandidates] = useState<LookCandidate[] | null>(null);
  const [regensRemaining, setRegensRemaining] = useState<number | null>(null);
  const [generating, setGenerating] = useState(false);
  const [pickingId, setPickingId] = useState<string | null>(null);
  const [clearing, setClearing] = useState(false);

  useEffect(() => {
    (async () => {
      try {
        const [opts, cur] = await Promise.all([
          api<LookOptions>("/api/look/options"),
          api<LookCurrent>("/api/look/current"),
        ]);
        setOptions(opts);
        setCurrent(cur);
      } catch (e: any) {
        setError(e.message);
      } finally {
        setLoading(false);
      }
    })();
  }, []);

  async function generate() {
    if (!gender || !ageRange || !styleVibe) return;
    setGenerating(true);
    setError(null);
    setCandidates(null);
    try {
      const res = await api<LookGenerateResponse>("/api/look/generate", {
        method: "POST",
        body: JSON.stringify({
          gender_presentation: gender,
          age_range: ageRange,
          style_vibe: styleVibe,
          free_text: freeText,
        }),
      });
      setCandidates(res.candidates);
      setRegensRemaining(res.regens_remaining_today);
    } catch (e: any) {
      setError(e.message);
    } finally {
      setGenerating(false);
    }
  }

  async function pick(c: LookCandidate) {
    setPickingId(c.asset_id);
    setError(null);
    try {
      const cur = await api<LookCurrent>("/api/look/pick", {
        method: "POST",
        body: JSON.stringify({ asset_id: c.asset_id }),
      });
      setCurrent(cur);
      setCandidates(null);
    } catch (e: any) {
      setError(e.message);
    } finally {
      setPickingId(null);
    }
  }

  async function clear() {
    if (!confirm("Clear your look? Image gen will fall back to no-reference. You can re-pick any time.")) return;
    setClearing(true);
    setError(null);
    try {
      await api("/api/look/clear", { method: "POST" });
      setCurrent({ has_look: false });
      setCandidates(null);
    } catch (e: any) {
      setError(e.message);
    } finally {
      setClearing(false);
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
    <div className="space-y-10">
      <header>
        <h1 className="text-3xl font-bold">Look</h1>
        <p className="text-muted-foreground mt-1">
          Your twin's face. Once you pick, every image your twin sends will look like this.
        </p>
        <div className="mt-3 p-3 rounded-md bg-amber-500/10 border border-amber-500/20 text-amber-700 dark:text-amber-300 text-sm flex gap-2">
          <AlertTriangle className="w-4 h-4 flex-shrink-0 mt-0.5" />
          <div>
            <strong>AI-generated.</strong> The images are synthesized by MiniMax's
            image-01 model. They do not depict a real person. Your chosen look is
            private to your account.
          </div>
        </div>
      </header>

      {error && (
        <div className="p-3 rounded-md bg-red-500/10 border border-red-500/20 text-red-400 text-sm">
          {error}
        </div>
      )}

      {/* Current look */}
      {current?.has_look && current.image_base64 && (
        <section className="space-y-3">
          <h2 className="text-xl font-semibold">Current look</h2>
          <div className="glass rounded-2xl p-5 space-y-4">
            <img
              src={`data:${current.image_mime};base64,${current.image_base64}`}
              alt="Your twin's current look"
              className="w-full max-w-md rounded-xl mx-auto"
            />
            {current.style_prompt && (
              <p className="text-xs text-muted-foreground italic text-center">
                "{current.style_prompt}"
              </p>
            )}
            {current.chosen_at && (
              <p className="text-xs text-muted-foreground text-center">
                Chosen: {new Date(current.chosen_at).toLocaleDateString()}
              </p>
            )}
            <div className="flex gap-2 justify-center pt-2">
              <button
                onClick={() => {
                  setGender(null);
                  setAgeRange(null);
                  setStyleVibe(null);
                  setCandidates(null);
                  document.getElementById("picker")?.scrollIntoView({ behavior: "smooth" });
                }}
                className="px-4 py-2 rounded-md bg-primary/10 text-primary hover:bg-primary/20 text-sm flex items-center gap-2"
              >
                <Sparkles className="w-4 h-4" />
                Generate new look
              </button>
              <button
                onClick={clear}
                disabled={clearing}
                className="px-4 py-2 rounded-md bg-red-500/10 text-red-500 hover:bg-red-500/20 text-sm flex items-center gap-2"
              >
                {clearing ? <Loader2 className="w-4 h-4 animate-spin" /> : <Trash2 className="w-4 h-4" />}
                Clear look
              </button>
            </div>
          </div>
        </section>
      )}

      {/* Picker */}
      {!current?.has_look && options && !candidates && (
        <section id="picker" className="space-y-6">
          <h2 className="text-xl font-semibold">Pick a look</h2>
          <p className="text-sm text-muted-foreground">
            Three quick choices. The model generates 4 faces from your picks; you pick the one that feels right.
          </p>

          {/* Gender */}
          <div className="space-y-2">
            <label className="text-sm font-medium">How I present</label>
            <div className="flex flex-wrap gap-2">
              {options.gender_presentations.map((g) => (
                <button
                  key={g}
                  onClick={() => setGender(g)}
                  className={`px-4 py-2 rounded-full text-sm border transition-colors ${
                    gender === g
                      ? "bg-primary text-primary-foreground border-primary"
                      : "bg-muted/30 hover:bg-muted/50 border-border"
                  }`}
                >
                  {GENDER_LABELS[g] || g}
                </button>
              ))}
            </div>
          </div>

          {/* Age */}
          <div className="space-y-2">
            <label className="text-sm font-medium">Age range</label>
            <div className="flex flex-wrap gap-2">
              {options.age_ranges.map((a) => (
                <button
                  key={a}
                  onClick={() => setAgeRange(a)}
                  className={`px-4 py-2 rounded-full text-sm border transition-colors ${
                    ageRange === a
                      ? "bg-primary text-primary-foreground border-primary"
                      : "bg-muted/30 hover:bg-muted/50 border-border"
                  }`}
                >
                  {a}
                </button>
              ))}
            </div>
          </div>

          {/* Style */}
          <div className="space-y-2">
            <label className="text-sm font-medium">Style vibe</label>
            <div className="grid sm:grid-cols-2 gap-2">
              {options.style_vibes.map((s) => (
                <button
                  key={s}
                  onClick={() => setStyleVibe(s)}
                  className={`px-4 py-3 rounded-md text-sm border text-left transition-colors ${
                    styleVibe === s
                      ? "bg-primary/10 border-primary text-primary"
                      : "bg-muted/30 hover:bg-muted/50 border-border"
                  }`}
                >
                  {STYLE_LABELS[s] || s}
                </button>
              ))}
            </div>
          </div>

          {/* Free text (optional) */}
          <div className="space-y-2">
            <label className="text-sm font-medium">Anything else? (optional)</label>
            <input
              type="text"
              value={freeText}
              onChange={(e) => setFreeText(e.target.value)}
              maxLength={200}
              placeholder="e.g. bright red hair, glasses, always smiling"
              className="w-full px-3 py-2 rounded-md bg-muted/30 border border-border text-sm focus:outline-none focus:ring-2 focus:ring-primary/50"
            />
            <p className="text-xs text-muted-foreground">
              {freeText.length}/200
            </p>
          </div>

          <button
            onClick={generate}
            disabled={!gender || !ageRange || !styleVibe || generating}
            className="w-full sm:w-auto px-6 py-3 rounded-md bg-primary text-primary-foreground hover:bg-primary/90 disabled:opacity-50 disabled:cursor-not-allowed text-sm font-medium flex items-center justify-center gap-2"
          >
            {generating ? <Loader2 className="w-4 h-4 animate-spin" /> : <Sparkles className="w-4 h-4" />}
            {generating ? "Generating 4 faces..." : "Generate 4 faces"}
          </button>
        </section>
      )}

      {/* Grid */}
      {candidates && (
        <section className="space-y-4">
          <h2 className="text-xl font-semibold">Pick one</h2>
          <p className="text-sm text-muted-foreground">
            {regensRemaining !== null && regensRemaining > 0
              ? `${regensRemaining} regenerations left today.`
              : "0 regenerations left today — pick from these."}
          </p>
          <div className="grid grid-cols-2 gap-3">
            {candidates.map((c) => (
              <div key={c.asset_id} className="space-y-2">
                <img
                  src={`data:${c.image_mime};base64,${c.image_base64}`}
                  alt={`Option ${String.fromCharCode(65 + c.index)}`}
                  className="w-full rounded-xl"
                />
                <button
                  onClick={() => pick(c)}
                  disabled={pickingId === c.asset_id}
                  className="w-full px-3 py-2 rounded-md bg-primary text-primary-foreground hover:bg-primary/90 text-sm flex items-center justify-center gap-2"
                >
                  {pickingId === c.asset_id ? (
                    <Loader2 className="w-3 h-3 animate-spin" />
                  ) : (
                    <Check className="w-3 h-3" />
                  )}
                  Pick {String.fromCharCode(65 + c.index)}
                </button>
              </div>
            ))}
          </div>
          <div className="flex gap-2 justify-center pt-2">
            {regensRemaining !== null && regensRemaining > 0 && (
              <button
                onClick={generate}
                disabled={generating}
                className="px-4 py-2 rounded-md bg-muted hover:bg-muted/70 text-sm flex items-center gap-2"
              >
                {generating ? <Loader2 className="w-4 h-4 animate-spin" /> : <Sparkles className="w-4 h-4" />}
                Generate another set
              </button>
            )}
            <button
              onClick={() => {
                setCandidates(null);
                setGender(null);
                setAgeRange(null);
                setStyleVibe(null);
                setFreeText("");
              }}
              className="px-4 py-2 rounded-md bg-muted hover:bg-muted/70 text-sm"
            >
              Start over
            </button>
          </div>
        </section>
      )}
    </div>
  );
}
