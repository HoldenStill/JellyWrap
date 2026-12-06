import { FormEvent, useState } from "react";
import { Upload } from "lucide-react";
import { api, LastfmPreview, UserProfile } from "../api";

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
    </div>
  );
}
