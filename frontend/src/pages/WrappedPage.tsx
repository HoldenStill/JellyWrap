import { useEffect, useState } from "react";
import { Calendar, Disc3, Play, Sparkles } from "lucide-react";
import { api, WrappedPayload } from "../api";
import { WrappedDeck } from "../components/WrappedDeck";

const PRESETS = [
  { key: String(new Date().getFullYear()), label: String(new Date().getFullYear()) },
  { key: String(new Date().getFullYear() - 1), label: String(new Date().getFullYear() - 1) },
  { key: "ytd", label: "Year to Date" },
  { key: "all", label: "All Time" },
];

export function WrappedPage() {
  const currentYear = String(new Date().getFullYear());
  const [periodKey, setPeriodKey] = useState(currentYear);
  const [showCustom, setShowCustom] = useState(false);
  const [start, setStart] = useState("");
  const [end, setEnd] = useState("");
  const [snapshots, setSnapshots] = useState<{ period_key: string; generated_at: string }[]>([]);
  const [active, setActive] = useState<WrappedPayload | null>(null);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    api.listWrapped().then((r) => setSnapshots(r.snapshots)).catch(() => {});
  }, []);

  async function generate() {
    if (!periodKey.trim()) return;
    setLoading(true);
    setError(null);
    try {
      const payload = await api.generateWrapped(
        periodKey.trim(),
        showCustom && start ? start : undefined,
        showCustom && end ? end : undefined
      );
      setActive(payload);
      const list = await api.listWrapped();
      setSnapshots(list.snapshots);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to generate Wrapped");
    } finally {
      setLoading(false);
    }
  }

  async function loadSnapshot(key: string) {
    setLoading(true);
    setError(null);
    try {
      setActive(await api.getWrapped(key));
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to load snapshot");
    } finally {
      setLoading(false);
    }
  }

  return (
    <div className="space-y-8">
      {/* Hero Generator Card */}
      <section className="relative overflow-hidden rounded-3xl bg-gradient-to-br from-violet-950/50 via-surface-900 to-amber-950/20 border border-white/[0.08] p-6 md:p-8 space-y-6">
        <div className="max-w-xl space-y-2">
          <h1 className="font-display text-3xl md:text-4xl font-extrabold tracking-tight text-white">
            Your Listening Story
          </h1>
          <p className="text-sm text-zinc-400 leading-relaxed">
            Generate a full-screen interactive recap of your top artists, heavy rotation tracks,
            listening clock, and sonic aura.
          </p>
        </div>

        <div className="space-y-4">
          <div className="flex flex-wrap items-center gap-2">
            {PRESETS.map((p) => {
              const selected = periodKey === p.key && !showCustom;
              return (
                <button
                  key={p.key}
                  type="button"
                  onClick={() => {
                    setPeriodKey(p.key);
                    setShowCustom(false);
                  }}
                  className={`pressable px-3.5 py-2 rounded-xl text-xs font-semibold border ${
                    selected
                      ? "bg-white text-surface-950 border-white"
                      : "bg-surface-850 text-zinc-300 border-white/[0.08] hover:border-white/20"
                  }`}
                >
                  {p.label}
                </button>
              );
            })}

            <button
              type="button"
              onClick={() => setShowCustom((s) => !s)}
              className={`pressable flex items-center gap-1.5 px-3.5 py-2 rounded-xl text-xs font-semibold border ${
                showCustom
                  ? "bg-violet-600/25 text-violet-200 border-violet-400/40"
                  : "bg-surface-850 text-zinc-300 border-white/[0.08] hover:border-white/20"
              }`}
            >
              <Calendar className="w-3.5 h-3.5" />
              Custom range
            </button>
          </div>

          {showCustom && (
            <div className="grid grid-cols-1 sm:grid-cols-3 gap-3 p-4 rounded-2xl bg-surface-950/60 border border-white/[0.07]">
              <div>
                <label className="block text-xs text-zinc-400 mb-1">Period Label</label>
                <input
                  type="text"
                  value={periodKey}
                  onChange={(e) => setPeriodKey(e.target.value)}
                  placeholder="e.g. summer-2026"
                  className="w-full rounded-xl bg-surface-850 border border-white/10 px-3 py-2 text-sm text-white focus:outline-none focus:border-violet-500"
                />
              </div>
              <div>
                <label className="block text-xs text-zinc-400 mb-1">Start Date</label>
                <input
                  type="date"
                  value={start}
                  onChange={(e) => setStart(e.target.value)}
                  className="w-full rounded-xl bg-surface-850 border border-white/10 px-3 py-2 text-sm text-white focus:outline-none focus:border-violet-500"
                />
              </div>
              <div>
                <label className="block text-xs text-zinc-400 mb-1">End Date</label>
                <input
                  type="date"
                  value={end}
                  onChange={(e) => setEnd(e.target.value)}
                  className="w-full rounded-xl bg-surface-850 border border-white/10 px-3 py-2 text-sm text-white focus:outline-none focus:border-violet-500"
                />
              </div>
            </div>
          )}

          {error && <p className="text-xs text-rose-400">{error}</p>}

          <button
            type="button"
            onClick={generate}
            disabled={loading}
            className="pressable inline-flex items-center justify-center gap-2 px-5 py-3 rounded-xl bg-gradient-to-r from-violet-600 to-rose-500 text-sm font-semibold text-white shadow-lg shadow-violet-950/50 disabled:opacity-50"
          >
            <Sparkles className="w-4 h-4" />
            {loading ? "Building your story..." : `Launch ${periodKey} Wrapped`}
          </button>
        </div>
      </section>

      {/* Saved Snapshots Archive */}
      {snapshots.length > 0 && (
        <section className="space-y-3">
          <h2 className="text-sm font-semibold text-zinc-300">Saved Stories</h2>
          <div className="grid grid-cols-1 sm:grid-cols-2 md:grid-cols-3 gap-3">
            {snapshots.map((s) => (
              <button
                key={s.period_key}
                type="button"
                onClick={() => loadSnapshot(s.period_key)}
                className="pressable hover-lift flex items-center justify-between gap-3 p-4 rounded-2xl bg-surface-900 border border-white/[0.08] hover:border-violet-500/40 text-left"
              >
                <div className="flex items-center gap-3 min-w-0">
                  <div className="w-10 h-10 rounded-xl bg-gradient-to-br from-violet-600/30 to-amber-500/20 border border-white/10 flex items-center justify-center shrink-0">
                    <Disc3 className="w-5 h-5 text-violet-300" />
                  </div>
                  <div className="min-w-0">
                    <div className="font-display font-bold text-base text-white truncate">
                      {s.period_key}
                    </div>
                    <div className="text-xs text-zinc-400 font-mono tabular-nums">
                      {s.generated_at.slice(0, 10)}
                    </div>
                  </div>
                </div>
                <span className="p-2 rounded-full bg-white/5 text-zinc-300 shrink-0">
                  <Play className="w-3.5 h-3.5" />
                </span>
              </button>
            ))}
          </div>
        </section>
      )}

      {active && <WrappedDeck data={active} onClose={() => setActive(null)} />}
    </div>
  );
}
