import { FormEvent, useEffect, useState } from "react";
import { Check, Copy, History, KeyRound, Trash2, Upload, X } from "lucide-react";
import {
  api,
  ApiKeyRecord,
  AuditLogEntry,
  LastfmPreview,
  ScopingUser,
  UserProfile,
} from "../api";

interface Props {
  user: UserProfile;
  onUserUpdated: (user: UserProfile) => void;
}

export function SettingsPage({ user, onUserUpdated }: Props) {
  const [timezone, setTimezone] = useState(user.timezone);
  const [minPlaySec, setMinPlaySec] = useState(user.min_play_sec);
  const [allowBlend, setAllowBlend] = useState(user.allow_shared_blend);
  const [saving, setSaving] = useState(false);
  const [statusMsg, setStatusMsg] = useState<string | null>(null);

  const [csvFile, setCsvFile] = useState<File | null>(null);
  const [preview, setPreview] = useState<LastfmPreview | null>(null);
  const [importMsg, setImportMsg] = useState<string | null>(null);

  // API keys & audit log state
  const [keys, setKeys] = useState<ApiKeyRecord[]>([]);
  const [scopingUsers, setScopingUsers] = useState<ScopingUser[]>([]);
  const [keyName, setKeyName] = useState("");
  const [keyScopes, setKeyScopes] = useState<string[]>(["stats:read"]);
  const [keyExpires, setKeyExpires] = useState("");
  const [userAccessMode, setUserAccessMode] = useState<"self" | "selected" | "all">("self");
  const [selectedUserIds, setSelectedUserIds] = useState<string[]>([user.user_id]);
  const [creatingKey, setCreatingKey] = useState(false);
  const [createdToken, setCreatedToken] = useState<string | null>(null);
  const [copiedToken, setCopiedToken] = useState(false);
  const [keyMsg, setKeyMsg] = useState<string | null>(null);
  const [activeLogKey, setActiveLogKey] = useState<ApiKeyRecord | null>(null);
  const [auditLogs, setAuditLogs] = useState<AuditLogEntry[]>([]);
  const [loadingLogs, setLoadingLogs] = useState(false);

  async function refreshKeys() {
    try {
      const res = await api.listApiKeys(user.is_admin);
      setKeys(res.keys);
    } catch {
      // Ignore on initial load error
    }
  }

  useEffect(() => {
    refreshKeys();
    if (user.is_admin) {
      api
        .listKeyUsers()
        .then((r) => setScopingUsers(r.users))
        .catch(() => {});
    }
  }, [user.is_admin]);

  function toggleScope(scope: string) {
    setKeyScopes((prev) =>
      prev.includes(scope) ? prev.filter((s) => s !== scope) : [...prev, scope]
    );
  }

  function toggleSelectedUser(uid: string) {
    setSelectedUserIds((prev) =>
      prev.includes(uid) ? prev.filter((id) => id !== uid) : [...prev, uid]
    );
  }

  async function handleCreateKey(e: FormEvent) {
    e.preventDefault();
    setKeyMsg(null);
    setCreatedToken(null);
    setCopiedToken(false);
    if (keyScopes.length === 0) {
      setKeyMsg("Select at least one scope.");
      return;
    }
    setCreatingKey(true);
    try {
      let allowed: string[] = [user.user_id];
      if (user.is_admin && userAccessMode === "all") {
        allowed = ["*"];
      } else if (user.is_admin && userAccessMode === "selected") {
        allowed = selectedUserIds.length > 0 ? selectedUserIds : [user.user_id];
      }
      const created = await api.createApiKey({
        name: keyName,
        scopes: keyScopes,
        allowed_user_ids: allowed,
        expires_at: keyExpires ? keyExpires : null,
      });
      setCreatedToken(created.token);
      setKeyName("");
      setKeyExpires("");
      await refreshKeys();
    } catch (err) {
      setKeyMsg(err instanceof Error ? err.message : "Failed to create API key");
    } finally {
      setCreatingKey(false);
    }
  }

  async function handleCopyToken() {
    if (!createdToken) return;
    await navigator.clipboard.writeText(createdToken);
    setCopiedToken(true);
    setTimeout(() => setCopiedToken(false), 2000);
  }

  async function handleRevokeKey(keyId: number) {
    setKeyMsg(null);
    try {
      await api.revokeApiKey(keyId);
      await refreshKeys();
      if (activeLogKey?.id === keyId) {
        setActiveLogKey((prev) => (prev ? { ...prev, revoked_at: new Date().toISOString() } : null));
      }
    } catch (err) {
      setKeyMsg(err instanceof Error ? err.message : "Failed to revoke key");
    }
  }

  async function handleViewLogs(key: ApiKeyRecord) {
    setActiveLogKey(key);
    setLoadingLogs(true);
    try {
      const res = await api.getApiKeyLogs(key.id, 100);
      setAuditLogs(res.logs);
    } catch (err) {
      setKeyMsg(err instanceof Error ? err.message : "Failed to load logs");
      setAuditLogs([]);
    } finally {
      setLoadingLogs(false);
    }
  }

  async function savePrefs(e: FormEvent) {
    e.preventDefault();
    setSaving(true);
    setStatusMsg(null);
    try {
      await api.updatePreferences({
        timezone,
        min_play_sec: Number(minPlaySec),
        allow_shared_blend: allowBlend,
      });
      onUserUpdated({
        ...user,
        timezone,
        min_play_sec: Number(minPlaySec),
        allow_shared_blend: allowBlend,
      });
      setStatusMsg("Preferences saved.");
    } catch (err) {
      setStatusMsg(err instanceof Error ? err.message : "Failed to save");
    } finally {
      setSaving(false);
    }
  }

  async function handlePreview() {
    if (!csvFile) return;
    setImportMsg(null);
    try {
      const res = await api.previewLastfm(csvFile);
      setPreview(res);
    } catch (err) {
      setImportMsg(err instanceof Error ? err.message : "Preview failed");
    }
  }

  async function handleCommit() {
    if (!csvFile) return;
    setImportMsg(null);
    try {
      const res = await api.commitLastfm(csvFile);
      setPreview(res);
      setImportMsg(`Imported ${res.new_plays} plays and reconciled ${res.orphan_reconciled} orphans.`);
    } catch (err) {
      setImportMsg(err instanceof Error ? err.message : "Import failed");
    }
  }

  return (
    <div className="max-w-2xl space-y-6">
      <form
        onSubmit={savePrefs}
        className="rounded-2xl bg-surface-900 border border-white/[0.07] p-5 sm:p-6 space-y-4"
      >
        <h2 className="font-display text-lg font-bold text-white">Listening Preferences</h2>

        <div>
          <label className="block text-xs font-medium text-zinc-300 mb-1.5">Display Timezone (IANA)</label>
          <input
            type="text"
            value={timezone}
            onChange={(e) => setTimezone(e.target.value)}
            className="w-full rounded-xl bg-surface-850 border border-white/10 px-3.5 py-2.5 text-sm text-white focus:outline-none focus:border-violet-500"
            placeholder="America/Chicago"
          />
        </div>

        <div>
          <label className="block text-xs font-medium text-zinc-300 mb-1.5">
            Minimum Qualified Play (seconds)
          </label>
          <input
            type="number"
            min={0}
            max={3600}
            value={minPlaySec}
            onChange={(e) => setMinPlaySec(Number(e.target.value))}
            className="w-full rounded-xl bg-surface-850 border border-white/10 px-3.5 py-2.5 text-sm font-mono text-white focus:outline-none focus:border-violet-500"
          />
        </div>

        <label className="flex items-start gap-3 pt-1 cursor-pointer">
          <input
            type="checkbox"
            checked={allowBlend}
            onChange={(e) => setAllowBlend(e.target.checked)}
            className="mt-0.5 w-4 h-4 accent-violet-600 rounded"
          />
          <span className="text-sm text-zinc-200 leading-snug">
            Allow Partner Blend (opt in to aggregated comparisons with other opted-in users)
          </span>
        </label>

        {statusMsg && <p className="text-sm text-violet-300">{statusMsg}</p>}

        <button
          type="submit"
          disabled={saving}
          className="pressable px-4 py-2.5 rounded-xl bg-violet-600 hover:bg-violet-500 text-sm font-semibold text-white disabled:opacity-50"
        >
          {saving ? "Saving..." : "Save Preferences"}
        </button>
      </form>

      <div className="rounded-2xl bg-surface-900 border border-white/[0.07] p-5 sm:p-6 space-y-4">
        <div className="flex items-center gap-2.5">
          <Upload className="w-5 h-5 text-amber-400" />
          <h2 className="font-display text-lg font-bold text-white">Last.fm CSV Import</h2>
        </div>
        <p className="text-sm text-zinc-400 leading-relaxed">
          Backfill plays from before Playback Reporting was installed and reconcile orphaned Jellyfin
          tracks within ±120s.
        </p>

        <input
          type="file"
          accept=".csv,text/csv"
          onChange={(e) => {
            setCsvFile(e.target.files?.[0] || null);
            setPreview(null);
            setImportMsg(null);
          }}
          className="block w-full text-sm text-zinc-300 file:mr-4 file:py-2 file:px-4 file:rounded-xl file:border-0 file:bg-surface-800 file:text-zinc-200 hover:file:bg-surface-850"
        />

        <div className="flex flex-wrap gap-2">
          <button
            type="button"
            disabled={!csvFile}
            onClick={handlePreview}
            className="pressable px-4 py-2.5 rounded-xl bg-surface-800 hover:bg-zinc-700 text-sm font-medium text-white disabled:opacity-40"
          >
            Preview Deduplication
          </button>
          <button
            type="button"
            disabled={!csvFile}
            onClick={handleCommit}
            className="pressable px-4 py-2.5 rounded-xl bg-gradient-to-r from-violet-600 to-rose-500 text-sm font-semibold text-white disabled:opacity-40"
          >
            Commit Import
          </button>
        </div>

        {preview && (
          <div className="grid grid-cols-2 sm:grid-cols-4 gap-2.5 pt-2 text-center">
            <div className="rounded-xl bg-surface-850 border border-white/[0.06] p-3">
              <div className="font-mono text-lg font-bold tabular-nums">{preview.total_parsed}</div>
              <div className="text-xs text-zinc-400">Parsed</div>
            </div>
            <div className="rounded-xl bg-surface-850 border border-white/[0.06] p-3">
              <div className="font-mono text-lg font-bold text-emerald-400 tabular-nums">
                {preview.new_plays}
              </div>
              <div className="text-xs text-zinc-400">New Plays</div>
            </div>
            <div className="rounded-xl bg-surface-850 border border-white/[0.06] p-3">
              <div className="font-mono text-lg font-bold text-amber-400 tabular-nums">
                {preview.duplicates}
              </div>
              <div className="text-xs text-zinc-400">Duplicates</div>
            </div>
            <div className="rounded-xl bg-surface-850 border border-white/[0.06] p-3">
              <div className="font-mono text-lg font-bold text-cyan-400 tabular-nums">
                {preview.orphan_reconciled}
              </div>
              <div className="text-xs text-zinc-400">Orphans Fixed</div>
            </div>
          </div>
        )}

        {importMsg && <p className="text-sm text-emerald-300">{importMsg}</p>}
      </div>

      {/* API Keys & Metadata Audit Log */}
      <div className="rounded-2xl bg-surface-900 border border-white/[0.07] p-5 sm:p-6 space-y-5">
        <div className="flex items-center gap-2.5">
          <KeyRound className="w-5 h-5 text-violet-400" />
          <h2 className="font-display text-lg font-bold text-white">API Keys & Audit Log</h2>
        </div>

        <form onSubmit={handleCreateKey} className="space-y-4 rounded-xl bg-surface-850 border border-white/[0.06] p-4">
          <div className="grid grid-cols-1 sm:grid-cols-2 gap-3">
            <div>
              <label className="block text-xs font-medium text-zinc-300 mb-1.5">Key Name</label>
              <input
                type="text"
                required
                maxLength={80}
                value={keyName}
                onChange={(e) => setKeyName(e.target.value)}
                placeholder="e.g. Claude Playlist Agent"
                className="w-full rounded-xl bg-surface-900 border border-white/10 px-3 py-2 text-sm text-white focus:outline-none focus:border-violet-500"
              />
            </div>
            <div>
              <label className="block text-xs font-medium text-zinc-300 mb-1.5">
                Expires (optional)
              </label>
              <input
                type="date"
                value={keyExpires}
                onChange={(e) => setKeyExpires(e.target.value)}
                className="w-full rounded-xl bg-surface-900 border border-white/10 px-3 py-2 text-sm text-white focus:outline-none focus:border-violet-500"
              />
            </div>
          </div>

          <div className="space-y-1.5">
            <span className="block text-xs font-medium text-zinc-300">Scopes</span>
            <div className="flex flex-wrap gap-3 text-sm">
              {(["stats:read", "blend:read", ...(user.is_admin ? ["admin"] : [])] as const).map(
                (scope) => (
                  <label key={scope} className="flex items-center gap-2 cursor-pointer text-zinc-200">
                    <input
                      type="checkbox"
                      checked={keyScopes.includes(scope)}
                      onChange={() => toggleScope(scope)}
                      className="w-4 h-4 accent-violet-600 rounded"
                    />
                    <span className="font-mono text-xs">{scope}</span>
                  </label>
                )
              )}
            </div>
          </div>

          {user.is_admin && (
            <div className="space-y-2">
              <span className="block text-xs font-medium text-zinc-300">Accessible Users</span>
              <div className="flex flex-wrap gap-3 text-xs text-zinc-200">
                {(
                  [
                    ["self", "Only me"],
                    ["selected", "Selected users"],
                    ["all", "All users (*)"],
                  ] as const
                ).map(([mode, label]) => (
                  <label key={mode} className="flex items-center gap-1.5 cursor-pointer">
                    <input
                      type="radio"
                      name="userAccessMode"
                      checked={userAccessMode === mode}
                      onChange={() => setUserAccessMode(mode)}
                      className="accent-violet-600"
                    />
                    <span>{label}</span>
                  </label>
                ))}
              </div>
              {userAccessMode === "selected" && scopingUsers.length > 0 && (
                <div className="flex flex-wrap gap-2 pt-1">
                  {scopingUsers.map((u) => (
                    <label
                      key={u.user_id}
                      className="flex items-center gap-1.5 px-2.5 py-1 rounded-lg bg-surface-900 border border-white/10 text-xs text-zinc-200 cursor-pointer"
                    >
                      <input
                        type="checkbox"
                        checked={selectedUserIds.includes(u.user_id)}
                        onChange={() => toggleSelectedUser(u.user_id)}
                        className="accent-violet-600"
                      />
                      <span>{u.display_name}</span>
                    </label>
                  ))}
                </div>
              )}
            </div>
          )}

          <button
            type="submit"
            disabled={creatingKey}
            className="pressable px-4 py-2 rounded-xl bg-violet-600 hover:bg-violet-500 text-sm font-semibold text-white disabled:opacity-50"
          >
            {creatingKey ? "Creating..." : "Create API Key"}
          </button>
        </form>

        {createdToken && (
          <div className="rounded-xl bg-emerald-950/50 border border-emerald-500/30 p-4 space-y-2">
            <div className="flex items-center justify-between gap-2">
              <span className="text-xs font-semibold text-emerald-300">
                Copy this key now — it will not be shown again
              </span>
              <button
                type="button"
                onClick={handleCopyToken}
                className="pressable flex items-center gap-1.5 px-2.5 py-1 rounded-lg bg-emerald-600/30 hover:bg-emerald-600/50 text-xs text-emerald-100"
              >
                {copiedToken ? <Check className="w-3.5 h-3.5" /> : <Copy className="w-3.5 h-3.5" />}
                {copiedToken ? "Copied" : "Copy"}
              </button>
            </div>
            <code className="block break-all rounded-lg bg-black/40 px-3 py-2 text-xs font-mono text-emerald-200">
              {createdToken}
            </code>
          </div>
        )}

        {keyMsg && <p className="text-sm text-rose-300">{keyMsg}</p>}

        {/* Keys List */}
        <div className="space-y-2">
          {keys.length === 0 ? (
            <p className="text-xs text-zinc-500">No API keys created yet.</p>
          ) : (
            keys.map((k) => (
              <div
                key={k.id}
                className="rounded-xl bg-surface-850 border border-white/[0.06] p-3.5 flex flex-wrap items-center justify-between gap-3"
              >
                <div className="min-w-0 space-y-1">
                  <div className="flex flex-wrap items-center gap-2">
                    <span className="text-sm font-semibold text-white">{k.name}</span>
                    <code className="text-[11px] font-mono text-zinc-400 bg-surface-900 px-1.5 py-0.5 rounded">
                      {k.key_prefix}…
                    </code>
                    {k.revoked_at && (
                      <span className="text-[10px] font-semibold uppercase tracking-wide px-1.5 py-0.5 rounded bg-rose-500/20 text-rose-300">
                        Revoked
                      </span>
                    )}
                  </div>
                  <div className="flex flex-wrap gap-1.5 text-[11px] text-zinc-400">
                    {k.scopes.map((s) => (
                      <span key={s} className="font-mono px-1.5 py-0.5 rounded bg-violet-500/15 text-violet-300">
                        {s}
                      </span>
                    ))}
                    <span>
                      · Users:{" "}
                      {k.allowed_user_ids.includes("*")
                        ? "All (*)"
                        : `${k.allowed_user_ids.length}`}
                    </span>
                    {k.last_used_at && <span>· Last used: {k.last_used_at.slice(0, 16).replace("T", " ")}</span>}
                    {k.expires_at && <span>· Expires: {k.expires_at.slice(0, 10)}</span>}
                  </div>
                </div>
                <div className="flex items-center gap-2 shrink-0">
                  <button
                    type="button"
                    onClick={() => handleViewLogs(k)}
                    className="pressable flex items-center gap-1.5 px-2.5 py-1.5 rounded-lg bg-surface-900 border border-white/10 hover:bg-surface-800 text-xs text-zinc-200"
                  >
                    <History className="w-3.5 h-3.5" />
                    Logs
                  </button>
                  {!k.revoked_at && (
                    <button
                      type="button"
                      onClick={() => handleRevokeKey(k.id)}
                      className="pressable flex items-center gap-1.5 px-2.5 py-1.5 rounded-lg bg-rose-500/15 border border-rose-500/30 hover:bg-rose-500/25 text-xs text-rose-300"
                    >
                      <Trash2 className="w-3.5 h-3.5" />
                      Revoke
                    </button>
                  )}
                </div>
              </div>
            ))
          )}
        </div>

        {/* Audit Log Viewer */}
        {activeLogKey && (
          <div className="rounded-xl bg-surface-850 border border-white/[0.08] p-4 space-y-3">
            <div className="flex items-center justify-between gap-2">
              <div className="text-sm font-semibold text-white">
                Audit Log — {activeLogKey.name}{" "}
                <span className="text-xs font-normal text-zinc-400">(metadata only)</span>
              </div>
              <button
                type="button"
                onClick={() => setActiveLogKey(null)}
                className="p-1 rounded-lg hover:bg-surface-800 text-zinc-400 hover:text-white"
              >
                <X className="w-4 h-4" />
              </button>
            </div>
            {loadingLogs ? (
              <p className="text-xs text-zinc-400">Loading logs…</p>
            ) : auditLogs.length === 0 ? (
              <p className="text-xs text-zinc-500">No recorded calls for this key yet.</p>
            ) : (
              <div className="overflow-x-auto max-h-64 overflow-y-auto">
                <table className="w-full text-left text-xs font-mono">
                  <thead className="text-zinc-400 border-b border-white/[0.06]">
                    <tr>
                      <th className="py-1.5 pr-3">Time (UTC)</th>
                      <th className="py-1.5 pr-3">Via</th>
                      <th className="py-1.5 pr-3">Action</th>
                      <th className="py-1.5 pr-3">User</th>
                      <th className="py-1.5 pr-3">Status</th>
                      <th className="py-1.5 text-right">ms</th>
                    </tr>
                  </thead>
                  <tbody className="divide-y divide-white/[0.04] text-zinc-300">
                    {auditLogs.map((log) => (
                      <tr key={log.id}>
                        <td className="py-1.5 pr-3 whitespace-nowrap text-zinc-400">
                          {log.created_at.slice(0, 19).replace("T", " ")}
                        </td>
                        <td className="py-1.5 pr-3 uppercase text-[10px]">{log.transport}</td>
                        <td className="py-1.5 pr-3 text-violet-300 whitespace-nowrap">{log.action}</td>
                        <td className="py-1.5 pr-3 text-zinc-400">{log.target_user_id ?? "—"}</td>
                        <td
                          className={`py-1.5 pr-3 tabular-nums ${
                            log.status_code >= 400 ? "text-rose-400" : "text-emerald-400"
                          }`}
                        >
                          {log.status_code}
                        </td>
                        <td className="py-1.5 text-right tabular-nums text-zinc-400">
                          {log.duration_ms}
                        </td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            )}
          </div>
        )}
      </div>
    </div>
  );
}
