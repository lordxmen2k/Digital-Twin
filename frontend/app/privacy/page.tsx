"use client";

import Link from "next/link";

export default function PrivacyPage() {
  return (
    <main className="min-h-screen px-4 sm:px-6 py-10">
      <div className="max-w-2xl mx-auto space-y-8">
        <header className="space-y-2">
          <Link href="/" className="text-sm text-muted-foreground hover:text-foreground">
            ← Back to home
          </Link>
          <h1 className="text-4xl font-bold">Privacy</h1>
          <p className="text-muted-foreground">
            Last updated 2026-09-05. Plain English version below.
          </p>
        </header>

        <section className="space-y-3">
          <h2 className="text-xl font-semibold">What this app does</h2>
          <p className="text-muted-foreground leading-relaxed">
            This is a digital twin — an AI that learns to talk like you. You
            answer some questions, it builds a "personality" for itself, and
            then you can chat with it in Telegram or on the web.
          </p>
        </section>

        <section className="space-y-3">
          <h2 className="text-xl font-semibold">Where your data lives</h2>
          <p className="text-muted-foreground leading-relaxed">
            <strong className="text-foreground">On your computer.</strong> All
            the personal data — your questionnaire answers, your conversation
            history, your memories, your persona — is stored in a local
            database on the machine where you installed this app. Nothing
            about you is uploaded to any cloud service.
          </p>
        </section>

        <section className="space-y-3">
          <h2 className="text-xl font-semibold">What's the one thing that leaves your computer?</h2>
          <p className="text-muted-foreground leading-relaxed">
            When your twin talks to you, the text of its reply is sent to{" "}
            <strong className="text-foreground">MiniMax</strong> (a paid
            text-to-speech service) to be turned into audio. MiniMax
            synthesizes the voice and returns the audio file. They don't store
            the text or the audio after the synthesis is done.
          </p>
          <p className="text-muted-foreground leading-relaxed">
            Your voice messages, the transcripts of your voice messages, the
            AI's responses, and your memories are all processed locally.
          </p>
        </section>

        <section className="space-y-3">
          <h2 className="text-xl font-semibold">What data do we collect?</h2>
          <ul className="list-disc list-inside space-y-1 text-muted-foreground ml-2">
            <li>Email address (only if you create an account)</li>
            <li>Password (hashed, never stored in plain text)</li>
            <li>Telegram user ID (only if you link Telegram)</li>
            <li>Your questionnaire answers</li>
            <li>Conversation transcripts with your twin</li>
            <li>Memories your twin forms about you (auto-generated)</li>
            <li>App settings (voice choice, persona, etc.)</li>
          </ul>
        </section>

        <section className="space-y-3">
          <h2 className="text-xl font-semibold">Your rights</h2>
          <ul className="list-disc list-inside space-y-1 text-muted-foreground ml-2">
            <li>
              <strong className="text-foreground">Download everything:</strong>{" "}
              Settings → Download my data
            </li>
            <li>
              <strong className="text-foreground">Forget a memory:</strong>{" "}
              Settings → Memories → click the trash icon on any memory
            </li>
            <li>
              <strong className="text-foreground">Edit your persona:</strong>{" "}
              Settings → Persona → edit anything
            </li>
            <li>
              <strong className="text-foreground">Delete your account:</strong>{" "}
              Settings → Profile → scroll to the bottom → Delete my account.
              Everything is permanently removed. No recovery.
            </li>
            <li>
              <strong className="text-foreground">No tracking, no analytics:</strong>{" "}
              We don't ship any analytics, crash reporting, or usage tracking.
              The only network calls the app makes are to MiniMax (TTS) and
              to Telegram (if you linked it).
            </li>
          </ul>
        </section>

        <section className="space-y-3">
          <h2 className="text-xl font-semibold">Telegram</h2>
          <p className="text-muted-foreground leading-relaxed">
            If you link your Telegram account, your twin will receive voice
            and text messages from you via Telegram's bot API. Telegram
            delivers the message to the bot; the bot forwards the text to your
            local machine; your local machine generates a response and sends
            the audio back to Telegram. Telegram sees the messages between you
            and the bot, as they do for any bot. They have their own privacy
            policy:{" "}
            <a
              href="https://telegram.org/privacy"
              target="_blank"
              rel="noopener noreferrer"
              className="text-primary hover:underline"
            >
              telegram.org/privacy
            </a>
          </p>
        </section>

        <section className="space-y-3">
          <h2 className="text-xl font-semibold">Open source</h2>
          <p className="text-muted-foreground leading-relaxed">
            This project is licensed under Apache 2.0. You can read every line
            of code, fork it, modify it, run it on your own hardware. The
            source code is in the project repository.
          </p>
        </section>

        <section className="space-y-3">
          <h2 className="text-xl font-semibold">Contact</h2>
          <p className="text-muted-foreground leading-relaxed">
            This is a personal project. Questions, concerns, or just want to say
            hi: open an issue on the project repository.
          </p>
        </section>

        <div className="pt-6 border-t border-border/40 flex gap-3">
          <Link href="/" className="btn-ghost">Back to home</Link>
          <Link href="/help" className="btn-ghost">Setup guide</Link>
        </div>
      </div>
    </main>
  );
}
