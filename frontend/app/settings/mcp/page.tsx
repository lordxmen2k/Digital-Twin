"use client";

/**
 * /settings/mcp — MCP server status + tool enable/disable (v3.5.0)
 *
 * The MCP server runs on localhost only. This page shows the
 * bind address and lets the user toggle individual tools on/off.
 * The capability-grant flow is documented but the user grants
 * via a separate page or via the bot (v3.5.1 will add a UI for
 * the grant flow).
 */

import { useEffect, useState } from "react";
import { api } from "../../../api-client";
import { Loader2, Check, X, AlertCircle, Plug, Globe } from "lucide-react";

type McpStatus = {
  bind_address: string;
  bind_port: number;
  available_tools: string[];
  disabled_tools: string[];
  forbidden_tools: string[];
  manifest_url: string;
};

const TOOL_DESCRIPTIONS: Record<string, string> = {
  send_message: "Send a text message to the twin. Returns the reply.",
  search_memories: "Semantic search over your memories.",
  get_persona: "Read the persona config (no PII).",
  generate_image: "Generate an image (uses your look if set).",
  list_conversations: "List recent conversations (titles only).",
  export: "Trigger a data export (JSON, Markdown, HTML, or PDF).",
};

export default function McpSettingsPage() {
  const [status, setStatus] = useState<McpStatus | null>(null);
  const [loading, setLoading] = useState(true);
  const [toggling, setToggling] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    (async () => {
      try {
        const s = await api<McpStatus>("/api/mcp/status");
        setStatus(s);
      } catch (e: any) {
        setError(e.message);
      } finally {
        setLoading(false);
      }
    })();
  }, []);

  async function toggleTool(tool: string, currentlyEnabled: boolean) {
    setToggling(tool);
    setError(null);
    try {
      const path = currentlyEnabled ? "disable" : "enable";
      await api(`/api/mcp/tools/${path}`, {
        method: "POST",
        body: JSON.stringify({ tool }),
      });
      // Refresh
      const s = await api<McpStatus>("/api/mcp/status");
      setStatus(s);
    } catch (e: any) {
      setError(e.message);
    } finally {
      setToggling(null);
    }
  }

  if (loading) {
    return (
      <div className="flex items-center justify-center py-20">
        <Loader2 className="w-6 h-6 animate-spin text-muted-foreground" />
      </div>
    );
  }

  if (!status) {
    return (
      <div className="space-y-4">
        <h1 className="text-2xl font-bold">MCP</h1>
        <div className="bg-red-500/10 border border-red-500/30 text-red-400 rounded-xl p-4 text-sm">
          {error || "Couldn't load MCP status."}
        </div>
      </div>
    );
  }

  return (
    <div className="space-y-6 max-w-3xl">
      <div>
        <h1 className="text-2xl font-bold flex items-center gap-2">
          <Plug className="w-6 h-6" />
          MCP (Model Context Protocol)
        </h1>
        <p className="text-sm text-muted-foreground mt-1">
          Let your own agents on your own machine talk to the twin.
        </p>
      </div>

      {error && (
        <div className="bg-red-500/10 border border-red-500/30 text-red-400 rounded-xl p-4 text-sm flex items-start gap-2">
          <AlertCircle className="w-4 h-4 mt-0.5 flex-shrink-0" />
          <div>{error}</div>
        </div>
      )}

      <div className="bg-white/5 border border-white/10 rounded-xl p-5 space-y-2">
        <div className="flex items-center gap-2">
          <Globe className="w-4 h-4 text-green-500" />
          <span className="text-sm font-medium">Bound to {status.bind_address}:{status.bind_port}</span>
        </div>
        <p className="text-xs text-muted-foreground">
          Localhost only. The MCP server is <strong>not</strong> accessible
          from your LAN or the internet. Other agents on the same machine
          can reach it via the bind address above.
        </p>
        <p className="text-xs text-muted-foreground">
          Manifest:{" "}
          <a href="/.well-known/agent.json" target="_blank" rel="noreferrer" className="text-primary underline">
            /.well-known/agent.json
          </a>
        </p>
      </div>

      <div className="space-y-3">
        <h2 className="font-medium">Tools ({status.available_tools.length} enabled / {status.available_tools.length + status.disabled_tools.length} total)</h2>
        {Object.entries(TOOL_DESCRIPTIONS).map(([tool, desc]) => {
          const isAvailable = status.available_tools.includes(tool);
          const isForbidden = status.forbidden_tools.includes(tool);
          const isToggling = toggling === tool;
          return (
            <div
              key={tool}
              className={`bg-white/5 border rounded-xl p-4 ${
                isAvailable
                  ? "border-white/10"
                  : "border-white/5 opacity-60"
              }`}
            >
              <div className="flex items-start justify-between gap-3">
                <div className="flex-1">
                  <div className="flex items-center gap-2">
                    <h3 className="font-mono text-sm">{tool}</h3>
                    {isAvailable ? (
                      <span className="text-xs bg-green-500/10 text-green-400 px-2 py-0.5 rounded-full flex items-center gap-1">
                        <Check className="w-3 h-3" />
                        on
                      </span>
                    ) : (
                      <span className="text-xs bg-white/5 text-muted-foreground px-2 py-0.5 rounded-full flex items-center gap-1">
                        <X className="w-3 h-3" />
                        off
                      </span>
                    )}
                  </div>
                  <p className="text-xs text-muted-foreground mt-1">
                    {desc}
                  </p>
                </div>
                <button
                  onClick={() => toggleTool(tool, isAvailable)}
                  disabled={isToggling || isForbidden}
                  className="text-sm bg-white/10 hover:bg-white/20 text-foreground rounded-xl px-3 py-1.5 disabled:opacity-50"
                >
                  {isToggling && <Loader2 className="w-3 h-3 animate-spin inline-block mr-1" />}
                  {isForbidden ? "forbidden" : isAvailable ? "Disable" : "Enable"}
                </button>
              </div>
            </div>
          );
        })}
      </div>

      <div className="bg-white/5 border border-white/10 rounded-xl p-4 text-sm space-y-2">
        <h3 className="font-medium">Hard guarantees</h3>
        <ul className="text-xs text-muted-foreground space-y-1.5 list-disc pl-5">
          <li>No service tokens. The MCP server uses your existing cookie auth only.</li>
          <li>No cross-user routing. The server is per-process — it only knows the one user the backend belongs to.</li>
          <li>Localhost-only bind. The server refuses to start on 0.0.0.0 or any LAN IP.</li>
          <li>No destructive tools. delete_account, read_refresh_tokens, change_password, update_email, and export_tokens are forbidden.</li>
        </ul>
      </div>
    </div>
  );
}
