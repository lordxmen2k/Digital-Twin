import type { Metadata } from "next";
import "./globals.css";
import { AuthProvider } from "./auth-context";
import { Nav } from "./components/Nav";

export const metadata: Metadata = {
  title: "Digital Twin — Your AI companion",
  description: "A digital twin that learns to sound like you. Voice-first AI companion on Telegram.",
};

export default function RootLayout({ children }: { children: React.ReactNode }) {
  return (
    <html lang="en" className="dark">
      <body className="min-h-screen bg-background font-sans">
        <AuthProvider>
          <Nav />
          {children}
        </AuthProvider>
      </body>
    </html>
  );
}
