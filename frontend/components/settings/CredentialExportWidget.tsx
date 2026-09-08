/**
 * CredentialExportWidget — v5.9.0
 *
 * Settings widget for exporting + importing
 * encrypted credential bundles. The user can:
 * - Export their active OAuth credentials to an
 *   encrypted JSON file (.dt-export) with a
 *   password of their choice
 * - Import a previously-exported bundle to restore
 *   credentials (e.g. on a new machine)
 *
 * The encryption is Fernet with a key derived from
 * the password via PBKDF2-HMAC-SHA256 (480000
 * iterations, OWASP 2023).
 */
"use client";

import { useState, useRef } from "react";
import { api, apiPost, ApiError } from "../../app/api-client";
import { Loader2, Download, Upload, AlertTriangle } from "lucide-react";

type ExportResponse = {
  ok: boolean;
  filename: string;
  data: string;
  size_bytes: number;
};

type ImportResponse = {
  ok: boolean;
  imported: number;
  user_id: string;
};

export function CredentialExportWidget({ userId = "default" }: { userId?: string }) {
  const [password, setPassword] = useState("");
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const [result, setResult] = useState<string | null>(null);
  const fileInputRef = useRef<HTMLInputElement | null>(null);

  async function exportNow() {
    if (!password) {
      setError("Please enter a password to encrypt the export.");
      return;
    }
    setBusy(true);
    setError(null);
    try {
      const response = await apiPost<ExportResponse>(
        "/api/credentials/export",
        { user_id: userId, password },
      );
      // Trigger a download
      const blob = new Blob(
        [Uint8Array.from(atob(response.data), (c) => c.charCodeAt(0))],
        { type: "application/octet-stream" },
      );
      const url = URL.createObjectURL(blob);
      const a = document.createElement("a");
      a.href = url;
      a.download = response.filename;
      document.body.appendChild(a);
      a.click();
      document.body.removeChild(a);
      URL.revokeObjectURL(url);
      setResult(
        `Exported ${Math.round(response.size_bytes / 1024)} KB to ${response.filename}`,
      );
    } catch (e) {
      setError(e instanceof ApiError ? e.message : String(e));
    } finally {
      setBusy(false);
    }
  }

  async function importFile(e: React.ChangeEvent<HTMLInputElement>) {
    const file = e.target.files?.[0];
    if (!file) return;
    if (!password) {
      setError("Please enter the password the export was encrypted with.");
      return;
    }
    setBusy(true);
    setError(null);
    try {
      const formData = new FormData();
      formData.append("file", file);
      formData.append("password", password);
      formData.append("user_id", userId);
      // Need to use raw fetch for multipart upload
      const res = await fetch("/api/credentials/import", {
        method: "POST",
        body: formData,
      });
      if (!res.ok) {
        const err = await res.json();
        throw new Error(
          err.detail?.message || `HTTP ${res.status}`,
        );
      }
      const data: ImportResponse = await res.json();
      setResult(
        `Imported ${data.imported} credentials successfully.`,
      );
    } catch (e) {
      setError(e instanceof Error ? e.message : String(e));
    } finally {
      setBusy(false);
      if (fileInputRef.current) fileInputRef.current.value = "";
    }
  }

  return (
    <div className="rounded-lg border border-gray-200 bg-white p-4 space-y-3">
      <h3 className="text-base font-semibold text-gray-900">
        Credential export / import
      </h3>
      <p className="text-sm text-gray-500">
        Save your active OAuth credentials to an
        encrypted JSON file you can store in your
        password manager or on an encrypted USB drive.
        The file is Fernet-encrypted with a key derived
        from your password via PBKDF2-HMAC-SHA256
        (480000 iterations, OWASP 2023).
      </p>
      <label className="block">
        <span className="block text-xs font-medium text-gray-700">
          Password (used to encrypt the export)
        </span>
        <input
          type="password"
          value={password}
          onChange={(e) => setPassword(e.target.value)}
          className="mt-0.5 block w-full rounded-md border border-gray-300 px-2 py-1 text-sm"
          placeholder="Choose a strong password"
        />
      </label>
      {error && (
        <div className="rounded-md border border-red-200 bg-red-50 p-3 text-sm text-red-800">
          {error}
        </div>
      )}
      {result && (
        <div className="rounded-md border border-green-200 bg-green-50 p-3 text-sm text-green-800">
          {result}
        </div>
      )}
      <div className="flex flex-wrap gap-2">
        <button
          onClick={exportNow}
          disabled={busy}
          className="inline-flex items-center gap-1 rounded-md bg-blue-600 px-3 py-1.5 text-sm font-medium text-white hover:bg-blue-700 disabled:opacity-50"
        >
          {busy ? (
            <Loader2 className="h-3.5 w-3.5 animate-spin" />
          ) : (
            <Download className="h-3.5 w-3.5" />
          )}
          Export
        </button>
        <label className="inline-flex items-center gap-1 rounded-md border border-gray-300 bg-white px-3 py-1.5 text-sm font-medium text-gray-700 hover:bg-gray-50 cursor-pointer">
          {busy ? (
            <Loader2 className="h-3.5 w-3.5 animate-spin" />
          ) : (
            <Upload className="h-3.5 w-3.5" />
          )}
          Import
          <input
            ref={fileInputRef}
            type="file"
            accept=".dt-export,.json"
            onChange={importFile}
            className="hidden"
            disabled={busy}
          />
        </label>
      </div>
      <p className="text-xs text-gray-500 flex items-center gap-1">
        <AlertTriangle className="h-3 w-3" />
        The password is not stored anywhere. If you
        forget it, the export is unrecoverable.
      </p>
    </div>
  );
}
