import { useEffect, useState } from "react";
import { RefreshCw, Sparkles } from "lucide-react";
import { AdminStatus, api, CopyTemplate } from "../api";

export function AdminPage() {
  const [status, setStatus] = useState<AdminStatus | null>(null);
  const [templates, setTemplates] = useState<CopyTemplate[]>([]);
  const [msg, setMsg] = useState<string | null>(null);

  async function refresh() {
    const [st, cp] = await Promise.all([api.adminStatus(), api.adminCopy()]);
    setStatus(st);
    setTemplates(cp.templates);
  }

  useEffect(() => {
    refresh().catch(() => {});
  }, []);

  async function runSync(full: boolean) {
    setMsg("Running sync...");
    try {
      const res = await api.adminSync(full);
      setMsg(`Sync complete: ${JSON.stringify(res)}`);
      await refresh();
    } catch (err) {
      setMsg(err instanceof Error ? err.message : "Sync failed");
    }
  }

  async function runTagging(mode: "untagged" | "upgrade_legacy") {
    setMsg(
      mode === "upgrade_legacy"
        ? "Upgrading legacy artist tags with MusicBrainz/Last.fm grounding..."
        : "Tagging untagged artists via grounded OpenRouter pipeline..."
    );
    try {
      const res = await api.adminTagVibes({ mode });
      setMsg(`Vibe tagging (${mode}): ${JSON.stringify(res)}`);
      await refresh();
    } catch (err) {
      setMsg(err instanceof Error ? err.message : "Tagging failed");
    }
  }

  async function saveTemplate(t: CopyTemplate) {
    await api.adminUpdateCopy(t.template_key, t.headline, t.subtext);
    setMsg(`Saved template "${t.template_key}".`);
  }

  return (
    <div className="space-y-6 max-w-3xl">
      <div className="rounded-2xl bg-surface-900 border border-white/[0.07] p-5 sm:p-6 space-y-4">
        <h2 className="font-display text-lg font-bold text-white">System &amp; Sync Health</h2>

        {status && (
          <>
            <div className="grid grid-cols-2 sm:grid-cols-3 gap-3 text-sm">
              <div className="rounded-xl bg-surface-850 border border-white/[0.06] p-3.5">
                <div className="text-xs text-zinc-400">Last RowID</div>
                <div className="font-mono text-lg font-bold tabular-nums text-white mt-0.5">
                  {status.sync_state.last_synced_rowid ?? "0"}
                </div>
              </div>
              <div className="rounded-xl bg-surface-850 border border-white/[0.06] p-3.5">
                <div className="text-xs text-zinc-400">Users</div>
                <div className="font-mono text-lg font-bold tabular-nums text-white mt-0.5">
                  {status.user_count}
                </div>
              </div>
              <div className="rounded-xl bg-surface-850 border border-white/[0.06] p-3.5">
                <div className="text-xs text-zinc-400">Total Plays</div>
                <div className="font-mono text-lg font-bold tabular-nums text-white mt-0.5">
                  {status.play_count}
                </div>
              </div>
              <div className="rounded-xl bg-surface-850 border border-white/[0.06] p-3.5">
                <div className="text-xs text-zinc-400">Untagged Artists</div>
                <div className="font-mono text-lg font-bold tabular-nums text-amber-300 mt-0.5">
                  {status.untagged_artists}
                </div>
              </div>
              <div className="rounded-xl bg-surface-850 border border-white/[0.06] p-3.5">
                <div className="text-xs text-zinc-400">Legacy Tags (v1)</div>
                <div className="font-mono text-lg font-bold tabular-nums text-violet-300 mt-0.5">
                  {status.legacy_vibes_count}
                </div>
              </div>
              <div className="rounded-xl bg-surface-850 border border-white/[0.06] p-3.5">
                <div className="text-xs text-zinc-400">Low Confidence</div>
                <div className="font-mono text-lg font-bold tabular-nums text-rose-300 mt-0.5">
                  {status.low_confidence_count}
                </div>
              </div>
            </div>
            <div className="flex flex-wrap gap-2 text-[11px] font-mono">
              <span
                className={`px-2.5 py-1 rounded-full border ${
                  status.musicbrainz_enabled
                    ? "bg-emerald-500/15 border-emerald-500/30 text-emerald-300"
                    : "bg-surface-850 border-white/10 text-zinc-500"
                }`}
              >
                MusicBrainz: {status.musicbrainz_enabled ? "ON" : "OFF"}
              </span>
              <span
                className={`px-2.5 py-1 rounded-full border ${
                  status.lastfm_configured
                    ? "bg-emerald-500/15 border-emerald-500/30 text-emerald-300"
                    : "bg-surface-850 border-white/10 text-zinc-400"
                }`}
              >
                Last.fm: {status.lastfm_configured ? "ON" : "UNSET"}
              </span>
              <span
                className={`px-2.5 py-1 rounded-full border ${
                  status.openrouter_configured && status.web_fallback_enabled
                    ? "bg-cyan-500/15 border-cyan-500/30 text-cyan-300"
                    : "bg-surface-850 border-white/10 text-zinc-400"
                }`}
              >
                Web Fallback: {status.openrouter_configured && status.web_fallback_enabled ? "ON" : "OFF"}
              </span>
            </div>
          </>
        )}

        <div className="flex flex-wrap gap-2">
          <button
            onClick={() => runSync(false)}
            className="pressable flex items-center gap-2 px-4 py-2.5 rounded-xl bg-violet-600 hover:bg-violet-500 text-sm font-semibold text-white"
          >
            <RefreshCw className="w-4 h-4" /> Incremental Sync
          </button>
          <button
            onClick={() => runSync(true)}
            className="pressable px-4 py-2.5 rounded-xl bg-surface-800 hover:bg-zinc-700 text-sm font-medium text-white"
          >
            Full Backfill
          </button>
          <button
            onClick={() => runTagging("untagged")}
            className="pressable flex items-center gap-2 px-4 py-2.5 rounded-xl bg-gradient-to-r from-violet-600 to-rose-500 text-sm font-semibold text-white"
          >
            <Sparkles className="w-4 h-4" /> Tag Untagged ({status?.untagged_artists ?? 0})
          </button>
          <button
            onClick={() => runTagging("upgrade_legacy")}
            className="pressable flex items-center gap-2 px-4 py-2.5 rounded-xl bg-surface-800 hover:bg-zinc-700 text-sm font-medium text-white"
          >
            <Sparkles className="w-4 h-4 text-violet-300" /> Upgrade Legacy ({status?.legacy_vibes_count ?? 0})
          </button>
        </div>

        {msg && (
          <p className="text-xs font-mono text-zinc-300 bg-surface-850 border border-white/[0.06] p-3 rounded-xl break-all">
            {msg}
          </p>
        )}
      </div>

      <div className="rounded-2xl bg-surface-900 border border-white/[0.07] p-5 sm:p-6 space-y-4">
        <h2 className="font-display text-lg font-bold text-white">Wrapped Copy Templates</h2>
        <div className="space-y-3">
          {templates.map((t, idx) => (
            <div
              key={t.template_key}
              className="rounded-xl bg-surface-850 border border-white/[0.06] p-4 space-y-2.5"
            >
              <div className="text-xs font-mono text-violet-400">{t.template_key}</div>
              <input
                type="text"
                value={t.headline}
                onChange={(e) => {
                  const next = [...templates];
                  next[idx] = { ...t, headline: e.target.value };
                  setTemplates(next);
                }}
                className="w-full rounded-xl bg-surface-900 border border-white/10 px-3 py-2 text-sm text-white focus:outline-none focus:border-violet-500"
              />
              <input
                type="text"
                value={t.subtext}
                onChange={(e) => {
                  const next = [...templates];
                  next[idx] = { ...t, subtext: e.target.value };
                  setTemplates(next);
                }}
                className="w-full rounded-xl bg-surface-900 border border-white/10 px-3 py-2 text-xs text-zinc-300 focus:outline-none focus:border-violet-500"
              />
              <button
                onClick={() => saveTemplate(t)}
                className="pressable px-3.5 py-1.5 rounded-lg bg-surface-800 hover:bg-zinc-700 text-xs font-medium text-white"
              >
                Save
              </button>
            </div>
          ))}
        </div>
      </div>
    </div>
  );
}
