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

  async function runTagging() {
    setMsg("Tagging untagged artists via OpenRouter...");
    try {
      const res = await api.adminTagVibes();
      setMsg(`Vibe tagging: ${JSON.stringify(res)}`);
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
          <div className="grid grid-cols-2 sm:grid-cols-4 gap-3 text-sm">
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
          </div>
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
            onClick={runTagging}
            className="pressable flex items-center gap-2 px-4 py-2.5 rounded-xl bg-gradient-to-r from-violet-600 to-rose-500 text-sm font-semibold text-white"
          >
            <Sparkles className="w-4 h-4" /> Tag Vibes ({status?.untagged_artists ?? 0})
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
