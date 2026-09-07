"use client";

import { useState, useEffect } from "react";
import { motion, AnimatePresence } from "framer-motion";
import { ArrowLeft, ArrowRight, Loader2, Mic, Volume2, Check, UserPlus, Sparkles, AlertCircle } from "lucide-react";
import Link from "next/link";
import { useRouter } from "next/navigation";
import { useAuth } from "../auth-context";
import { api } from "../api-client";

// -------- Types matching the backend API --------
type QuestionType = "text" | "textarea" | "choice" | "scale";
type Question = {
  id: string;
  prompt: string;
  type: QuestionType;
  options?: string[];
  min?: number;
  max?: number;
  labels?: string[];
  required?: boolean;
};
type Round = {
  id: string;
  title: string;
  description: string;
  questions: Question[];
};
type Questionnaire = {
  version: string;
  estimated_minutes: number;
  rounds: Round[];
};
type Voice = {
  id: string;
  name: string;
  gender: "male" | "female";
  f0: number;
};

// -------- Steps --------
const STEPS = ["questionnaire", "voice", "telegram", "look", "account", "done"] as const;
type Step = (typeof STEPS)[number];

// api client is now in /api-client (shared)

export default function OnboardingPage() {
  const router = useRouter();
  const { user, refresh } = useAuth();
  const [step, setStep] = useState<Step>("questionnaire");
  const [userId, setUserId] = useState<string | null>(null);
  const [twinId, setTwinId] = useState<string | null>(null);
  const [questionnaire, setQuestionnaire] = useState<Questionnaire | null>(null);
  const [answers, setAnswers] = useState<Record<string, Record<string, any>>>({});
  const [twinName, setTwinName] = useState("Twin");
  const [voices, setVoices] = useState<Voice[]>([]);
  const [selectedVoice, setSelectedVoice] = useState<Voice | null>(null);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState<string | null>(null);

  // Load questionnaire and start onboarding on mount
  useEffect(() => {
    (async () => {
      try {
        setLoading(true);
        const [q, v] = await Promise.all([
          api<Questionnaire>("/api/onboarding/questionnaire"),
          api<Voice[]>("/api/onboarding/voices"),
        ]);
        setQuestionnaire(q);
        setVoices(v);
        // If already logged in, reuse the existing user; otherwise start fresh
        if (user) {
          setUserId(user.id);
        } else {
          const start = await api<{ user_id: string }>("/api/onboarding/start", {
            method: "POST",
            body: JSON.stringify({ email: null }),
          });
          setUserId(start.user_id);
        }
      } catch (e: any) {
        setError(e.message || "Failed to load");
      } finally {
        setLoading(false);
      }
    })();
  }, [user]);

  // -------- Handlers --------
  async function submitQuestionnaire() {
    if (!userId || !questionnaire) return;
    setLoading(true);
    setError(null);
    try {
      const res = await api<{ twin_id: string }>("/api/onboarding/questionnaire", {
        method: "POST",
        body: JSON.stringify({ user_id: userId, answers, twin_name: twinName }),
      });
      setTwinId(res.twin_id);
      setStep("voice");
    } catch (e: any) {
      setError(e.message);
    } finally {
      setLoading(false);
    }
  }

  async function selectVoice(voice: Voice) {
    if (!userId) return;
    setSelectedVoice(voice);
    setLoading(true);
    try {
      await api("/api/onboarding/voice", {
        method: "POST",
        body: JSON.stringify({
          user_id: userId,
          voice_id: voice.id,
          voice_name: voice.name,
        }),
      });
    } catch (e: any) {
      setError(e.message);
    } finally {
      setLoading(false);
    }
  }

  async function connectTelegram() {
    if (!userId) return;
    // In a real app, this would use the Telegram Login Widget.
    // For local dev, prompt for the test Telegram user ID.
    const tgIdRaw = prompt("Enter your Telegram user ID (or send /start to the bot first to register)");
    if (!tgIdRaw) return;
    setLoading(true);
    try {
      const res = await api<{ bot_username: string; twin_id: string }>(
        "/api/onboarding/telegram/connect",
        {
          method: "POST",
          body: JSON.stringify({
            user_id: userId,
            telegram_id: parseInt(tgIdRaw, 10),
          }),
        }
      );
      setTwinId(res.twin_id);
      // If user is already logged in (came back to redo onboarding), skip
      // account creation. Otherwise, advance to the account creation step.
      if (user) {
        setStep("done");
      } else {
        setStep("account");
      }
    } catch (e: any) {
      setError(e.message);
    } finally {
      setLoading(false);
    }
  }

  async function skipTelegram() {
    // Just go to the account step. Telegram can be linked later from /settings/profile.
    setStep("account");
  }

  async function createAccount(form: { email: string; password: string; name: string }) {
    if (!userId) return;
    setLoading(true);
    setError(null);
    try {
      // Use complete-account endpoint to attach email/password to the existing user
      await api("/api/auth/complete-account", {
        method: "POST",
        body: JSON.stringify({ user_id: userId, ...form }),
      });
      await refresh();
      setStep("done");
    } catch (e: any) {
      setError(e.message);
    } finally {
      setLoading(false);
    }
  }

  if (loading && !questionnaire) {
    return (
      <Center>
        <Loader2 className="w-8 h-8 animate-spin text-primary" />
      </Center>
    );
  }
  if (error) {
    return (
      <Center>
        <div className="text-center space-y-4">
          <p className="text-red-400">⚠️ {error}</p>
          <button onClick={() => location.reload()} className="btn-ghost">
            Retry
          </button>
        </div>
      </Center>
    );
  }
  if (!questionnaire) return null;

  // -------- Render --------
  return (
    <main className="min-h-screen px-6 py-10">
      <div className="max-w-2xl mx-auto">
        {/* Progress */}
        <Progress step={step} />

        <AnimatePresence mode="wait">
          {step === "questionnaire" && (
            <motion.div
              key="q"
              initial={{ opacity: 0, y: 10 }}
              animate={{ opacity: 1, y: 0 }}
              exit={{ opacity: 0, y: -10 }}
            >
              <QuestionnaireFlow
                questionnaire={questionnaire}
                answers={answers}
                setAnswers={setAnswers}
                twinName={twinName}
                setTwinName={setTwinName}
                onDone={submitQuestionnaire}
                loading={loading}
              />
            </motion.div>
          )}
          {step === "voice" && (
            <motion.div
              key="v"
              initial={{ opacity: 0, y: 10 }}
              animate={{ opacity: 1, y: 0 }}
              exit={{ opacity: 0, y: -10 }}
            >
              <VoicePicker
                voices={voices}
                selected={selectedVoice}
                onSelect={selectVoice}
                onContinue={() => setStep("telegram")}
                onBack={() => setStep("questionnaire")}
                loading={loading}
              />
            </motion.div>
          )}
          {step === "telegram" && (
            <motion.div
              key="c"
              initial={{ opacity: 0, y: 10 }}
              animate={{ opacity: 1, y: 0 }}
              exit={{ opacity: 0, y: -10 }}
            >
              <TelegramConnect
                onConnect={connectTelegram}
                onSkip={skipTelegram}
                onBack={() => setStep("voice")}
                loading={loading}
              />
            </motion.div>
          )}
          {step === "look" && (
            <motion.div
              key="l"
              initial={{ opacity: 0, y: 10 }}
              animate={{ opacity: 1, y: 0 }}
              exit={{ opacity: 0, y: -10 }}
            >
              <LookPicker
                onContinue={() => setStep("account")}
                onBack={() => setStep("telegram")}
              />
            </motion.div>
          )}
          {step === "account" && (
            <motion.div
              key="a"
              initial={{ opacity: 0, y: 10 }}
              animate={{ opacity: 1, y: 0 }}
              exit={{ opacity: 0, y: -10 }}
            >
              <CreateAccount
                defaultName={user?.name || ""}
                onCreate={createAccount}
                onBack={() => setStep("look")}
                loading={loading}
                error={error}
              />
            </motion.div>
          )}
          {step === "done" && (
            <motion.div
              key="d"
              initial={{ opacity: 0, scale: 0.95 }}
              animate={{ opacity: 1, scale: 1 }}
            >
              <Done onContinue={() => router.push("/settings/profile")} />
            </motion.div>
          )}
        </AnimatePresence>
      </div>
    </main>
  );
}

// -------- Sub-views --------
function Progress({ step }: { step: Step }) {
  const idx = STEPS.indexOf(step);
  const labels = ["Questionnaire", "Voice", "Telegram", "Look", "Account", "Done"];
  return (
    <div className="mb-12">
      <div className="flex items-center justify-between mb-3">
        {STEPS.map((s, i) => (
          <div key={s} className="flex items-center gap-2">
            <div
              className={`w-8 h-8 rounded-full flex items-center justify-center text-sm font-medium border-2 transition-all
                ${i < idx ? "bg-primary border-primary text-primary-foreground" : ""}
                ${i === idx ? "border-primary text-primary" : ""}
                ${i > idx ? "border-border text-muted-foreground" : ""}`}
            >
              {i < idx ? <Check className="w-4 h-4" /> : i + 1}
            </div>
            <span
              className={`text-sm hidden sm:inline ${
                i === idx ? "text-foreground" : "text-muted-foreground"
              }`}
            >
              {labels[i]}
            </span>
          </div>
        ))}
      </div>
      <div className="h-1 bg-muted rounded-full overflow-hidden">
        <motion.div
          className="h-full bg-primary"
          initial={{ width: 0 }}
          animate={{ width: `${((idx + 1) / STEPS.length) * 100}%` }}
        />
      </div>
    </div>
  );
}

function QuestionnaireFlow({
  questionnaire,
  answers,
  setAnswers,
  twinName,
  setTwinName,
  onDone,
  loading,
}: {
  questionnaire: Questionnaire;
  answers: Record<string, Record<string, any>>;
  setAnswers: (a: Record<string, Record<string, any>>) => void;
  twinName: string;
  setTwinName: (n: string) => void;
  onDone: () => void;
  loading: boolean;
}) {
  const [roundIdx, setRoundIdx] = useState(0);
  const [qIdx, setQIdx] = useState(0);
  const round = questionnaire.rounds[roundIdx];
  const question = round.questions[qIdx];
  const isLastQuestion = roundIdx === questionnaire.rounds.length - 1 && qIdx === round.questions.length - 1;

  // Time estimate: progress through total questions, scale estimated_minutes
  // by how much is left.
  const totalQuestions = questionnaire.rounds.reduce(
    (sum, r) => sum + r.questions.length,
    0
  );
  const answeredQuestions =
    roundIdx * round.questions.length + qIdx;
  const fractionDone = answeredQuestions / totalQuestions;
  const minutesLeft = Math.max(
    1,
    Math.round(questionnaire.estimated_minutes * (1 - fractionDone))
  );

  function setAnswer(value: any) {
    setAnswers({
      ...answers,
      [round.id]: { ...(answers[round.id] || {}), [question.id]: value },
    });
  }
  const currentAnswer = answers[round.id]?.[question.id];
  const canContinue = !question.required || (currentAnswer !== undefined && currentAnswer !== "");

  return (
    <div className="space-y-8">
      <div>
        <p className="text-sm text-muted-foreground mb-1 flex items-center gap-2 flex-wrap">
          <span>
            Round {roundIdx + 1} of {questionnaire.rounds.length} · Question {qIdx + 1} of {round.questions.length}
          </span>
          <span className="text-muted-foreground/50">·</span>
          <span>
            About {minutesLeft} min{minutesLeft === 1 ? "" : "s"} left
          </span>
        </p>
        <h2 className="text-3xl font-bold">{round.title}</h2>
        <p className="text-muted-foreground mt-1">{round.description}</p>
      </div>

      <div className="glass rounded-2xl p-8 space-y-4">
        <label className="block text-lg font-medium leading-relaxed">
          {question.prompt}
        </label>
        <QuestionInput question={question} value={currentAnswer} onChange={setAnswer} />
      </div>

      <div className="flex items-center justify-between">
        <button
          onClick={() => {
            if (qIdx > 0) setQIdx(qIdx - 1);
            else if (roundIdx > 0) {
              setRoundIdx(roundIdx - 1);
              setQIdx(questionnaire.rounds[roundIdx - 1].questions.length - 1);
            }
          }}
          disabled={roundIdx === 0 && qIdx === 0}
          className="btn-ghost flex items-center gap-2"
        >
          <ArrowLeft className="w-4 h-4" /> Back
        </button>
        <button
          onClick={() => {
            if (isLastQuestion) {
              onDone();
            } else if (qIdx < round.questions.length - 1) {
              setQIdx(qIdx + 1);
            } else {
              setRoundIdx(roundIdx + 1);
              setQIdx(0);
            }
          }}
          disabled={!canContinue || loading}
          className="btn-primary flex items-center gap-2"
        >
          {loading ? <Loader2 className="w-4 h-4 animate-spin" /> : null}
          {isLastQuestion ? "Generate my twin" : "Continue"} <ArrowRight className="w-4 h-4" />
        </button>
      </div>
    </div>
  );
}

function QuestionInput({
  question,
  value,
  onChange,
}: {
  question: Question;
  value: any;
  onChange: (v: any) => void;
}) {
  if (question.type === "text") {
    return (
      <input
        type="text"
        value={value || ""}
        onChange={(e) => onChange(e.target.value)}
        className="input w-full"
        autoFocus
      />
    );
  }
  if (question.type === "textarea") {
    return (
      <textarea
        value={value || ""}
        onChange={(e) => onChange(e.target.value)}
        className="input w-full min-h-[120px] resize-y"
        autoFocus
      />
    );
  }
  if (question.type === "choice") {
    return (
      <div className="grid grid-cols-2 gap-3">
        {question.options?.map((opt) => (
          <button
            key={opt}
            onClick={() => onChange(opt)}
            className={`p-3 rounded-xl border-2 text-left transition-all ${
              value === opt
                ? "border-primary bg-primary/10"
                : "border-border hover:border-muted-foreground/30"
            }`}
          >
            {opt}
          </button>
        ))}
      </div>
    );
  }
  if (question.type === "scale") {
    const min = question.min || 0;
    const max = question.max || 5;
    return (
      <div className="space-y-2">
        <div className="flex items-center justify-between gap-2">
          {Array.from({ length: max - min + 1 }, (_, i) => i + min).map((n) => (
            <button
              key={n}
              onClick={() => onChange(n)}
              className={`flex-1 h-14 rounded-xl border-2 font-semibold text-lg transition-all ${
                value === n
                  ? "border-primary bg-primary/10"
                  : "border-border hover:border-muted-foreground/30"
              }`}
            >
              {n}
            </button>
          ))}
        </div>
        {question.labels && (
          <div className="flex justify-between text-xs text-muted-foreground px-1">
            {question.labels.map((l, i) => (
              <span key={i} className="text-center max-w-[80px]">{l}</span>
            ))}
          </div>
        )}
      </div>
    );
  }
  return null;
}

function VoicePicker({
  voices,
  selected,
  onSelect,
  onContinue,
  onBack,
  loading,
}: {
  voices: Voice[];
  selected: Voice | null;
  onSelect: (v: Voice) => void;
  onContinue: () => void;
  onBack: () => void;
  loading: boolean;
}) {
  const [playing, setPlaying] = useState<string | null>(null);

  async function playSample(voice: Voice) {
    setPlaying(voice.id);
    try {
      const baseUrl = process.env.NEXT_PUBLIC_API_URL || "http://localhost:8000";
      const r = await fetch(`${baseUrl}/api/onboarding/voice_sample?voice_id=${voice.id}`, {
        credentials: "include",
      });
      if (r.ok) {
        const blob = await r.blob();
        const url = URL.createObjectURL(blob);
        const audio = new Audio(url);
        audio.onended = () => setPlaying(null);
        audio.onerror = () => setPlaying(null);
        await audio.play();
      } else {
        setPlaying(null);
      }
    } catch {
      setPlaying(null);
    }
  }

  return (
    <div className="space-y-8">
      <div>
        <h2 className="text-3xl font-bold">Pick a voice</h2>
        <p className="text-muted-foreground mt-1">
          Tap any speaker icon to hear a sample of that voice. You can change this
          anytime later.
        </p>
        <p className="text-xs text-muted-foreground/70 mt-2 italic">
          Sample: "Hey, this is what I sound like. Pick me if you like the way I talk."
        </p>
      </div>

      <div className="grid sm:grid-cols-2 gap-3">
        {voices.map((voice) => (
          <div
            key={voice.id}
            onClick={() => onSelect(voice)}
            className={`glass rounded-2xl p-5 cursor-pointer transition-all hover:scale-[1.02] ${
              selected?.id === voice.id ? "ring-2 ring-primary" : ""
            }`}
          >
            <div className="flex items-center justify-between">
              <div>
                <p className="font-medium">{voice.name}</p>
                <p className="text-xs text-muted-foreground mt-0.5">
                  {voice.gender}
                </p>
              </div>
              <button
                onClick={(e) => {
                  e.stopPropagation();
                  playSample(voice);
                }}
                disabled={playing === voice.id}
                className="w-9 h-9 rounded-full bg-muted flex items-center justify-center hover:bg-muted/70"
              >
                {playing === voice.id ? (
                  <Loader2 className="w-4 h-4 animate-spin" />
                ) : (
                  <Volume2 className="w-4 h-4" />
                )}
              </button>
            </div>
          </div>
        ))}
      </div>

      <div className="flex items-center justify-between">
        <button
          onClick={onBack}
          className="btn-ghost flex items-center gap-2"
        >
          <ArrowLeft className="w-4 h-4" /> Back
        </button>
        <button
          onClick={onContinue}
          disabled={!selected || loading}
          className="btn-primary flex items-center gap-2"
        >
          Continue <ArrowRight className="w-4 h-4" />
        </button>
      </div>
    </div>
  );
}

function TelegramConnect({
  onConnect,
  onSkip,
  onBack,
  loading,
}: {
  onConnect: () => void;
  onSkip: () => void;
  onBack: () => void;
  loading: boolean;
}) {
  return (
    <div className="space-y-8">
      <div>
        <h2 className="text-3xl font-bold">Connect Telegram</h2>
        <p className="text-muted-foreground mt-1">
          Your twin lives in Telegram. Open it, find your bot, and send{" "}
          <code className="px-1.5 py-0.5 rounded bg-muted">/start</code>.
        </p>
      </div>

      <div className="glass rounded-2xl p-8 text-center space-y-4">
        <div className="w-16 h-16 rounded-full bg-primary/10 flex items-center justify-center mx-auto">
          <Mic className="w-8 h-8 text-primary" />
        </div>
        <p className="text-muted-foreground">
          When you've sent <code className="px-1.5 py-0.5 rounded bg-muted">/start</code>{" "}
          to the bot, click below to link your account.
        </p>
        <button
          onClick={onConnect}
          disabled={loading}
          className="btn-primary inline-flex items-center gap-2"
        >
          {loading ? <Loader2 className="w-4 h-4 animate-spin" /> : null}
          I've sent /start
        </button>
        <p className="text-xs text-muted-foreground pt-4">
          No Telegram handy?{" "}
          <button
            onClick={onSkip}
            className="text-primary hover:underline"
            type="button"
          >
            Skip for now
          </button>{" "}
          — you can link it from Settings later.
        </p>
      </div>

      <div className="flex items-center">
        <button
          onClick={onBack}
          className="btn-ghost flex items-center gap-2"
        >
          <ArrowLeft className="w-4 h-4" /> Back to voice
        </button>
      </div>
    </div>
  );
}

// v3.1.0: Look picker for onboarding Step 6.
// Reuses the same /api/look/* endpoints as /settings/look, but
// embedded in the wizard flow. The user can skip this step (the
// twin runs as voice-only-without-visual until they visit
// /settings/look later).
function LookPicker({
  onContinue,
  onBack,
}: {
  onContinue: () => void;
  onBack: () => void;
}) {
  const [stage, setStage] = useState<"picker" | "grid" | "done">("picker");
  const [gender, setGender] = useState<string | null>(null);
  const [ageRange, setAgeRange] = useState<string | null>(null);
  const [styleVibe, setStyleVibe] = useState<string | null>(null);
  const [freeText, setFreeText] = useState("");
  const [candidates, setCandidates] = useState<
    { index: number; asset_id: string; image_base64: string; image_mime: string }[]
  >([]);
  const [regensRemaining, setRegensRemaining] = useState<number | null>(null);
  const [generating, setGenerating] = useState(false);
  const [pickingId, setPickingId] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);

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

  async function generate() {
    if (!gender || !ageRange || !styleVibe) return;
    setGenerating(true);
    setError(null);
    try {
      const res = await api<{
        candidates: typeof candidates;
        style_prompt: string;
        regens_remaining_today: number;
      }>("/api/look/generate", {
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
      setStage("grid");
    } catch (e: any) {
      setError(e.message);
    } finally {
      setGenerating(false);
    }
  }

  async function pick(c: typeof candidates[number]) {
    setPickingId(c.asset_id);
    setError(null);
    try {
      await api("/api/look/pick", {
        method: "POST",
        body: JSON.stringify({ asset_id: c.asset_id }),
      });
      setStage("done");
      // Auto-advance after a short pause so the user sees the success state
      setTimeout(() => onContinue(), 1500);
    } catch (e: any) {
      setError(e.message);
    } finally {
      setPickingId(null);
    }
  }

  async function skip() {
    // User explicitly skipped. Mark this in user state if there's a
    // future endpoint for it. For now, just continue — the twin runs
    // voice-only-without-visual until they visit /settings/look.
    onContinue();
  }

  if (stage === "done") {
    return (
      <div className="text-center py-8">
        <div className="w-16 h-16 mx-auto rounded-full bg-primary/20 flex items-center justify-center mb-4">
          <Check className="w-8 h-8 text-primary" />
        </div>
        <h2 className="text-2xl font-bold mb-2">That's my look.</h2>
        <p className="text-sm text-muted-foreground">
          Every image I send from now on will look like this.
        </p>
      </div>
    );
  }

  if (stage === "grid") {
    return (
      <div className="space-y-4">
        <div>
          <h2 className="text-2xl font-bold mb-2">Pick one</h2>
          <p className="text-sm text-muted-foreground">
            {regensRemaining !== null && regensRemaining > 0
              ? `${regensRemaining} regenerations left today.`
              : "0 regenerations left today — pick from these."}
          </p>
        </div>
        {error && (
          <div className="p-3 rounded-md bg-red-500/10 border border-red-500/20 text-red-400 text-sm">
            {error}
          </div>
        )}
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
              {generating ? (
                <Loader2 className="w-4 h-4 animate-spin" />
              ) : (
                <Sparkles className="w-4 h-4" />
              )}
              Generate another set
            </button>
          )}
          <button
            onClick={() => {
              setStage("picker");
              setCandidates([]);
            }}
            className="px-4 py-2 rounded-md bg-muted hover:bg-muted/70 text-sm"
          >
            Start over
          </button>
          <button
            onClick={skip}
            className="px-4 py-2 rounded-md text-sm text-muted-foreground hover:text-foreground"
          >
            Skip
          </button>
        </div>
      </div>
    );
  }

  return (
    <div className="space-y-6">
      <div>
        <h2 className="text-2xl font-bold mb-2">What do I look like?</h2>
        <p className="text-sm text-muted-foreground">
          Three quick choices. The model generates 4 faces; you pick the one
          that feels right. (You can change this any time.)
        </p>
        <p className="text-xs text-amber-700 dark:text-amber-300 italic mt-2">
          The images are AI-generated by MiniMax. They do not depict a real person.
        </p>
      </div>
      {error && (
        <div className="p-3 rounded-md bg-red-500/10 border border-red-500/20 text-red-400 text-sm">
          {error}
        </div>
      )}
      <div className="space-y-2">
        <label className="text-sm font-medium">How I present</label>
        <div className="flex flex-wrap gap-2">
          {["woman", "man", "non-binary"].map((g) => (
            <button
              key={g}
              onClick={() => setGender(g)}
              className={`px-4 py-2 rounded-full text-sm border transition-colors ${
                gender === g
                  ? "bg-primary text-primary-foreground border-primary"
                  : "bg-muted/30 hover:bg-muted/50 border-border"
              }`}
            >
              {GENDER_LABELS[g]}
            </button>
          ))}
        </div>
      </div>
      <div className="space-y-2">
        <label className="text-sm font-medium">Age range</label>
        <div className="flex flex-wrap gap-2">
          {["18-24", "25-34", "35-44", "45-54", "55+"].map((a) => (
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
      <div className="space-y-2">
        <label className="text-sm font-medium">Style vibe</label>
        <div className="grid sm:grid-cols-2 gap-2">
          {[
            "casual and warm",
            "polished and professional",
            "creative and a little weird",
            "athletic and outdoorsy",
            "classic and understated",
            "bold and expressive",
          ].map((s) => (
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
        <p className="text-xs text-muted-foreground">{freeText.length}/200</p>
      </div>
      <div className="flex items-center justify-between pt-2">
        <button
          onClick={onBack}
          className="text-sm text-muted-foreground hover:text-foreground flex items-center gap-1"
        >
          <ArrowLeft className="w-4 h-4" /> Back
        </button>
        <div className="flex gap-2">
          <button
            onClick={skip}
            className="px-4 py-2 rounded-md text-sm text-muted-foreground hover:text-foreground"
          >
            Skip for now
          </button>
          <button
            onClick={generate}
            disabled={!gender || !ageRange || !styleVibe || generating}
            className="px-6 py-2.5 rounded-md bg-primary text-primary-foreground hover:bg-primary/90 disabled:opacity-50 disabled:cursor-not-allowed text-sm font-medium flex items-center gap-2"
          >
            {generating ? (
              <Loader2 className="w-4 h-4 animate-spin" />
            ) : (
              <Sparkles className="w-4 h-4" />
            )}
            {generating ? "Generating 4 faces..." : "Generate 4 faces"}
          </button>
        </div>
      </div>
    </div>
  );
}

function CreateAccount({
  defaultName,
  onCreate,
  onBack,
  loading,
  error,
}: {
  defaultName: string;
  onCreate: (form: { email: string; password: string; name: string }) => void;
  onBack: () => void;
  loading: boolean;
  error: string | null;
}) {
  const [name, setName] = useState(defaultName);
  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
  const [password2, setPassword2] = useState("");
  const [localError, setLocalError] = useState<string | null>(null);

  function submit(e: React.FormEvent) {
    e.preventDefault();
    setLocalError(null);
    if (password.length < 8) {
      setLocalError("Password must be at least 8 characters");
      return;
    }
    if (password !== password2) {
      setLocalError("Passwords don't match");
      return;
    }
    onCreate({ name, email, password });
  }

  const err = localError || error;

  return (
    <div className="space-y-8">
      <div>
        <h2 className="text-3xl font-bold">Save your twin</h2>
        <p className="text-muted-foreground mt-1">
          Create an account so you can come back to {defaultName || "your twin"} anytime.
        </p>
      </div>

      <form onSubmit={submit} className="glass rounded-2xl p-8 space-y-4">
        <div className="flex items-center gap-3 mb-2">
          <div className="w-10 h-10 rounded-full bg-primary/10 flex items-center justify-center">
            <UserPlus className="w-5 h-5 text-primary" />
          </div>
          <p className="text-sm text-muted-foreground">
            Email + password. That's it. No phone, no social logins.
          </p>
        </div>

        <div className="space-y-2">
          <label className="text-sm font-medium" htmlFor="name">Name (optional)</label>
          <input
            id="name"
            type="text"
            value={name}
            onChange={(e) => setName(e.target.value)}
            className="input w-full"
            placeholder="What should we call you?"
            maxLength={100}
          />
        </div>
        <div className="space-y-2">
          <label className="text-sm font-medium" htmlFor="email">Email</label>
          <input
            id="email"
            type="email"
            value={email}
            onChange={(e) => setEmail(e.target.value)}
            required
            className="input w-full"
            placeholder="you@example.com"
          />
        </div>
        <div className="space-y-2">
          <label className="text-sm font-medium" htmlFor="password">Password</label>
          <input
            id="password"
            type="password"
            value={password}
            onChange={(e) => setPassword(e.target.value)}
            required
            minLength={8}
            className="input w-full"
            placeholder="At least 8 characters"
          />
        </div>
        <div className="space-y-2">
          <label className="text-sm font-medium" htmlFor="password2">Confirm password</label>
          <input
            id="password2"
            type="password"
            value={password2}
            onChange={(e) => setPassword2(e.target.value)}
            required
            minLength={8}
            className="input w-full"
          />
        </div>

        {err && (
          <div className="flex items-start gap-2 p-3 rounded-md bg-red-500/10 border border-red-500/20 text-red-400 text-sm">
            <AlertCircle className="w-4 h-4 flex-shrink-0 mt-0.5" />
            <span>{err}</span>
          </div>
        )}

        <button
          type="submit"
          disabled={loading}
          className="btn-primary w-full flex items-center justify-center gap-2"
        >
          {loading ? <Loader2 className="w-4 h-4 animate-spin" /> : <Sparkles className="w-4 h-4" />}
          Save my twin
        </button>

        <button
          type="button"
          onClick={onBack}
          className="btn-ghost w-full flex items-center justify-center gap-2 text-sm"
        >
          <ArrowLeft className="w-4 h-4" /> Back
        </button>
      </form>
    </div>
  );
}

function Done({ onContinue }: { onContinue: () => void }) {
  return (
    <div className="text-center space-y-6 py-20">
      <motion.div
        initial={{ scale: 0 }}
        animate={{ scale: 1 }}
        transition={{ type: "spring", stiffness: 200 }}
        className="w-20 h-20 rounded-full bg-primary/10 flex items-center justify-center mx-auto"
      >
        <Check className="w-10 h-10 text-primary" />
      </motion.div>
      <h2 className="text-4xl font-bold">Your twin is alive.</h2>
      <p className="text-lg text-muted-foreground max-w-md mx-auto">
        Go to Telegram and send your twin a voice message. It'll reply. The more
        you talk, the more it becomes you.
      </p>
      <div className="flex items-center justify-center gap-3">
        <button onClick={onContinue} className="btn-primary inline-flex items-center gap-2">
          Go to settings <ArrowRight className="w-4 h-4" />
        </button>
        <Link href="/" className="btn-ghost">
          Back to home
        </Link>
      </div>
    </div>
  );
}

function Center({ children }: { children: React.ReactNode }) {
  return (
    <main className="min-h-screen flex items-center justify-center">
      {children}
    </main>
  );
}
