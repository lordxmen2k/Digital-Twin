"use client";

import { useState } from "react";
import Link from "next/link";
import { ChevronDown, ChevronRight, MessageCircle, Bot, Key, User, ArrowRight, Copy, Check, Sparkles, Lock, Zap, Smartphone } from "lucide-react";
import { APP_VERSION } from "../version";

// -------- Copy-to-clipboard helper --------

function CopyButton({ text }: { text: string }) {
  const [copied, setCopied] = useState(false);
  return (
    <button
      onClick={() => {
        navigator.clipboard.writeText(text);
        setCopied(true);
        setTimeout(() => setCopied(false), 1500);
      }}
      className="inline-flex items-center gap-1 text-xs px-2 py-0.5 rounded bg-muted hover:bg-muted/70 text-muted-foreground"
      title="Copy to clipboard"
    >
      {copied ? <Check className="w-3 h-3" /> : <Copy className="w-3 h-3" />}
      {copied ? "Copied" : "Copy"}
    </button>
  );
}

// -------- Accordion-style step --------

function Step({
  number,
  title,
  children,
  defaultOpen = false,
}: {
  number: number;
  title: string;
  children: React.ReactNode;
  defaultOpen?: boolean;
}) {
  const [open, setOpen] = useState(defaultOpen);
  return (
    <div className="glass rounded-2xl overflow-hidden">
      <button
        onClick={() => setOpen(!open)}
        className="w-full flex items-center gap-3 p-5 text-left hover:bg-muted/30 transition-colors"
      >
        <div className="w-9 h-9 rounded-full bg-primary/20 text-primary flex items-center justify-center font-semibold flex-shrink-0">
          {number}
        </div>
        <div className="flex-1 font-medium text-base">{title}</div>
        {open ? <ChevronDown className="w-4 h-4 text-muted-foreground" /> : <ChevronRight className="w-4 h-4 text-muted-foreground" />}
      </button>
      {open && <div className="px-5 pb-5 space-y-4 text-sm leading-relaxed border-t border-border/40 pt-4">{children}</div>}
    </div>
  );
}

// -------- Callout box --------

function Callout({ type, children }: { type: "tip" | "warn" | "info"; children: React.ReactNode }) {
  const styles = {
    tip: "border-green-500/30 bg-green-500/10 text-green-200",
    warn: "border-yellow-500/30 bg-yellow-500/10 text-yellow-200",
    info: "border-primary/30 bg-primary/10 text-primary",
  };
  const labels = { tip: "Tip", warn: "Heads up", info: "Good to know" };
  return (
    <div className={`rounded-xl p-3 border text-sm ${styles[type]}`}>
      <div className="font-semibold text-xs uppercase tracking-wider mb-1">{labels[type]}</div>
      <div className="text-foreground/90">{children}</div>
    </div>
  );
}

// -------- Main page --------

export default function HelpPage() {
  return (
    <main className="min-h-screen px-6 py-10">
      <div className="max-w-3xl mx-auto space-y-8">
        <header className="text-center space-y-3">
          <h1 className="text-4xl font-bold">Getting started with your twin</h1>
          <p className="text-lg text-muted-foreground">
            A step-by-step guide. Takes about 15 minutes. Works on any phone or computer.
          </p>
        </header>

        <Section title="Why Telegram?">
          <div className="space-y-4 text-muted-foreground leading-relaxed">
            <p>
              You already have a Telegram app on your phone, right? <strong className="text-foreground">Great</strong> —
              that's the only "new thing" you need. Here's why we picked it:
            </p>
            <div className="grid sm:grid-cols-2 gap-3">
              <Reason
                icon={Zap}
                title="It's already on your phone"
                description="No new app to install, no new account to remember, no new password. You already know how to send a voice message."
              />
              <Reason
                icon={Lock}
                title="It's private"
                description="Messages are encrypted between you and the bot. Telegram doesn't read your chats, and neither do we. Your twin talks to you and only you."
              />
              <Reason
                icon={Smartphone}
                title="It works everywhere"
                description="Phone, tablet, laptop, desktop. Same conversations. Send a voice message from your phone while walking — get a reply when you sit down at your desk."
              />
              <Reason
                icon={Sparkles}
                title="Voice is built in"
                description="Hold the microphone button, talk, release. Your twin talks back the same way. No setup, no special features, no menu diving."
              />
            </div>
          </div>
        </Section>

        <Section title="What you'll need (checklist)">
          <ul className="space-y-2 text-muted-foreground">
            <li className="flex gap-3">
              <span className="text-primary">✓</span>
              <span>A phone with Telegram installed (<a href="https://telegram.org" target="_blank" rel="noopener noreferrer" className="text-primary hover:underline">telegram.org</a> — free on iOS, Android, Mac, Windows, Linux)</span>
            </li>
            <li className="flex gap-3">
              <span className="text-primary">✓</span>
              <span>15 minutes of quiet time</span>
            </li>
            <li className="flex gap-3">
              <span className="text-primary">✓</span>
              <span>An email address (used to log into the web dashboard — Gmail, Yahoo, iCloud, anything works)</span>
            </li>
            <li className="flex gap-3">
              <span className="text-primary">✓</span>
              <span>A password you don't use anywhere else (8 characters or more)</span>
            </li>
          </ul>
          <Callout type="tip">
            That's it. No credit card. No phone number verification beyond what Telegram already did. Nothing to buy.
          </Callout>
        </Section>

        <Section title="Step 1 — Install Telegram (if you don't have it)">
          <ol className="space-y-3 text-muted-foreground list-decimal list-inside">
            <li>Open your phone's app store (App Store on iPhone, Google Play on Android).</li>
            <li>Search for <strong className="text-foreground">"Telegram"</strong>.</li>
            <li>
              The official app has a <strong className="text-foreground">paper airplane logo</strong> on a blue circle.
              Install it.
            </li>
            <li>Open it. It will ask for your phone number. Type it in. They'll text you a code. Type the code in.</li>
            <li>Done. You now have Telegram.</li>
          </ol>
          <Callout type="info">
            You can also use Telegram on your computer. After installing on your phone, go to{" "}
            <a href="https://desktop.telegram.org" target="_blank" rel="noopener noreferrer" className="text-primary hover:underline">desktop.telegram.org</a>{" "}
            and download it. Same login.
          </Callout>
        </Section>

        <Section title="Step 2 — Find your Telegram user ID">
          <p className="text-muted-foreground">
            Every Telegram user has a numeric ID (a long number like <code className="px-1.5 py-0.5 rounded bg-muted text-foreground">123456789</code>).
            You'll need this to link your twin to your account.
          </p>
          <ol className="space-y-3 text-muted-foreground list-decimal list-inside">
            <li>
              Open Telegram. In the search bar at the top, type{" "}
              <a href="https://t.me/userinfobot" target="_blank" rel="noopener noreferrer" className="text-primary hover:underline"><strong className="text-foreground">@userinfobot</strong></a>{" "}
              and tap on it.
            </li>
            <li>Tap <strong className="text-foreground">Start</strong> at the bottom of the screen.</li>
            <li>
              The bot replies right away with your info. The big number next to <strong className="text-foreground">"Id:"</strong> is what you need.
              It'll look like this:
            </li>
          </ol>
          <div className="rounded-xl bg-muted/50 p-3 font-mono text-sm space-y-1">
            <div><span className="text-muted-foreground">Id:</span> <span className="text-foreground">123456789</span></div>
            <div><span className="text-muted-foreground">First:</span> Pat</div>
            <div><span className="text-muted-foreground">Lang:</span> en</div>
          </div>
          <Callout type="tip">
            Write this number down or keep the chat open. You'll paste it into the onboarding form in Step 5.
            <div className="mt-2 flex items-center gap-2">
              <span className="text-muted-foreground">It's just a number, like:</span>
              <code className="px-1.5 py-0.5 rounded bg-muted text-foreground text-xs">4729183650</code>
              <CopyButton text="4729183650" />
            </div>
          </Callout>
        </Section>

        <Section title="Step 3 — Start a chat with your twin's bot">
          <p className="text-muted-foreground">
            Your twin has its own bot. You'll talk to this bot just like you'd talk to a friend.
          </p>
          <ol className="space-y-3 text-muted-foreground list-decimal list-inside">
            <li>
              The bot's username is shown in the Settings page after you create your account. For now, just remember
              it's something like <code className="px-1.5 py-0.5 rounded bg-muted text-foreground">@YourTwinBot</code>{" "}
              (yours will have a different name — whatever the operator set it up as).
            </li>
            <li>Open Telegram, tap the search bar, and paste the bot's username.</li>
            <li>Tap on the bot, then tap <strong className="text-foreground">Start</strong> at the bottom.</li>
            <li>
              The bot will reply with a welcome message. You don't need to do anything else here — just
              wait. (You can come back to this chat whenever you want to talk to your twin.)
            </li>
          </ol>
          <Callout type="warn">
            The bot might say something like "I don't know who you are" or ask you to register on the web
            first. That's normal. Just leave the chat open and continue to the next step.
          </Callout>
        </Section>

        <Section title="Step 4 — Create your twin on the web">
          <ol className="space-y-3 text-muted-foreground list-decimal list-inside">
            <li>Open your web browser (Chrome, Safari, Firefox, Edge — any of them).</li>
            <li>Go to <Link href="/onboarding" className="text-primary hover:underline">the onboarding page</Link>.</li>
            <li>
              You'll be asked 5 short rounds of questions — about 5 minutes total. They're things like
              "What's your name?", "How do you like to talk to friends?", "What makes you laugh?".
            </li>
            <li>
              Then you'll pick a voice for your twin from a list. Tap the speaker icon next to each
              voice to hear a sample.
            </li>
            <li>
              After voice, you'll be asked to link your Telegram. This is where that user ID from
              Step 2 comes in.
            </li>
            <li>
              Last step: create an account (email + password) so you can come back later.
            </li>
          </ol>
          <Callout type="tip">
            If you make a mistake, every step has a <strong className="text-foreground">Back</strong> button.
            Nothing is final until you click the final "Save my twin" button.
          </Callout>
        </Section>

        <Section title="Step 5 — Talk to your twin">
          <p className="text-muted-foreground">
            Now the fun part. Open the chat with your bot (the one from Step 3) and:
          </p>
          <ul className="space-y-2 text-muted-foreground">
            <li className="flex gap-3">
              <span className="text-primary">🎙</span>
              <span>
                <strong className="text-foreground">Voice message:</strong> hold the microphone icon, talk, release.
                Your twin will reply with a voice message of its own.
              </span>
            </li>
            <li className="flex gap-3">
              <span className="text-primary">⌨️</span>
              <span>
                <strong className="text-foreground">Text message:</strong> type anything, send. Your twin replies
                with a voice message (so you can hear it even if your hands are busy).
              </span>
            </li>
          </ul>
          <Callout type="info">
            The first few conversations are the twin "learning" you. After 10-20 messages, it'll start
            sounding more like you talked to it during onboarding. After 100+ messages, it really starts
            to feel like talking to a friend who knows you.
          </Callout>
        </Section>

        <Section title="Step 6 — Manage your twin (web dashboard)">
          <p className="text-muted-foreground">
            Anytime you want to tweak how your twin sounds, what it remembers, or check your past
            conversations, go to the web dashboard.
          </p>
          <ol className="space-y-3 text-muted-foreground list-decimal list-inside">
            <li>
              Go to <Link href="/login" className="text-primary hover:underline">the login page</Link>.
            </li>
            <li>Enter the email and password you used during onboarding.</li>
            <li>You're in. From here you can:</li>
          </ol>
          <ul className="space-y-2 text-muted-foreground ml-4">
            <li>• <Link href="/settings/profile" className="text-primary hover:underline">Profile</Link> — change your name, link/unlink Telegram</li>
            <li>• <Link href="/settings/persona" className="text-primary hover:underline">Persona</Link> — edit what your twin knows about you, change its personality</li>
            <li>• <Link href="/settings/persona/mode" className="text-primary hover:underline">Persona mode</Link> — change the tone (focused / playful / sincere)</li>
            <li>• <Link href="/settings/voice" className="text-primary hover:underline">Voice</Link> — pick a different voice for your twin</li>
            <li>• <Link href="/settings/look" className="text-primary hover:underline">Look</Link> — pick a face for the twin's images</li>
            <li>• <Link href="/settings/video" className="text-primary hover:underline">Video</Link> — daily story on/off</li>
            <li>• <Link href="/settings/journal" className="text-primary hover:underline">Journal</Link> — private voice-memo journal (opt-in)</li>
            <li>• <Link href="/settings/style-mirror" className="text-primary hover:underline">Style mirror</Link> — let the twin mirror 5 aspects of your style (opt-in)</li>
            <li>• <Link href="/settings/pings" className="text-primary hover:underline">Pings</Link> — proactive weekly check-ins (opt-in)</li>
            <li>• <Link href="/settings/mcp" className="text-primary hover:underline">MCP</Link> — plug your twin into Claude Desktop, Cursor, etc.</li>
            <li>• <Link href="/settings/memories" className="text-primary hover:underline">Memories</Link> — see everything your twin remembers; delete any you don't want it to know</li>
            <li>• <Link href="/settings/conversations" className="text-primary hover:underline">Conversations</Link> — read transcripts of past chats</li>
          </ul>
        </Section>

        <Section title="Telegram bot commands">
          <p className="text-muted-foreground">
            Send these to your twin on Telegram. The full list is also
            available via <code className="text-foreground bg-white/10 px-1.5 py-0.5 rounded">/help</code> in the bot.
          </p>
          <ul className="space-y-1.5 text-muted-foreground ml-4 mt-3 text-sm">
            <li>• <code className="text-foreground bg-white/10 px-1.5 py-0.5 rounded">/chat</code> — start a fresh conversation</li>
            <li>• <code className="text-foreground bg-white/10 px-1.5 py-0.5 rounded">/voice</code> — change the voice</li>
            <li>• <code className="text-foreground bg-white/10 px-1.5 py-0.5 rounded">/look</code> — pick or change the twin's visual look</li>
            <li>• <code className="text-foreground bg-white/10 px-1.5 py-0.5 rounded">/video &lt;scene&gt;</code> — make a short video</li>
            <li>• <code className="text-foreground bg-white/10 px-1.5 py-0.5 rounded">/videos</code> — see your recent videos</li>
            <li>• <code className="text-foreground bg-white/10 px-1.5 py-0.5 rounded">/video_settings</code> — daily story on/off</li>
            <li>• <code className="text-foreground bg-white/10 px-1.5 py-0.5 rounded">/mode</code> — change the tone (default / focused / playful / sincere)</li>
            <li>• <code className="text-foreground bg-white/10 px-1.5 py-0.5 rounded">/journal</code> — private voice-memo journal (send a voice memo or text)</li>
            <li>• <code className="text-foreground bg-white/10 px-1.5 py-0.5 rounded">/journal_browse</code> — list your recent journal entries</li>
            <li>• <code className="text-foreground bg-white/10 px-1.5 py-0.5 rounded">/journal_settings</code> — enable/disable journal + video hook</li>
            <li>• <code className="text-foreground bg-white/10 px-1.5 py-0.5 rounded">/forget</code> — forget the last conversation</li>
            <li>• <code className="text-foreground bg-white/10 px-1.5 py-0.5 rounded">/memory</code> — see what the twin remembers</li>
            <li>• <code className="text-foreground bg-white/10 px-1.5 py-0.5 rounded">/stats</code> — see learning progress</li>
          </ul>
        </Section>

        <Section title="Frequently asked questions">
          <FAQ
            q="Is my data private?"
            a="Yes. Your voice messages are transcribed (turned into text) on your own computer, then deleted within minutes. The text transcripts stay on your computer. The only thing that leaves your computer is the synthesized voice your twin uses to reply — and even that goes to a paid service that doesn't store it."
          />
          <FAQ
            q="Can my twin talk to other people?"
            a="No. Your twin is yours. It only responds to messages from your Telegram account. Even if someone else finds the bot, it won't talk to them."
          />
          <FAQ
            q="What if I lose my phone?"
            a="Log into Telegram on a new device (your account is tied to your phone number, not the device). The bot is the same. Your twin's data is on the web dashboard — log in there with email + password."
          />
          <FAQ
            q="Can I delete my data?"
            a="Yes. From the web dashboard, you can delete individual memories and conversations. To delete everything, contact the operator of the server you're using."
          />
          <FAQ
            q="Does it cost anything?"
            a="For now, no. There's a free tier with 20 voice messages per month. If you want more, paid tiers will be available later."
          />
          <FAQ
            q="What if my twin says something wrong or weird?"
            a="Your twin learns from how you talk, but it's not perfect. If it says something you don't like, just correct it in your next message — it'll learn. You can also delete the bad memory from the Memories page."
          />
        </Section>

        <Section title="Quick reference card">
          <div className="rounded-2xl bg-muted/50 p-4 space-y-3 text-sm">
            <Row label="Get your Telegram ID">
              <a href="https://t.me/userinfobot" target="_blank" rel="noopener noreferrer" className="text-primary hover:underline">@userinfobot</a>
            </Row>
            <Row label="Create your twin">
              <Link href="/onboarding" className="text-primary hover:underline">/onboarding</Link>
            </Row>
            <Row label="Log in later">
              <Link href="/login" className="text-primary hover:underline">/login</Link>
            </Row>
            <Row label="Settings">
              <Link href="/settings/profile" className="text-primary hover:underline">/settings/profile</Link>
            </Row>
          </div>
        </Section>

        <div className="text-center pt-8">
          <Link href="/onboarding" className="btn-primary inline-flex items-center gap-2 text-lg">
            Ready? Start the onboarding
            <ArrowRight className="w-5 h-5" />
          </Link>
        </div>

        <div className="text-center pt-4 text-xs text-muted-foreground/50 font-mono">
          Digital Twin v{APP_VERSION}
        </div>
      </div>
    </main>
  );
}

function Section({ title, children }: { title: string; children: React.ReactNode }) {
  return (
    <section className="space-y-4">
      <h2 className="text-2xl font-semibold">{title}</h2>
      {children}
    </section>
  );
}

function Reason({
  icon: Icon,
  title,
  description,
}: {
  icon: React.ComponentType<{ className?: string }>;
  title: string;
  description: string;
}) {
  return (
    <div className="glass rounded-xl p-4 space-y-2">
      <div className="flex items-center gap-2">
        <Icon className="w-4 h-4 text-primary" />
        <h3 className="font-medium text-sm">{title}</h3>
      </div>
      <p className="text-sm text-muted-foreground leading-relaxed">{description}</p>
    </div>
  );
}

function FAQ({ q, a }: { q: string; a: string }) {
  const [open, setOpen] = useState(false);
  return (
    <div className="glass rounded-xl overflow-hidden">
      <button
        onClick={() => setOpen(!open)}
        className="w-full flex items-center gap-3 p-4 text-left hover:bg-muted/30 transition-colors"
      >
        <div className="flex-1 font-medium text-sm">{q}</div>
        {open ? <ChevronDown className="w-4 h-4 text-muted-foreground" /> : <ChevronRight className="w-4 h-4 text-muted-foreground" />}
      </button>
      {open && <div className="px-4 pb-4 text-sm text-muted-foreground leading-relaxed border-t border-border/40 pt-3">{a}</div>}
    </div>
  );
}

function Row({ label, children }: { label: string; children: React.ReactNode }) {
  return (
    <div className="flex items-center justify-between gap-3">
      <span className="text-muted-foreground">{label}</span>
      <span className="text-foreground">{children}</span>
    </div>
  );
}
