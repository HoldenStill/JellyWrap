import { useEffect, useState } from "react";
import { AnimatePresence, motion, useReducedMotion } from "framer-motion";
import {
  Area,
  AreaChart,
  CartesianGrid,
  Line,
  LineChart,
  ResponsiveContainer,
  Tooltip,
  XAxis,
  YAxis,
} from "recharts";
import { Flame, Headphones, Sparkles, Timer, Users, X } from "lucide-react";
import {
  api,
  ArtistDetail,
  DeviceStat,
  OverviewStats,
  TopAlbum,
  TopArtist,
  TopTrack,
  VibeData,
} from "../api";
import { ArtImage } from "../components/ArtImage";
import { Heatmap } from "../components/Heatmap";

const RANGES = [
  { key: "7d", label: "7D" },
  { key: "30d", label: "30D" },
  { key: "6m", label: "6M" },
  { key: "ytd", label: "YTD" },
  { key: "all", label: "All Time" },
  { key: "custom", label: "Custom" },
];

export function DashboardPage() {
  const reduceMotion = useReducedMotion();
  const [rangeKey, setRangeKey] = useState("30d");
  const [customStart, setCustomStart] = useState("");
  const [customEnd, setCustomEnd] = useState("");
  const [sortBy, setSortBy] = useState<"minutes" | "plays">("minutes");
  const [tab, setTab] = useState<"artists" | "albums" | "tracks">("artists");

  const [overview, setOverview] = useState<OverviewStats | null>(null);
  const [artists, setArtists] = useState<TopArtist[]>([]);
  const [albums, setAlbums] = useState<TopAlbum[]>([]);
  const [tracks, setTracks] = useState<TopTrack[]>([]);
  const [matrix, setMatrix] = useState<number[][]>([]);
  const [vibes, setVibes] = useState<VibeData | null>(null);
  const [devices, setDevices] = useState<DeviceStat[]>([]);
  const [selectedArtist, setSelectedArtist] = useState<ArtistDetail | null>(null);

  const queryStr =
    rangeKey === "custom" && customStart && customEnd
      ? `range=custom&start=${encodeURIComponent(customStart)}&end=${encodeURIComponent(customEnd)}`
      : `range=${rangeKey === "custom" ? "30d" : rangeKey}`;

  useEffect(() => {
    let active = true;
    Promise.all([
      api.overview(queryStr),
      api.top<TopArtist>("artists", sortBy, queryStr),
      api.top<TopAlbum>("albums", sortBy, queryStr),
      api.top<TopTrack>("tracks", sortBy, queryStr),
      api.heatmap(queryStr),
      api.vibes(queryStr),
      api.devices(queryStr),
    ])
      .then(([ov, ar, al, tr, hm, vb, dv]) => {
        if (!active) return;
        setOverview(ov);
        setArtists(ar.items);
        setAlbums(al.items);
        setTracks(tr.items);
        setMatrix(hm.matrix);
        setVibes(vb);
        setDevices(dv.devices);
      })
      .catch(() => {});
    return () => {
      active = false;
    };
  }, [queryStr, sortBy]);

  useEffect(() => {
    if (!selectedArtist) return;
    const onKey = (e: KeyboardEvent) => {
      if (e.key === "Escape") setSelectedArtist(null);
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [selectedArtist]);

  async function openArtist(id: number | null) {
    if (!id) return;
    const detail = await api.artistDetail(id);
    setSelectedArtist(detail);
  }

  const maxArtistVal = Math.max(1, artists[0]?.[sortBy] ?? 1);
  const maxAlbumVal = Math.max(1, albums[0]?.[sortBy] ?? 1);
  const maxTrackVal = Math.max(1, tracks[0]?.[sortBy] ?? 1);

  return (
    <div className="space-y-6">
      {/* Range & Sort Controls */}
      <div className="flex flex-col sm:flex-row sm:items-center justify-between gap-3">
        <div className="flex items-center gap-1 bg-surface-900 p-1 rounded-xl border border-white/[0.07] overflow-x-auto no-scrollbar">
          {RANGES.map((r) => (
            <button
              key={r.key}
              onClick={() => setRangeKey(r.key)}
              className={`pressable shrink-0 px-3 py-1.5 min-h-[34px] rounded-lg text-xs font-semibold ${
                rangeKey === r.key
                  ? "bg-violet-600 text-white shadow-sm"
                  : "text-zinc-400 hover:text-zinc-100"
              }`}
            >
              {r.label}
            </button>
          ))}
        </div>

        <div className="flex items-center justify-between sm:justify-end gap-2">
          {rangeKey === "custom" && (
            <div className="flex items-center gap-1.5 text-xs">
              <input
                type="date"
                value={customStart}
                onChange={(e) => setCustomStart(e.target.value)}
                className="rounded-lg bg-surface-900 border border-white/10 px-2.5 py-1.5 text-xs text-white"
              />
              <span className="text-zinc-500">–</span>
              <input
                type="date"
                value={customEnd}
                onChange={(e) => setCustomEnd(e.target.value)}
                className="rounded-lg bg-surface-900 border border-white/10 px-2.5 py-1.5 text-xs text-white"
              />
            </div>
          )}

          <div className="flex items-center gap-1 bg-surface-900 p-1 rounded-xl border border-white/[0.07] text-xs">
            <button
              onClick={() => setSortBy("minutes")}
              className={`pressable px-3 py-1.5 rounded-lg font-medium ${
                sortBy === "minutes" ? "bg-surface-800 text-white" : "text-zinc-400 hover:text-zinc-200"
              }`}
            >
              Minutes
            </button>
            <button
              onClick={() => setSortBy("plays")}
              className={`pressable px-3 py-1.5 rounded-lg font-medium ${
                sortBy === "plays" ? "bg-surface-800 text-white" : "text-zinc-400 hover:text-zinc-200"
              }`}
            >
              Plays
            </button>
          </div>
        </div>
      </div>

      {/* KPI Strip: Balanced 2-col mobile (Minutes spans 2) -> 5-col desktop */}
      <div className="grid grid-cols-2 md:grid-cols-5 gap-3">
        <KpiCard
          className="col-span-2 md:col-span-1 bg-gradient-to-br from-violet-950/40 via-surface-900 to-surface-900 border-violet-500/20"
          icon={<Timer className="w-4 h-4 text-violet-400" />}
          label="Minutes"
          value={overview ? overview.total_minutes.toLocaleString() : "—"}
        />
        <KpiCard
          icon={<Headphones className="w-4 h-4 text-rose-400" />}
          label="Plays"
          value={overview ? overview.total_plays.toLocaleString() : "—"}
        />
        <KpiCard
          icon={<Users className="w-4 h-4 text-cyan-400" />}
          label="Unique Artists"
          value={overview ? overview.unique_artists.toLocaleString() : "—"}
        />
        <KpiCard
          icon={<Flame className="w-4 h-4 text-amber-400" />}
          label="Longest Streak"
          value={overview ? `${overview.longest_streak}d` : "—"}
        />
        <KpiCard
          icon={<Sparkles className="w-4 h-4 text-emerald-400" />}
          label="Discovery"
          value={overview ? `${overview.discovery_rate}%` : "—"}
        />
      </div>

      {/* Top Ranked Section */}
      <div className="rounded-2xl bg-surface-900 border border-white/[0.07] p-4 sm:p-5 space-y-4">
        <div className="flex items-center gap-1.5 border-b border-white/[0.06] pb-3">
          {(["artists", "albums", "tracks"] as const).map((t) => (
            <button
              key={t}
              onClick={() => setTab(t)}
              className={`pressable px-3.5 py-1.5 rounded-lg text-sm font-medium capitalize ${
                tab === t ? "bg-surface-800 text-white" : "text-zinc-400 hover:text-zinc-200"
              }`}
            >
              Top {t}
            </button>
          ))}
        </div>

        <div className="grid grid-cols-1 md:grid-cols-2 gap-2.5">
          {tab === "artists" &&
            artists.map((a, idx) => {
              const pct = Math.round((a[sortBy] / maxArtistVal) * 100);
              return (
                <button
                  key={a.id}
                  onClick={() => openArtist(a.id)}
                  className="pressable hover-lift relative overflow-hidden flex items-center gap-3 p-3 rounded-xl bg-surface-850 hover:bg-surface-800 border border-white/[0.06] text-left"
                >
                  <div
                    className="absolute inset-y-0 left-0 bg-violet-500/[0.07] pointer-events-none"
                    style={{ width: `${pct}%` }}
                  />
                  <span
                    className={`relative w-6 text-xs font-mono font-bold tabular-nums ${
                      idx === 0 ? "text-amber-400" : "text-zinc-500"
                    }`}
                  >
                    {idx + 1}
                  </span>
                  <ArtImage cacheKey={a.art_cache_key} alt={a.name} className="relative w-12 h-12 rounded-lg" />
                  <div className="relative min-w-0 flex-1">
                    <div className="font-semibold text-sm text-white truncate">{a.name}</div>
                    <div className="text-xs text-zinc-400 font-mono tabular-nums">
                      {a.minutes}m · {a.plays} plays
                    </div>
                    {a.moods.length > 0 && (
                      <div className="flex flex-wrap gap-1 mt-1">
                        {a.moods.slice(0, 3).map((m) => (
                          <span key={m} className="px-1.5 py-0.5 rounded bg-violet-950/90 text-violet-300 text-[10px]">
                            {m}
                          </span>
                        ))}
                      </div>
                    )}
                  </div>
                </button>
              );
            })}

          {tab === "albums" &&
            albums.map((al, idx) => {
              const pct = Math.round((al[sortBy] / maxAlbumVal) * 100);
              return (
                <div
                  key={`${al.album_name}-${idx}`}
                  className="relative overflow-hidden flex items-center gap-3 p-3 rounded-xl bg-surface-850 border border-white/[0.06]"
                >
                  <div
                    className="absolute inset-y-0 left-0 bg-amber-500/[0.06] pointer-events-none"
                    style={{ width: `${pct}%` }}
                  />
                  <span
                    className={`relative w-6 text-xs font-mono font-bold tabular-nums ${
                      idx === 0 ? "text-amber-400" : "text-zinc-500"
                    }`}
                  >
                    {idx + 1}
                  </span>
                  <ArtImage cacheKey={al.art_cache_key} alt={al.album_name} className="relative w-12 h-12 rounded-lg" />
                  <div className="relative min-w-0 flex-1">
                    <div className="font-semibold text-sm text-white truncate">{al.album_name}</div>
                    <div className="text-xs text-zinc-400 truncate font-mono tabular-nums">
                      {al.artist_name} · {al.minutes}m · {al.plays} plays
                    </div>
                  </div>
                </div>
              );
            })}

          {tab === "tracks" &&
            tracks.map((tr, idx) => {
              const pct = Math.round((tr[sortBy] / maxTrackVal) * 100);
              return (
                <div
                  key={tr.id}
                  className="relative overflow-hidden flex items-center gap-3 p-3 rounded-xl bg-surface-850 border border-white/[0.06]"
                >
                  <div
                    className="absolute inset-y-0 left-0 bg-rose-500/[0.06] pointer-events-none"
                    style={{ width: `${pct}%` }}
                  />
                  <span
                    className={`relative w-6 text-xs font-mono font-bold tabular-nums ${
                      idx === 0 ? "text-amber-400" : "text-zinc-500"
                    }`}
                  >
                    {idx + 1}
                  </span>
                  <ArtImage cacheKey={tr.art_cache_key} alt={tr.title} className="relative w-12 h-12 rounded-lg" />
                  <div className="relative min-w-0 flex-1">
                    <div className="font-semibold text-sm text-white truncate">{tr.title}</div>
                    <div className="text-xs text-zinc-400 truncate font-mono tabular-nums">
                      {tr.artist_name} · {tr.minutes}m · {tr.plays} plays
                    </div>
                  </div>
                </div>
              );
            })}
        </div>
      </div>

      {/* Heatmap & Vibe Evolution */}
      <div className="grid grid-cols-1 lg:grid-cols-2 gap-4">
        <div className="rounded-2xl bg-surface-900 border border-white/[0.07] p-4 sm:p-5 space-y-3">
          <h2 className="text-sm font-semibold text-zinc-200">24×7 Listening Clock</h2>
          <Heatmap matrix={matrix} />
        </div>

        <div className="rounded-2xl bg-surface-900 border border-white/[0.07] p-4 sm:p-5 space-y-3">
          <h2 className="text-sm font-semibold text-zinc-200">Mood &amp; Energy Trajectory</h2>
          {vibes && vibes.trajectory.length > 0 ? (
            <div className="h-52">
              <ResponsiveContainer width="100%" height="100%">
                <LineChart data={vibes.trajectory}>
                  <CartesianGrid strokeDasharray="3 3" stroke="#27272a" />
                  <XAxis dataKey="month" stroke="#71717a" fontSize={11} />
                  <YAxis domain={[1, 5]} stroke="#71717a" fontSize={11} width={28} />
                  <Tooltip
                    contentStyle={{
                      backgroundColor: "#101016",
                      borderColor: "rgba(255,255,255,0.1)",
                      borderRadius: "12px",
                      fontSize: "12px",
                    }}
                  />
                  <Line type="monotone" dataKey="energy" stroke="#8b5cf6" strokeWidth={2.5} dot={false} name="Energy" />
                  <Line type="monotone" dataKey="valence" stroke="#f59e0b" strokeWidth={2.5} dot={false} name="Valence" />
                </LineChart>
              </ResponsiveContainer>
            </div>
          ) : (
            <p className="text-sm text-zinc-500 py-12 text-center">
              Tag artists with OpenRouter in Admin to unlock mood trajectories.
            </p>
          )}
        </div>
      </div>

      {/* Devices */}
      {devices.length > 0 && (
        <div className="rounded-2xl bg-surface-900 border border-white/[0.07] p-4 sm:p-5 space-y-3">
          <h2 className="text-sm font-semibold text-zinc-200">Clients &amp; Devices</h2>
          <div className="grid grid-cols-1 sm:grid-cols-3 gap-2.5">
            {devices.map((d, i) => (
              <div key={i} className="rounded-xl bg-surface-850 border border-white/[0.06] p-3.5 text-sm">
                <div className="font-medium text-white truncate">{d.client_name}</div>
                <div className="text-xs text-zinc-400 truncate">{d.device_name}</div>
                <div className="text-xs font-mono text-violet-400 mt-1.5 tabular-nums">
                  {d.plays} plays · {d.minutes}m
                </div>
              </div>
            ))}
          </div>
        </div>
      )}

      {/* Artist Drill-Down: Mobile Bottom Sheet / Desktop Centered Modal */}
      <AnimatePresence>
        {selectedArtist && (
          <motion.div
            initial={{ opacity: 0 }}
            animate={{ opacity: 1 }}
            exit={{ opacity: 0 }}
            transition={{ duration: 0.2 }}
            onClick={() => setSelectedArtist(null)}
            className="fixed inset-0 z-50 bg-black/70 backdrop-blur-sm flex items-end md:items-center justify-center md:p-4"
          >
            <motion.div
              initial={reduceMotion ? { opacity: 0 } : { y: "100%", opacity: 0.9 }}
              animate={reduceMotion ? { opacity: 1 } : { y: 0, opacity: 1 }}
              exit={reduceMotion ? { opacity: 0 } : { y: "100%", opacity: 0 }}
              transition={{ duration: 0.28, ease: [0.32, 0.72, 0, 1] }}
              onClick={(e) => e.stopPropagation()}
              className="w-full md:max-w-2xl rounded-t-3xl md:rounded-2xl bg-surface-900 border-t md:border border-white/10 p-5 md:p-6 space-y-4 max-h-[88dvh] overflow-y-auto pb-[max(1.5rem,env(safe-area-inset-bottom))]"
            >
              {/* Mobile drag handle indicator */}
              <div className="md:hidden w-10 h-1 rounded-full bg-zinc-700 mx-auto -mt-1 mb-2" />

              <div className="flex items-start justify-between gap-4">
                <div className="flex items-center gap-3.5 min-w-0">
                  <ArtImage
                    cacheKey={selectedArtist.art_cache_key}
                    alt={selectedArtist.name}
                    className="w-16 h-16 rounded-xl shrink-0"
                  />
                  <div className="min-w-0">
                    <h3 className="font-display text-xl font-bold text-white truncate">{selectedArtist.name}</h3>
                    <p className="text-sm text-zinc-400 font-mono tabular-nums">
                      {selectedArtist.total_minutes}m · {selectedArtist.total_plays} plays
                    </p>
                    {selectedArtist.vibe_summary && (
                      <p className="text-xs text-violet-300 mt-1 leading-relaxed">{selectedArtist.vibe_summary}</p>
                    )}
                  </div>
                </div>
                <button
                  onClick={() => setSelectedArtist(null)}
                  className="pressable p-2 rounded-lg bg-surface-800 hover:bg-zinc-700 text-zinc-300 shrink-0"
                  aria-label="Close artist details"
                >
                  <X className="w-4 h-4" />
                </button>
              </div>

              {selectedArtist.timeline.length > 0 && (
                <div className="h-44">
                  <ResponsiveContainer width="100%" height="100%">
                    <AreaChart data={selectedArtist.timeline}>
                      <CartesianGrid strokeDasharray="3 3" stroke="#27272a" />
                      <XAxis dataKey="date" stroke="#71717a" fontSize={11} />
                      <YAxis stroke="#71717a" fontSize={11} width={30} />
                      <Tooltip
                        contentStyle={{
                          backgroundColor: "#101016",
                          borderColor: "rgba(255,255,255,0.1)",
                          borderRadius: "12px",
                          fontSize: "12px",
                        }}
                      />
                      <Area type="monotone" dataKey="minutes" stroke="#8b5cf6" fill="#8b5cf6" fillOpacity={0.22} />
                    </AreaChart>
                  </ResponsiveContainer>
                </div>
              )}

              <div className="space-y-2">
                <h4 className="text-xs font-semibold text-zinc-400">Top Tracks</h4>
                {selectedArtist.top_tracks.map((t) => (
                  <div key={t.id} className="flex justify-between items-center text-sm py-2 border-b border-white/[0.06] last:border-0">
                    <span className="truncate text-zinc-100">{t.title}</span>
                    <span className="text-zinc-400 font-mono text-xs tabular-nums shrink-0 ml-3">
                      {t.plays} plays · {t.minutes}m
                    </span>
                  </div>
                ))}
              </div>
            </motion.div>
          </motion.div>
        )}
      </AnimatePresence>
    </div>
  );
}

function KpiCard({
  icon,
  label,
  value,
  className = "",
}: {
  icon: React.ReactNode;
  label: string;
  value: string;
  className?: string;
}) {
  return (
    <div className={`rounded-2xl bg-surface-900 border border-white/[0.07] p-4 space-y-1.5 ${className}`}>
      <div className="flex items-center gap-2 text-xs text-zinc-400">
        {icon}
        <span>{label}</span>
      </div>
      <div className="font-mono text-2xl font-bold tracking-tight text-white tabular-nums">{value}</div>
    </div>
  );
}
