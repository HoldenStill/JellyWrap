import { useEffect, useState } from "react";
import { Bar, BarChart, CartesianGrid, ResponsiveContainer, Tooltip, XAxis, YAxis } from "recharts";
import { Users } from "lucide-react";
import { api, BlendPartner, BlendPayload } from "../api";
import { ArtImage } from "../components/ArtImage";

export function BlendPage() {
  const [partners, setPartners] = useState<BlendPartner[]>([]);
  const [selectedId, setSelectedId] = useState("");
  const [blend, setBlend] = useState<BlendPayload | null>(null);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    api
      .blendPartners()
      .then((res) => {
        setPartners(res.partners);
        if (res.partners.length > 0) {
          setSelectedId(res.partners[0].user_id);
        }
      })
      .catch((err) => setError(err instanceof Error ? err.message : "Blend unavailable"));
  }, []);

  useEffect(() => {
    if (!selectedId) return;
    setError(null);
    api
      .getBlend(selectedId)
      .then(setBlend)
      .catch((err) => setError(err instanceof Error ? err.message : "Failed to load blend"));
  }, [selectedId]);

  if (error) {
    return (
      <div className="rounded-2xl bg-surface-900 border border-white/[0.07] p-8 text-center space-y-2.5 max-w-lg mx-auto">
        <Users className="w-8 h-8 text-violet-400 mx-auto" />
        <h2 className="font-display text-lg font-bold text-white">Partner Blend</h2>
        <p className="text-sm text-zinc-400">{error}</p>
      </div>
    );
  }

  const score = blend?.compatibility_score ?? 0;
  const radius = 38;
  const circumference = 2 * Math.PI * radius;
  const dashOffset = circumference - (Math.min(100, Math.max(0, score)) / 100) * circumference;

  return (
    <div className="space-y-6">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div className="flex items-center gap-2.5">
          <Users className="w-5 h-5 text-rose-400" />
          <h1 className="font-display text-xl font-bold text-white">Partner Blend</h1>
        </div>
        {partners.length > 0 && (
          <select
            value={selectedId}
            onChange={(e) => setSelectedId(e.target.value)}
            aria-label="Select blend partner"
            className="rounded-xl bg-surface-900 border border-white/10 px-3.5 py-2 text-sm text-white focus:outline-none focus:border-violet-500"
          >
            {partners.map((p) => (
              <option key={p.user_id} value={p.user_id}>
                {p.display_name}
              </option>
            ))}
          </select>
        )}
      </div>

      {partners.length === 0 && (
        <div className="rounded-2xl bg-surface-900 border border-white/[0.07] p-8 text-center text-sm text-zinc-400">
          No other users have opted into Partner Blend yet. Enable it in Settings to compare libraries.
        </div>
      )}

      {blend && (
        <div className="space-y-6">
          {/* Compatibility & Vibes */}
          <div className="grid grid-cols-1 md:grid-cols-3 gap-4">
            <div className="rounded-2xl bg-gradient-to-br from-violet-950/50 via-surface-900 to-rose-950/30 border border-violet-500/25 p-6 flex items-center gap-5">
              <div className="relative w-24 h-24 shrink-0 flex items-center justify-center">
                <svg className="w-24 h-24 -rotate-90" viewBox="0 0 96 96">
                  <circle
                    cx="48"
                    cy="48"
                    r={radius}
                    fill="none"
                    stroke="rgba(255,255,255,0.08)"
                    strokeWidth="7"
                  />
                  <circle
                    cx="48"
                    cy="48"
                    r={radius}
                    fill="none"
                    stroke="url(#blendGrad)"
                    strokeWidth="7"
                    strokeLinecap="round"
                    strokeDasharray={circumference}
                    strokeDashoffset={dashOffset}
                  />
                  <defs>
                    <linearGradient id="blendGrad" x1="0%" y1="0%" x2="100%" y2="0%">
                      <stop offset="0%" stopColor="#8b5cf6" />
                      <stop offset="100%" stopColor="#f59e0b" />
                    </linearGradient>
                  </defs>
                </svg>
                <span className="absolute font-mono text-xl font-bold text-white tabular-nums">
                  {score}%
                </span>
              </div>
              <div className="min-w-0">
                <div className="text-xs text-violet-300 font-medium">Sonic Match</div>
                <div className="font-display text-lg font-bold text-white truncate">
                  You &amp; {blend.partner.display_name}
                </div>
                <div className="text-xs text-zinc-400 mt-0.5">
                  Based on shared artists, vibes, and hours
                </div>
              </div>
            </div>

            <ProfileMeterCard
              title="Your Sonic Profile"
              energy={blend.vibes.you.avg_energy}
              valence={blend.vibes.you.avg_valence}
              moods={blend.vibes.you.top_moods}
              accentClass="bg-violet-500"
              pillClass="bg-violet-950/80 text-violet-200 border-violet-500/20"
            />

            <ProfileMeterCard
              title={`${blend.partner.display_name}'s Profile`}
              energy={blend.vibes.partner.avg_energy}
              valence={blend.vibes.partner.avg_valence}
              moods={blend.vibes.partner.top_moods}
              accentClass="bg-amber-400"
              pillClass="bg-amber-950/70 text-amber-200 border-amber-500/20"
            />
          </div>

          {/* Shared Artists */}
          <div className="rounded-2xl bg-surface-900 border border-white/[0.07] p-4 sm:p-5 space-y-3">
            <h2 className="text-sm font-semibold text-zinc-200">Shared Top Artists</h2>
            <div className="grid grid-cols-1 md:grid-cols-2 gap-2.5">
              {blend.shared_artists.map((a) => (
                <div
                  key={a.id}
                  className="flex items-center gap-3 p-3 rounded-xl bg-surface-850 border border-white/[0.06]"
                >
                  <ArtImage cacheKey={a.art_cache_key} alt={a.name} className="w-12 h-12 rounded-lg" />
                  <div className="min-w-0 flex-1">
                    <div className="font-semibold text-sm text-white truncate">{a.name}</div>
                    <div className="text-xs text-zinc-400 font-mono tabular-nums truncate">
                      You: {a.user_plays} · {blend.partner.display_name}: {a.partner_plays}
                    </div>
                  </div>
                  <span
                    className={`px-2.5 py-1 rounded-full text-[11px] font-medium shrink-0 ${
                      a.first_listener === "you"
                        ? "bg-violet-500/20 text-violet-200"
                        : "bg-amber-500/20 text-amber-200"
                    }`}
                  >
                    {a.first_listener === "you" ? "You first" : `${blend.partner.display_name} first`}
                  </span>
                </div>
              ))}
            </div>
          </div>

          {/* 24h Overlap Chart */}
          <div className="rounded-2xl bg-surface-900 border border-white/[0.07] p-4 sm:p-5 space-y-3">
            <h2 className="text-sm font-semibold text-zinc-200">Listening Hour Overlap (%)</h2>
            <div className="h-56">
              <ResponsiveContainer width="100%" height="100%">
                <BarChart data={blend.hourly_overlap}>
                  <CartesianGrid strokeDasharray="3 3" stroke="#27272a" />
                  <XAxis
                    dataKey="hour"
                    stroke="#71717a"
                    fontSize={11}
                    tickFormatter={(h) => (h % 6 === 0 ? `${h}h` : "")}
                  />
                  <YAxis stroke="#71717a" fontSize={11} width={28} />
                  <Tooltip
                    contentStyle={{
                      backgroundColor: "#101016",
                      borderColor: "rgba(255,255,255,0.1)",
                      borderRadius: "12px",
                      fontSize: "12px",
                    }}
                  />
                  <Bar dataKey="you_pct" fill="#8b5cf6" radius={[4, 4, 0, 0]} name="You %" />
                  <Bar
                    dataKey="partner_pct"
                    fill="#f59e0b"
                    radius={[4, 4, 0, 0]}
                    name={`${blend.partner.display_name} %`}
                  />
                </BarChart>
              </ResponsiveContainer>
            </div>
          </div>
        </div>
      )}
    </div>
  );
}

function ProfileMeterCard({
  title,
  energy,
  valence,
  moods,
  accentClass,
  pillClass,
}: {
  title: string;
  energy: number;
  valence: number;
  moods: string[];
  accentClass: string;
  pillClass: string;
}) {
  return (
    <div className="rounded-2xl bg-surface-900 border border-white/[0.07] p-5 space-y-3">
      <div className="text-xs font-medium text-zinc-400">{title}</div>
      <div className="space-y-2">
        <div className="space-y-1">
          <div className="flex justify-between text-xs">
            <span className="text-zinc-300">Energy</span>
            <span className="font-mono text-white tabular-nums">{energy}/5</span>
          </div>
          <div className="h-1.5 rounded-full bg-surface-800 overflow-hidden">
            <div
              className={`h-full rounded-full ${accentClass}`}
              style={{ width: `${Math.min(100, (energy / 5) * 100)}%` }}
            />
          </div>
        </div>
        <div className="space-y-1">
          <div className="flex justify-between text-xs">
            <span className="text-zinc-300">Valence</span>
            <span className="font-mono text-white tabular-nums">{valence}/5</span>
          </div>
          <div className="h-1.5 rounded-full bg-surface-800 overflow-hidden">
            <div
              className={`h-full rounded-full ${accentClass}`}
              style={{ width: `${Math.min(100, (valence / 5) * 100)}%` }}
            />
          </div>
        </div>
      </div>
      {moods.length > 0 && (
        <div className="flex flex-wrap gap-1.5 pt-1">
          {moods.map((m) => (
            <span key={m} className={`px-2 py-0.5 rounded-md border text-[11px] capitalize ${pillClass}`}>
              {m}
            </span>
          ))}
        </div>
      )}
    </div>
  );
}
