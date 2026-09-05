import Link from "next/link";
import { ArrowRight, Mic, Brain, Sparkles, MessageCircle, Lock } from "lucide-react";
import { HomeCta } from "./components/HomeCta";

export default function HomePage() {
  return (
    <main className="min-h-screen flex flex-col">
      {/* Hero */}
      <section className="flex-1 flex items-center justify-center px-6 py-20">
        <div className="max-w-4xl mx-auto text-center space-y-8">
          <div className="inline-flex items-center gap-2 px-4 py-1.5 rounded-full glass text-sm text-muted-foreground">
            <Sparkles className="w-4 h-4 text-primary" />
            <span>Voice-first AI that learns to sound like you</span>
          </div>

          <h1 className="text-5xl md:text-7xl font-bold tracking-tight">
            Your digital <span className="text-primary">twin</span>.
            <br />
            It learns how you talk.
          </h1>

          <p className="text-xl text-muted-foreground max-w-2xl mx-auto leading-relaxed">
            A 5-minute setup. Then your twin lives in Telegram, ready to talk
            whenever you are. The more you chat, the more it sounds like you.
          </p>

          <HomeCta />

          <p className="text-sm text-muted-foreground/70">
            No credit card. Free for 20 voice messages/month.
          </p>

          <p className="text-sm text-muted-foreground/80">
            New to Telegram?{" "}
            <Link href="/help" className="text-primary hover:underline">
              Read the 15-minute setup guide
            </Link>
          </p>
        </div>
      </section>

      {/* Features */}
      <section className="px-6 py-20 border-t border-border/40">
        <div className="max-w-5xl mx-auto grid md:grid-cols-3 gap-8">
          <Feature
            icon={Mic}
            title="Voice-first"
            description="Send voice messages, get voice replies. No typing required. Built for real conversation."
          />
          <Feature
            icon={Brain}
            title="Learns from you"
            description="A 5-minute questionnaire starts the twin. Every conversation makes it more you."
          />
          <Feature
            icon={MessageCircle}
            title="Lives in Telegram"
            description="No new app to install. No new account. Just talk to your twin like a friend."
          />
        </div>
      </section>

      {/* Privacy */}
      <section className="px-6 py-20 border-t border-border/40">
        <div className="max-w-2xl mx-auto text-center space-y-4">
          <Lock className="w-8 h-8 text-primary mx-auto" />
          <h2 className="text-2xl font-semibold">Your data stays yours</h2>
          <p className="text-muted-foreground leading-relaxed">
            Audio is transcribed and deleted within minutes. Transcripts are
            encrypted. We never train base models on your data. Delete
            everything anytime with one command.
          </p>
        </div>
      </section>
    </main>
  );
}

function Feature({
  icon: Icon,
  title,
  description,
}: {
  icon: React.ComponentType<{ className?: string }>;
  title: string;
  description: string;
}) {
  return (
    <div className="space-y-3">
      <div className="w-10 h-10 rounded-xl bg-primary/10 flex items-center justify-center">
        <Icon className="w-5 h-5 text-primary" />
      </div>
      <h3 className="text-lg font-semibold">{title}</h3>
      <p className="text-muted-foreground leading-relaxed">{description}</p>
    </div>
  );
}
