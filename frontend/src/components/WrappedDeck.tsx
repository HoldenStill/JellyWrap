import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { createPortal } from "react-dom";
import { AnimatePresence, motion, useReducedMotion } from "framer-motion";
import { toPng } from "html-to-image";
import {
  ChevronLeft,
  ChevronRight,
  Clock,
  Compass,
  Disc3,
  Download,
  Flame,
  HelpCircle,
  Loader2,
  Pause,
  Play,
  Quote,
  Repeat,
  Share2,
  Sparkles,
  Volume2,
  VolumeX,
  X,
} from "lucide-react";
import { WrappedPayload } from "../api";
import { ArtImage } from "./ArtImage";

interface Props {
  data: WrappedPayload;
  onClose?: () => void;
}

type SlideId =
  | "intro"
  | "discovery"
  | "top_artist"
  | "top_artists_podium"
  | "obsession_index"
  | "track_trivia"
  | "top_tracks"
  | "top_album"
  | "timeline_binge"
  | "weekly_rhythm"
  | "persona_clock"
  | "vibe_seasons"
  | "sonic_aura"
  | "lyric_moment"
  | "time_capsule"
  | "poster";

type PosterTheme = "violet" | "amber" | "cyan";
type PosterCardKind = "summary" | "artists" | "tracks" | "albums" | "aura";

const SLIDE_LABELS: Record<SlideId, string> = {
  intro: "Year in Sound",
  discovery: "Explorer Score",
  top_artist: "#1 Artist Reveal",
  top_artists_podium: "Top 5 Artists",
  obsession_index: "Obsession Index",
  track_trivia: "Track Trivia",
  top_tracks: "Heavy Rotation",
  top_album: "Top Albums",
  timeline_binge: "Year in Motion",
  weekly_rhythm: "Weekly Rhythm",
  persona_clock: "Listening Clock",
  vibe_seasons: "Mood Seasons",
  sonic_aura: "Sonic Aura",
  lyric_moment: "Lyric Spotlight",
  time_capsule: "Time Capsule",
  poster: "Share Cards",
};

const POSTER_THEMES: Record<
  PosterTheme,
  { label: string; bg: string; border: string; accent: string; badge: string }
> = {
  violet: {
    label: "Violet",
    bg: "from-violet-950 via-[#0d0c14] to-rose-950/80",
    border: "border-violet-400/30",
    accent: "text-violet-300",
    badge: "bg-violet-500/20 text-violet-200",
  },
  amber: {
    label: "Amber",
    bg: "from-amber-950/90 via-[#110e0a] to-rose-950/80",
    border: "border-amber-400/30",
    accent: "text-amber-300",
    badge: "bg-amber-500/20 text-amber-200",
  },
  cyan: {
    label: "Cyan",
    bg: "from-cyan-950/90 via-[#090e14] to-violet-950/80",
    border: "border-cyan-400/30",
    accent: "text-cyan-300",
    badge: "bg-cyan-500/20 text-cyan-200",
  },
};

const POSTER_KINDS: { key: PosterCardKind; label: string }[] = [
  { key: "summary", label: "Summary" },
  { key: "artists", label: "Top Artists" },
  { key: "tracks", label: "Top Tracks" },
  { key: "albums", label: "Top Albums" },
  { key: "aura", label: "Sonic Aura" },
];

const SLIDE_DURATION_MS = 8500;

function useCountUp(target: number, active: boolean, durationMs = 900): number {
  const roundedTarget = Math.round(target);
  const reduceMotion = useReducedMotion();
  const [val, setVal] = useState(reduceMotion ? roundedTarget : 0);

  useEffect(() => {
    if (!active) return;
    if (reduceMotion || roundedTarget <= 0) {
      setVal(roundedTarget);
      return;
    }
    let raf = 0;
    const start = performance.now();
    const tick = (now: number) => {
      const t = Math.min(1, (now - start) / durationMs);
      const eased = 1 - Math.pow(1 - t, 3);
      setVal(Math.round(roundedTarget * eased));
      if (t < 1) raf = requestAnimationFrame(tick);
    };
    raf = requestAnimationFrame(tick);
    return () => cancelAnimationFrame(raf);
  }, [roundedTarget, active, durationMs, reduceMotion]);

  return val;
}

export function WrappedDeck({ data, onClose }: Props) {
  const reduceMotion = useReducedMotion();
  const [slideIdx, setSlideIdx] = useState(0);
  const [direction, setDirection] = useState(1);
  const [paused, setPaused] = useState(false);
  const [holdPaused, setHoldPaused] = useState(false);
  const [progress, setProgress] = useState(0);

  // Interactive states
  const [guessedArtistId, setGuessedArtistId] = useState<number | null>(null);
  const [artistRevealed, setArtistRevealed] = useState(false);
  const [expandedArtistId, setExpandedArtistId] = useState<number | null>(null);
  const [triviaPickId, setTriviaPickId] = useState<number | null>(null);
  const [vinylSpinning, setVinylSpinning] = useState(true);
  const [showAlbumList, setShowAlbumList] = useState(false);
  const [selectedHour, setSelectedHour] = useState<number | null>(null);
  const [selectedDayIdx, setSelectedDayIdx] = useState<number | null>(null);
  const [selectedMonthIdx, setSelectedMonthIdx] = useState<number | null>(null);
  const [selectedMood, setSelectedMood] = useState<string | null>(null);
  const [vibeMetric, setVibeMetric] = useState<"energy" | "valence">("energy");
  const [flippedCapsules, setFlippedCapsules] = useState<Record<number, boolean>>({});
  const [posterTheme, setPosterTheme] = useState<PosterTheme>("violet");
  const [posterKind, setPosterKind] = useState<PosterCardKind>("summary");
  const [exporting, setExporting] = useState(false);

  // Audio preview state (default 0.22 so mastered tracks don't blast)
  const audioRef = useRef<HTMLAudioElement | null>(null);
  const [playingTrackId, setPlayingTrackId] = useState<number | null>(null);
  const [audioLoadingId, setAudioLoadingId] = useState<number | null>(null);
  const [previewVolume, setPreviewVolume] = useState(0.22);
  const [muted, setMuted] = useState(false);
  const [audioError, setAudioError] = useState<string | null>(null);

  const cardRef = useRef<HTMLDivElement | null>(null);
  const pointerDownAt = useRef<number>(0);

  const topArtist = data.top_artists[0];
  const topAlbum = data.top_albums[0];
  const monthlyTimeline = data.monthly_timeline ?? [];
  const topSubgenres = data.top_subgenres ?? [];
  const totalMinutesRounded = Math.round(data.overview.total_minutes);

  const slides: SlideId[] = useMemo(() => {
    const list: SlideId[] = ["intro", "discovery", "top_artist"];
    if (data.top_artists.length > 1) list.push("top_artists_podium");
    if (data.top_tracks.length > 0) list.push("obsession_index");
    if (data.top_tracks.length >= 4) list.push("track_trivia");
    list.push("top_tracks", "top_album");
    if (monthlyTimeline.length > 0 || data.biggest_day || data.longest_binge) {
      list.push("timeline_binge");
    }
    list.push("weekly_rhythm", "persona_clock");
    if (data.vibes.trajectory.length > 0) list.push("vibe_seasons");
    list.push("sonic_aura");
    if (data.top_track_lyric && data.top_track_lyric.lines.length > 0) {
      list.push("lyric_moment");
    }
    list.push("time_capsule", "poster");
    return list;
  }, [
    data.top_artists.length,
    data.top_tracks.length,
    monthlyTimeline.length,
    data.biggest_day,
    data.longest_binge,
    data.vibes.trajectory.length,
    data.top_track_lyric,
  ]);

  const currentSlide = slides[slideIdx];
  const totalSlides = slides.length;

  const guessCandidates = useMemo(() => {
    const top3 = data.top_artists.slice(0, 3);
    if (top3.length < 3) return [];
    return [top3[1], top3[0], top3[2]];
  }, [data.top_artists]);

  // Track trivia pair: Track #2 vs Track #4
  const triviaPair = useMemo(() => {
    if (data.top_tracks.length < 4) return null;
    // Place #4 first so #2 isn't always top
    return [data.top_tracks[3], data.top_tracks[1]];
  }, [data.top_tracks]);

  const hourlyTotals = useMemo(() => {
    const totals = Array(24).fill(0) as number[];
    for (let d = 0; d < 7; d++) {
      for (let h = 0; h < 24; h++) {
        totals[h] += data.heatmap[d]?.[h] ?? 0;
      }
    }
    return totals;
  }, [data.heatmap]);

  const peakHour = useMemo(() => {
    let best = 0;
    for (let h = 1; h < 24; h++) {
      if (hourlyTotals[h] > hourlyTotals[best]) best = h;
    }
    return best;
  }, [hourlyTotals]);

  const dailyTotals = useMemo(() => {
    const dayNames = ["Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun"];
    return dayNames.map((label, d) => ({
      label,
      plays: (data.heatmap[d] ?? []).reduce((acc, v) => acc + v, 0),
    }));
  }, [data.heatmap]);

  const peakDayIdx = useMemo(() => {
    let best = 0;
    for (let d = 1; d < dailyTotals.length; d++) {
      if (dailyTotals[d].plays > dailyTotals[best].plays) best = d;
    }
    return best;
  }, [dailyTotals]);

  const stopAudio = useCallback(() => {
    if (audioRef.current) {
      audioRef.current.pause();
      audioRef.current.currentTime = 0;
    }
    setPlayingTrackId(null);
    setAudioLoadingId(null);
  }, []);

  useEffect(() => {
    if (audioRef.current) {
      audioRef.current.volume = muted ? 0 : previewVolume;
    }
  }, [previewVolume, muted]);

  const toggleTrackPreview = useCallback(
    (trackId: number) => {
      setAudioError(null);
      const audio = audioRef.current;
      if (!audio) return;

      if (playingTrackId === trackId) {
        audio.pause();
        setPlayingTrackId(null);
        setAudioLoadingId(null);
        return;
      }

      audio.src = `api/audio/${trackId}/preview`;
      audio.volume = muted ? 0 : previewVolume;
      setPlayingTrackId(trackId);
      setAudioLoadingId(trackId);
      audio.play().catch(() => {
        setPlayingTrackId(null);
        setAudioLoadingId(null);
        setAudioError("Preview unavailable for this track.");
      });
    },
    [playingTrackId, muted, previewVolume]
  );

  const goTo = useCallback(
    (nextIdx: number) => {
      const clamped = Math.max(0, Math.min(totalSlides - 1, nextIdx));
      if (clamped === slideIdx) return;
      setDirection(clamped > slideIdx ? 1 : -1);
      setSlideIdx(clamped);
      setProgress(0);
      stopAudio();
    },
    [slideIdx, totalSlides, stopAudio]
  );

  const next = useCallback(() => {
    if (slideIdx < totalSlides - 1) goTo(slideIdx + 1);
  }, [slideIdx, totalSlides, goTo]);

  const prev = useCallback(() => {
    if (slideIdx > 0) goTo(slideIdx - 1);
  }, [slideIdx, goTo]);

  const isInteractiveHold =
    paused ||
    holdPaused ||
    playingTrackId !== null ||
    currentSlide === "poster" ||
    (currentSlide === "top_artist" && guessCandidates.length === 3 && !artistRevealed) ||
    (currentSlide === "track_trivia" && triviaPair !== null && triviaPickId === null);

  useEffect(() => {
    if (isInteractiveHold || slideIdx >= totalSlides - 1) return;
    let raf = 0;
    let last = performance.now();
    const tick = (now: number) => {
      const dt = now - last;
      last = now;
      setProgress((p) => {
        const nextP = p + dt / SLIDE_DURATION_MS;
        if (nextP >= 1) {
          goTo(slideIdx + 1);
          return 0;
        }
        return nextP;
      });
      raf = requestAnimationFrame(tick);
    };
    raf = requestAnimationFrame(tick);
    return () => cancelAnimationFrame(raf);
  }, [isInteractiveHold, slideIdx, totalSlides, goTo]);

  useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      if (e.key === "ArrowRight") next();
      else if (e.key === "ArrowLeft") prev();
      else if (e.key === " ") {
        e.preventDefault();
        setPaused((p) => !p);
      } else if (e.key === "Escape" && onClose) {
        onClose();
      }
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [next, prev, onClose]);

  useEffect(() => {
    return () => stopAudio();
  }, [stopAudio]);

  async function downloadPng() {
    if (!cardRef.current) return;
    setExporting(true);
    try {
      const dataUrl = await toPng(cardRef.current, { pixelRatio: 2, backgroundColor: "#07070a" });
      const a = document.createElement("a");
      a.href = dataUrl;
      a.download = `jellywrap-${data.period_key}-${posterKind}.png`;
      a.click();
    } finally {
      setExporting(false);
    }
  }

  async function shareCard() {
    if (!cardRef.current) return;
    setExporting(true);
    try {
      const dataUrl = await toPng(cardRef.current, { pixelRatio: 2, backgroundColor: "#07070a" });
      const blob = await (await fetch(dataUrl)).blob();
      const file = new File([blob], `jellywrap-${data.period_key}-${posterKind}.png`, {
        type: "image/png",
      });
      if (navigator.share && navigator.canShare?.({ files: [file] })) {
        await navigator.share({
          title: `My JellyWrap ${data.period_key}`,
          text: `${totalMinutesRounded.toLocaleString()} minutes listened on Jellyfin.`,
          files: [file],
        });
      } else {
        const a = document.createElement("a");
        a.href = dataUrl;
        a.download = `jellywrap-${data.period_key}-${posterKind}.png`;
        a.click();
      }
    } finally {
      setExporting(false);
    }
  }

  function handleStagePointerDown(e: React.PointerEvent<HTMLDivElement>) {
    const target = e.target as HTMLElement;
    if (target.closest("button, a, input, [data-interactive]")) return;
    pointerDownAt.current = performance.now();
    setHoldPaused(true);
  }

  function handleStagePointerUp(e: React.PointerEvent<HTMLDivElement>) {
    setHoldPaused(false);
    const target = e.target as HTMLElement;
    if (target.closest("button, a, input, [data-interactive]")) return;
    const heldMs = performance.now() - pointerDownAt.current;
    if (heldMs > 240) return;

    const rect = e.currentTarget.getBoundingClientRect();
    const xPct = (e.clientX - rect.left) / rect.width;
    if (xPct < 0.28) prev();
    else if (xPct > 0.35) next();
  }

  const animatedMinutes = useCountUp(totalMinutesRounded, currentSlide === "intro");
  const animatedStreak = useCountUp(data.overview.longest_streak, currentSlide === "intro");

  const activeArtKey =
    currentSlide === "top_artist" && artistRevealed
      ? topArtist?.art_cache_key
      : currentSlide === "top_album"
      ? topAlbum?.art_cache_key
      : currentSlide === "top_tracks"
      ? data.top_tracks[0]?.art_cache_key
      : topArtist?.art_cache_key;

  const ambientGradient =
    currentSlide === "top_album" || currentSlide === "discovery"
      ? "from-amber-900/35 via-surface-950 to-rose-950/35"
      : currentSlide === "persona_clock"
      ? "from-cyan-900/35 via-surface-950 to-violet-950/35"
      : currentSlide === "sonic_aura" && selectedMood
      ? "from-rose-900/40 via-surface-950 to-amber-900/30"
      : "from-violet-900/40 via-surface-950 to-fuchsia-950/30";

  const discoveryLabel =
    data.overview.discovery_rate >= 55
      ? "The Crate Digger"
      : data.overview.discovery_rate >= 30
      ? "Balanced Explorer"
      : "Loyal Devotee";

  const activeTrackPlaying = data.top_tracks.find((t) => t.id === playingTrackId);

  const deckContent = (
    <div
      className="fixed inset-0 z-[100] bg-surface-950 flex items-center justify-center md:p-6 overflow-hidden select-none"
      role="dialog"
      aria-modal="true"
      aria-label={`JellyWrap ${data.period_key} story`}
    >
      <audio
        ref={audioRef}
        preload="auto"
        onLoadedMetadata={(e) => {
          const audio = e.currentTarget;
          if (playingTrackId !== null && Number.isFinite(audio.duration) && audio.duration > 10) {
            const frac = 0.25 + (((playingTrackId * 2654435761) >>> 0) % 40) / 100;
            audio.currentTime = audio.duration * frac;
          }
        }}
        onPlaying={() => setAudioLoadingId(null)}
        onWaiting={() => {
          if (playingTrackId !== null) setAudioLoadingId(playingTrackId);
        }}
        onEnded={() => {
          setPlayingTrackId(null);
          setAudioLoadingId(null);
        }}
        onError={() => {
          setPlayingTrackId(null);
          setAudioLoadingId(null);
          setAudioError("Preview unavailable for this track.");
        }}
      />

      {/* Full-Viewport Desktop Ambient Backdrop */}
      {activeArtKey && (
        <div className="hidden md:block absolute inset-0 pointer-events-none overflow-hidden opacity-30 blur-3xl scale-125">
          <img src={`api/art/${activeArtKey}`} alt="" className="w-full h-full object-cover" />
        </div>
      )}

      {/* Desktop 2-Column Stage / Mobile Full-Bleed */}
      <div className="relative z-10 w-full h-full md:h-auto md:max-w-4xl md:grid md:grid-cols-[260px_430px] lg:grid-cols-[290px_440px] md:gap-8 md:items-center md:justify-center">
        {/* Desktop Chapter Rail */}
        <aside className="hidden md:flex flex-col justify-between h-[min(840px,90dvh)] rounded-3xl bg-surface-900/75 backdrop-blur-xl border border-white/10 p-5">
          <div className="space-y-4 overflow-y-auto no-scrollbar">
            <div className="flex items-center gap-2.5">
              <div className="w-8 h-8 rounded-xl bg-gradient-to-br from-violet-600 via-fuchsia-600 to-amber-500 flex items-center justify-center">
                <Disc3 className="w-4 h-4 text-white" />
              </div>
              <div>
                <div className="font-display font-bold text-sm text-white">
                  JellyWrap · {data.period_key}
                </div>
                <div className="text-xs text-zinc-400">{data.username}</div>
              </div>
            </div>

            <nav aria-label="Story chapters" className="space-y-1">
              {slides.map((id, i) => {
                const isCurrent = i === slideIdx;
                const isPast = i < slideIdx;
                return (
                  <button
                    key={id}
                    type="button"
                    onClick={() => goTo(i)}
                    className={`pressable w-full flex items-center gap-2.5 px-3 py-2 rounded-xl text-left text-xs font-medium ${
                      isCurrent
                        ? "bg-white/15 text-white border border-white/15"
                        : isPast
                        ? "text-zinc-300 hover:bg-white/5"
                        : "text-zinc-500 hover:bg-white/5 hover:text-zinc-300"
                    }`}
                  >
                    <span
                      className={`font-mono text-[10px] w-5 tabular-nums ${
                        isCurrent ? "text-amber-300 font-bold" : "text-zinc-500"
                      }`}
                    >
                      {String(i + 1).padStart(2, "0")}
                    </span>
                    <span className="truncate">{SLIDE_LABELS[id]}</span>
                  </button>
                );
              })}
            </nav>
          </div>

          <div className="space-y-3 pt-3 border-t border-white/10">
            {activeTrackPlaying && (
              <div className="flex items-center gap-2.5 rounded-xl bg-violet-500/15 border border-violet-400/25 px-3 py-2">
                <Volume2 className="w-4 h-4 text-amber-300 shrink-0" />
                <div className="min-w-0 flex-1">
                  <div className="text-xs font-semibold text-white truncate">
                    {activeTrackPlaying.title}
                  </div>
                  <div className="text-[10px] text-zinc-400 truncate">
                    {activeTrackPlaying.artist_name}
                  </div>
                </div>
              </div>
            )}
            <div className="flex items-center justify-between text-[11px] text-zinc-500 font-mono">
              <span>← → Navigate</span>
              <span>Space Pause</span>
              <span>Esc Exit</span>
            </div>
          </div>
        </aside>

        {/* Story Card (Mobile-first 9:16 stage) */}
        <div
          onPointerDown={handleStagePointerDown}
          onPointerUp={handleStagePointerUp}
          onPointerCancel={() => setHoldPaused(false)}
          className={`relative w-full h-[100dvh] md:h-[min(840px,90dvh)] md:rounded-[2rem] md:border md:border-white/15 md:shadow-2xl overflow-hidden flex flex-col justify-between bg-gradient-to-br ${ambientGradient} pt-[max(0.85rem,env(safe-area-inset-top))] pb-[max(1rem,env(safe-area-inset-bottom))] px-5`}
        >
          {/* Top Story Progress + Chrome */}
          <div className="relative z-20 space-y-3">
            <div
              className="grid gap-1"
              style={{ gridTemplateColumns: `repeat(${totalSlides}, minmax(0, 1fr))` }}
            >
              {slides.map((id, i) => {
                const fill = i < slideIdx ? 1 : i === slideIdx ? progress : 0;
                return (
                  <button
                    key={id}
                    type="button"
                    onClick={() => goTo(i)}
                    aria-label={`Go to slide ${i + 1}: ${SLIDE_LABELS[id]}`}
                    className="h-1.5 rounded-full bg-white/15 overflow-hidden focus:outline-none"
                  >
                    <div
                      className="h-full bg-white rounded-full origin-left"
                      style={{ transform: `scaleX(${fill})` }}
                    />
                  </button>
                );
              })}
            </div>

            <div className="flex items-center justify-between">
              <div className="flex items-center gap-2">
                <div className="w-6 h-6 rounded-md bg-gradient-to-br from-violet-500 to-amber-500 flex items-center justify-center">
                  <Disc3 className="w-3.5 h-3.5 text-white" />
                </div>
                <span className="font-display text-xs font-bold tracking-wide text-white/90">
                  {SLIDE_LABELS[currentSlide]}
                </span>
              </div>

              <div className="flex items-center gap-1.5">
                <button
                  type="button"
                  onClick={() => setPaused((p) => !p)}
                  className="pressable p-2 rounded-full bg-white/10 hover:bg-white/20 text-white"
                  aria-label={paused ? "Resume story" : "Pause story"}
                >
                  {paused ? <Play className="w-3.5 h-3.5" /> : <Pause className="w-3.5 h-3.5" />}
                </button>
                {onClose && (
                  <button
                    type="button"
                    onClick={onClose}
                    className="pressable p-2 rounded-full bg-white/10 hover:bg-white/20 text-white"
                    aria-label="Close Wrapped story"
                  >
                    <X className="w-4 h-4" />
                  </button>
                )}
              </div>
            </div>
          </div>

          {/* Main Slide Stage */}
          <div className="relative z-10 flex-1 flex flex-col justify-center py-3 overflow-y-auto no-scrollbar">
            <AnimatePresence mode="wait" custom={direction}>
              <motion.div
                key={currentSlide}
                custom={direction}
                initial={
                  reduceMotion ? { opacity: 0 } : { opacity: 0, x: direction * 36, scale: 0.98 }
                }
                animate={reduceMotion ? { opacity: 1 } : { opacity: 1, x: 0, scale: 1 }}
                exit={
                  reduceMotion ? { opacity: 0 } : { opacity: 0, x: direction * -36, scale: 0.98 }
                }
                transition={{ duration: 0.24, ease: [0.23, 1, 0.32, 1] }}
                drag={reduceMotion ? false : "x"}
                dragConstraints={{ left: 0, right: 0 }}
                dragElastic={0.18}
                onDragEnd={(_, info) => {
                  if (info.offset.x < -45 || info.velocity.x < -300) next();
                  else if (info.offset.x > 45 || info.velocity.x > 300) prev();
                }}
                className="w-full"
              >
                {/* SLIDE 1: INTRO */}
                {currentSlide === "intro" && (
                  <div className="space-y-6 text-center">
                    <div className="inline-flex items-center gap-1.5 px-3 py-1 rounded-full bg-white/10 border border-white/10 text-xs font-medium text-violet-200">
                      <Sparkles className="w-3.5 h-3.5 text-amber-300" />
                      {data.username}&apos;s {data.period_key}
                    </div>
                    <div className="space-y-2">
                      <h2 className="font-display text-3xl sm:text-4xl font-extrabold tracking-tight leading-[1.08] text-white">
                        {data.personalized_copy?.headline ||
                          data.copy.intro?.headline ||
                          "Your Year in Sound"}
                      </h2>
                      <p className="text-sm text-zinc-300 max-w-xs mx-auto leading-relaxed">
                        {data.personalized_copy?.tagline ||
                          data.copy.intro?.subtext ||
                          "Every late night, deep cut, and repeat."}
                      </p>
                    </div>

                    <div className="grid grid-cols-2 gap-3 pt-1">
                      <div className="rounded-2xl bg-black/35 border border-white/10 p-3.5 backdrop-blur-md">
                        <div className="font-display text-2xl sm:text-3xl font-extrabold text-violet-300 tabular-nums">
                          {animatedMinutes.toLocaleString()}
                        </div>
                        <div className="text-xs text-zinc-400 mt-1">Minutes Listened</div>
                      </div>
                      <div className="rounded-2xl bg-black/35 border border-white/10 p-3.5 backdrop-blur-md">
                        <div className="font-display text-2xl sm:text-3xl font-extrabold text-amber-300 tabular-nums">
                          {animatedStreak}d
                        </div>
                        <div className="text-xs text-zinc-400 mt-1">Longest Streak</div>
                      </div>
                      <div className="rounded-2xl bg-black/25 border border-white/[0.07] p-3">
                        <div className="font-mono text-lg font-bold text-white tabular-nums">
                          {data.overview.unique_artists.toLocaleString()}
                        </div>
                        <div className="text-[11px] text-zinc-400">Artists</div>
                      </div>
                      <div className="rounded-2xl bg-black/25 border border-white/[0.07] p-3">
                        <div className="font-mono text-lg font-bold text-white tabular-nums">
                          {data.overview.unique_tracks.toLocaleString()}
                        </div>
                        <div className="text-[11px] text-zinc-400">Tracks</div>
                      </div>
                    </div>
                  </div>
                )}

                {/* SLIDE 2: EXPLORER VS LOYALIST */}
                {currentSlide === "discovery" && (
                  <div className="space-y-5 text-center">
                    <div className="w-12 h-12 rounded-2xl bg-amber-500/20 border border-amber-400/30 flex items-center justify-center mx-auto">
                      <Compass className="w-6 h-6 text-amber-300" />
                    </div>
                    <div className="space-y-1.5">
                      <span className="text-xs font-medium text-amber-300">Listening Archetype</span>
                      <h2 className="font-display text-3xl font-extrabold text-white">
                        {discoveryLabel}
                      </h2>
                      <p className="text-xs text-zinc-300 max-w-xs mx-auto leading-relaxed">
                        {data.overview.discovery_rate}% of your plays went to artists you discovered
                        for the first time.
                      </p>
                    </div>

                    <div className="rounded-2xl bg-black/35 border border-white/10 p-4 space-y-3">
                      <div className="flex justify-between text-[11px] font-medium text-zinc-400">
                        <span>Loyalist</span>
                        <span className="font-mono text-amber-300 tabular-nums">
                          {data.overview.discovery_rate}% Discovery
                        </span>
                        <span>Explorer</span>
                      </div>
                      <div className="h-2.5 rounded-full bg-white/10 overflow-hidden">
                        <div
                          className="h-full rounded-full bg-gradient-to-r from-violet-500 to-amber-400"
                          style={{ width: `${Math.min(100, Math.max(8, data.overview.discovery_rate))}%` }}
                        />
                      </div>
                    </div>

                    <div className="grid grid-cols-3 gap-2.5">
                      <div className="rounded-2xl bg-black/30 border border-white/10 p-3">
                        <div className="font-mono text-lg font-bold text-white tabular-nums">
                          {data.overview.new_artists}
                        </div>
                        <div className="text-[10px] text-zinc-400">New Artists</div>
                      </div>
                      <div className="rounded-2xl bg-black/30 border border-white/10 p-3">
                        <div className="font-mono text-lg font-bold text-white tabular-nums">
                          {data.overview.active_days}
                        </div>
                        <div className="text-[10px] text-zinc-400">Active Days</div>
                      </div>
                      <div className="rounded-2xl bg-black/30 border border-white/10 p-3">
                        <div className="font-mono text-lg font-bold text-white tabular-nums">
                          {data.overview.total_plays.toLocaleString()}
                        </div>
                        <div className="text-[10px] text-zinc-400">Total Plays</div>
                      </div>
                    </div>
                  </div>
                )}

                {/* SLIDE 3: GUESS & REVEAL #1 ARTIST */}
                {currentSlide === "top_artist" && (
                  <div className="space-y-5 text-center">
                    {!topArtist ? (
                      <p className="text-zinc-400">No artist plays recorded in this period.</p>
                    ) : guessCandidates.length === 3 && !artistRevealed ? (
                      <div className="space-y-5" data-interactive="true">
                        <div className="space-y-1.5">
                          <span className="text-xs font-medium text-amber-300">Quick guess</span>
                          <h2 className="font-display text-3xl font-extrabold tracking-tight text-white">
                            Who was your #1 artist?
                          </h2>
                          <p className="text-xs text-zinc-400">
                            Tap an artist to reveal the answer.
                          </p>
                        </div>

                        <div className="space-y-2.5">
                          {guessCandidates.map((cand) => {
                            const picked = guessedArtistId === cand.id;
                            return (
                              <button
                                key={cand.id}
                                type="button"
                                onClick={() => {
                                  setGuessedArtistId(cand.id);
                                  setTimeout(() => setArtistRevealed(true), 420);
                                }}
                                className={`pressable w-full flex items-center gap-3.5 p-3 rounded-2xl border text-left ${
                                  picked
                                    ? cand.id === topArtist.id
                                      ? "bg-emerald-500/20 border-emerald-400 text-white"
                                      : "bg-rose-500/20 border-rose-400 text-white"
                                    : "bg-black/40 border-white/10 hover:border-white/25 text-zinc-100"
                                }`}
                              >
                                <ArtImage
                                  cacheKey={cand.art_cache_key}
                                  alt={cand.name}
                                  className="w-12 h-12 rounded-xl"
                                />
                                <span className="font-semibold text-base truncate flex-1">
                                  {cand.name}
                                </span>
                                {picked && (
                                  <span className="text-xs font-bold">
                                    {cand.id === topArtist.id ? "Spot on!" : "Close!"}
                                  </span>
                                )}
                              </button>
                            );
                          })}
                        </div>

                        <button
                          type="button"
                          onClick={() => setArtistRevealed(true)}
                          className="pressable text-xs text-zinc-400 hover:text-white underline underline-offset-4"
                        >
                          Just reveal it
                        </button>
                      </div>
                    ) : (
                      <div className="space-y-4">
                        <span className="text-xs font-medium text-violet-300">
                          {guessedArtistId === topArtist.id
                            ? "You nailed it — your #1 Artist"
                            : data.copy.top_artist?.headline || "Your #1 Artist"}
                        </span>

                        <div className="relative flex justify-center py-1">
                          <div className="absolute inset-0 flex items-center justify-center pointer-events-none">
                            <div className="w-44 h-44 rounded-full bg-violet-500/30 blur-2xl" />
                          </div>
                          <ArtImage
                            cacheKey={topArtist.art_cache_key}
                            alt={topArtist.name}
                            className="relative w-44 h-44 rounded-3xl shadow-2xl border border-white/15"
                          />
                        </div>

                        <div className="space-y-1">
                          <h2 className="font-display text-3xl font-extrabold tracking-tight text-white">
                            {topArtist.name}
                          </h2>
                          <div className="text-sm text-zinc-300 tabular-nums">
                            {Math.round(topArtist.minutes).toLocaleString()} minutes ·{" "}
                            {topArtist.plays.toLocaleString()} plays
                          </div>
                        </div>

                        <div className="flex flex-wrap justify-center gap-2 pt-1">
                          {typeof data.top_artist_share_pct === "number" &&
                            data.top_artist_share_pct > 0 && (
                              <span className="px-3 py-1 rounded-full bg-amber-500/20 border border-amber-400/30 text-amber-200 text-xs font-medium tabular-nums">
                                {Math.round(data.top_artist_share_pct)}% of your listening
                              </span>
                            )}
                          {data.top_artist_first_played_utc && (
                            <span className="px-3 py-1 rounded-full bg-white/10 border border-white/10 text-zinc-200 text-xs tabular-nums">
                              First played {data.top_artist_first_played_utc.slice(0, 10)}
                            </span>
                          )}
                        </div>

                        {topArtist.vibe_summary && (
                          <p className="text-xs text-zinc-300/90 max-w-xs mx-auto leading-relaxed">
                            {topArtist.vibe_summary}
                          </p>
                        )}
                      </div>
                    )}
                  </div>
                )}

                {/* SLIDE 4: TOP 5 ARTISTS PODIUM */}
                {currentSlide === "top_artists_podium" && (
                  <div className="space-y-3.5" data-interactive="true">
                    <div className="text-center space-y-1">
                      <h2 className="font-display text-2xl font-extrabold text-white">
                        Your Top 5 Artists
                      </h2>
                      <p className="text-xs text-zinc-400">Tap any artist to inspect their vibe</p>
                    </div>

                    <div className="space-y-2">
                      {data.top_artists.slice(0, 5).map((a, i) => {
                        const expanded = expandedArtistId === a.id;
                        return (
                          <button
                            key={a.id}
                            type="button"
                            onClick={() => setExpandedArtistId(expanded ? null : a.id)}
                            className="pressable w-full text-left rounded-2xl bg-black/40 border border-white/10 hover:border-white/20 p-2.5 space-y-2"
                          >
                            <div className="flex items-center gap-3">
                              <span
                                className={`w-5 text-xs font-mono font-bold text-center ${
                                  i === 0 ? "text-amber-300" : "text-zinc-400"
                                }`}
                              >
                                {i + 1}
                              </span>
                              <ArtImage
                                cacheKey={a.art_cache_key}
                                alt={a.name}
                                className="w-11 h-11 rounded-xl"
                              />
                              <div className="min-w-0 flex-1">
                                <div className="text-sm font-semibold text-white truncate">
                                  {a.name}
                                </div>
                                <div className="text-xs text-zinc-400 font-mono tabular-nums">
                                  {Math.round(a.minutes)}m · {a.plays} plays
                                </div>
                              </div>
                            </div>
                            {expanded && (a.moods.length > 0 || a.vibe_summary) && (
                              <div className="pl-8 space-y-1.5 pt-1 border-t border-white/10">
                                {a.vibe_summary && (
                                  <p className="text-[11px] text-zinc-300 leading-relaxed">
                                    {a.vibe_summary}
                                  </p>
                                )}
                                {a.moods.length > 0 && (
                                  <div className="flex flex-wrap gap-1">
                                    {a.moods.slice(0, 4).map((m) => (
                                      <span
                                        key={m}
                                        className="px-2 py-0.5 rounded bg-violet-500/20 text-violet-200 text-[10px]"
                                      >
                                        {m}
                                      </span>
                                    ))}
                                  </div>
                                )}
                              </div>
                            )}
                          </button>
                        );
                      })}
                    </div>
                  </div>
                )}

                {/* SLIDE: OBSESSION INDEX */}
                {currentSlide === "obsession_index" && data.top_tracks[0] && (
                  <div className="space-y-5 text-center">
                    <div className="w-11 h-11 rounded-2xl bg-violet-500/20 border border-violet-400/30 flex items-center justify-center mx-auto">
                      <Repeat className="w-5 h-5 text-violet-300" />
                    </div>
                    <div className="space-y-1">
                      <span className="text-xs font-medium text-violet-300">Obsession Index</span>
                      <h2 className="font-display text-3xl font-extrabold text-white">
                        {(
                          data.overview.total_plays /
                          Math.max(1, data.overview.unique_tracks)
                        ).toFixed(1)}
                        × avg replays
                      </h2>
                      <p className="text-xs text-zinc-300 max-w-xs mx-auto leading-relaxed">
                        You replayed your #1 track{" "}
                        <span className="text-white font-semibold">
                          {data.top_tracks[0].title}
                        </span>{" "}
                        {data.top_tracks[0].plays} times (
                        {(data.top_tracks[0].minutes / 60).toFixed(1)} hours).
                      </p>
                    </div>

                    <div className="grid grid-cols-2 gap-3">
                      <div className="rounded-2xl bg-black/35 border border-white/10 p-4">
                        <div className="font-mono text-2xl font-bold text-amber-300 tabular-nums">
                          {Math.round(
                            (data.top_tracks[0].plays /
                              Math.max(1, data.overview.total_plays)) *
                              1000
                          ) / 10}
                          %
                        </div>
                        <div className="text-[11px] text-zinc-400 mt-1">
                          #1 Track Share of Plays
                        </div>
                      </div>
                      <div className="rounded-2xl bg-black/35 border border-white/10 p-4">
                        <div className="font-mono text-2xl font-bold text-violet-300 tabular-nums">
                          {Math.round(
                            (data.top_artists
                              .slice(0, 3)
                              .reduce((s, a) => s + a.minutes, 0) /
                              Math.max(1, data.overview.total_minutes)) *
                              100
                          )}
                          %
                        </div>
                        <div className="text-[11px] text-zinc-400 mt-1">
                          Top 3 Artists Share
                        </div>
                      </div>
                    </div>
                  </div>
                )}

                {/* SLIDE 5: TRACK TRIVIA MINI-GAME */}
                {currentSlide === "track_trivia" && triviaPair && (
                  <div className="space-y-5 text-center" data-interactive="true">
                    <div className="w-11 h-11 rounded-2xl bg-violet-500/20 border border-violet-400/30 flex items-center justify-center mx-auto">
                      <HelpCircle className="w-5 h-5 text-violet-300" />
                    </div>
                    <div className="space-y-1">
                      <span className="text-xs font-medium text-amber-300">Soundcheck Trivia</span>
                      <h2 className="font-display text-2xl font-extrabold text-white">
                        Which track did you play more?
                      </h2>
                    </div>

                    <div className="space-y-2.5">
                      {triviaPair.map((track) => {
                        const winnerId = data.top_tracks[1].id;
                        const picked = triviaPickId === track.id;
                        const revealed = triviaPickId !== null;
                        const isWinner = track.id === winnerId;
                        return (
                          <button
                            key={track.id}
                            type="button"
                            disabled={revealed}
                            onClick={() => setTriviaPickId(track.id)}
                            className={`pressable w-full flex items-center gap-3 p-3 rounded-2xl border text-left ${
                              revealed
                                ? isWinner
                                  ? "bg-emerald-500/20 border-emerald-400 text-white"
                                  : picked
                                  ? "bg-rose-500/20 border-rose-400 text-white"
                                  : "bg-black/30 border-white/10 text-zinc-400"
                                : "bg-black/40 border-white/10 hover:border-white/25 text-white"
                            }`}
                          >
                            <ArtImage
                              cacheKey={track.art_cache_key}
                              alt={track.title}
                              className="w-12 h-12 rounded-xl"
                            />
                            <div className="min-w-0 flex-1">
                              <div className="text-sm font-semibold truncate">{track.title}</div>
                              <div className="text-xs text-zinc-400 truncate">
                                {track.artist_name}
                              </div>
                            </div>
                            {revealed && (
                              <span className="font-mono text-xs font-bold tabular-nums shrink-0">
                                {track.plays} plays
                              </span>
                            )}
                          </button>
                        );
                      })}
                    </div>

                    {triviaPickId !== null && (
                      <p className="text-xs text-zinc-300">
                        {triviaPickId === data.top_tracks[1].id
                          ? "Sharp memory! That was your #2 most-played track."
                          : `Close — "${data.top_tracks[1].title}" took the #2 spot.`}
                      </p>
                    )}
                  </div>
                )}

                {/* SLIDE 6: TOP TRACKS + AUDIO PREVIEW */}
                {currentSlide === "top_tracks" && (
                  <div className="space-y-3.5" data-interactive="true">
                    <div className="text-center space-y-1">
                      <h2 className="font-display text-2xl font-extrabold text-white">
                        {data.copy.top_tracks?.headline || "The Heavy Rotation"}
                      </h2>
                      <p className="text-xs text-zinc-400 flex items-center justify-center gap-1">
                        <Volume2 className="w-3.5 h-3.5 text-violet-300" />
                        Tap any track to preview audio
                      </p>
                    </div>

                    <div className="space-y-2">
                      {data.top_tracks.map((t, i) => {
                        const maxPlays = Math.max(1, data.top_tracks[0]?.plays ?? 1);
                        const pct = Math.round((t.plays / maxPlays) * 100);
                        const isPlaying = playingTrackId === t.id;
                        return (
                          <motion.div
                            key={t.id}
                            initial={reduceMotion ? false : { opacity: 0, y: 8 }}
                            animate={{ opacity: 1, y: 0 }}
                            transition={{
                              duration: 0.25,
                              delay: reduceMotion ? 0 : i * 0.05,
                              ease: [0.23, 1, 0.32, 1],
                            }}
                            className={`relative overflow-hidden flex items-center gap-3 p-2.5 rounded-2xl border ${
                              isPlaying
                                ? "bg-violet-950/60 border-violet-400/50"
                                : "bg-black/40 border-white/10"
                            }`}
                          >
                            <div
                              className="absolute inset-y-0 left-0 bg-violet-500/10 pointer-events-none"
                              style={{ width: `${pct}%` }}
                            />
                            <span className="relative w-5 text-xs font-mono font-bold text-amber-300 text-center">
                              {i + 1}
                            </span>
                            <ArtImage
                              cacheKey={t.art_cache_key}
                              alt={t.title}
                              className="relative w-11 h-11 rounded-xl"
                            />
                            <div className="relative min-w-0 flex-1">
                              <div className="text-sm font-semibold text-white truncate">
                                {t.title}
                              </div>
                              <div className="text-xs text-zinc-400 truncate tabular-nums">
                                {t.artist_name} · {t.plays} plays
                              </div>
                            </div>
                            <button
                              type="button"
                              onClick={() => toggleTrackPreview(t.id)}
                              className={`relative pressable p-2.5 rounded-full shrink-0 ${
                                isPlaying
                                  ? "bg-amber-400 text-surface-950"
                                  : "bg-white/10 hover:bg-white/20 text-white"
                              }`}
                              aria-label={isPlaying ? `Pause ${t.title}` : `Preview ${t.title}`}
                            >
                              {audioLoadingId === t.id ? (
                                <Loader2 className="w-3.5 h-3.5 animate-spin" />
                              ) : isPlaying ? (
                                <Pause className="w-3.5 h-3.5" />
                              ) : (
                                <Play className="w-3.5 h-3.5" />
                              )}
                            </button>
                          </motion.div>
                        );
                      })}
                    </div>

                    {/* Volume & Mute Bar */}
                    <div className="flex items-center gap-2.5 rounded-2xl bg-black/35 border border-white/10 px-3.5 py-2">
                      <button
                        type="button"
                        onClick={() => setMuted((m) => !m)}
                        className="pressable text-zinc-300 hover:text-white"
                        aria-label={muted ? "Unmute preview" : "Mute preview"}
                      >
                        {muted || previewVolume === 0 ? (
                          <VolumeX className="w-4 h-4 text-rose-400" />
                        ) : (
                          <Volume2 className="w-4 h-4 text-violet-300" />
                        )}
                      </button>
                      <input
                        type="range"
                        min={0}
                        max={1}
                        step={0.02}
                        value={muted ? 0 : previewVolume}
                        onChange={(e) => {
                          setMuted(false);
                          setPreviewVolume(Number(e.target.value));
                        }}
                        aria-label="Preview volume"
                        className="w-full accent-violet-400 h-1.5 cursor-pointer"
                      />
                      <span className="font-mono text-[10px] text-zinc-400 tabular-nums w-8 text-right">
                        {muted ? "0%" : `${Math.round(previewVolume * 100)}%`}
                      </span>
                    </div>

                    {audioError && (
                      <p className="text-center text-xs text-amber-300/90">{audioError}</p>
                    )}
                  </div>
                )}

                {/* SLIDE 7: TOP ALBUM VINYL + CRATE */}
                {currentSlide === "top_album" && (
                  <div className="space-y-4 text-center" data-interactive="true">
                    <h2 className="font-display text-2xl font-extrabold text-white">
                      {showAlbumList ? "Your Top 5 Albums" : "On the Turntable"}
                    </h2>

                    {!topAlbum ? (
                      <p className="text-zinc-400">No album plays in this period.</p>
                    ) : showAlbumList ? (
                      <div className="space-y-2 text-left">
                        {data.top_albums.slice(0, 5).map((al, i) => (
                          <div
                            key={`${al.album_name}-${i}`}
                            className="flex items-center gap-3 p-2.5 rounded-2xl bg-black/40 border border-white/10"
                          >
                            <span className="w-5 text-xs font-mono font-bold text-amber-300 text-center">
                              {i + 1}
                            </span>
                            <ArtImage
                              cacheKey={al.art_cache_key}
                              alt={al.album_name}
                              className="w-11 h-11 rounded-xl"
                            />
                            <div className="min-w-0 flex-1">
                              <div className="text-sm font-semibold text-white truncate">
                                {al.album_name}
                              </div>
                              <div className="text-xs text-zinc-400 truncate tabular-nums">
                                {al.artist_name} · {Math.round(al.minutes)}m
                              </div>
                            </div>
                          </div>
                        ))}
                      </div>
                    ) : (
                      <>
                        <div className="relative flex justify-center py-2">
                          <button
                            type="button"
                            onClick={() => setVinylSpinning((s) => !s)}
                            className="pressable relative focus:outline-none"
                            aria-label={vinylSpinning ? "Pause vinyl spin" : "Spin vinyl"}
                          >
                            <div
                              className={`absolute -right-8 top-3 w-36 h-36 rounded-full bg-gradient-to-br from-zinc-900 via-zinc-800 to-black border border-white/15 shadow-2xl flex items-center justify-center ${
                                vinylSpinning ? "animate-vinyl" : "animate-vinyl-paused"
                              }`}
                            >
                              <div className="w-12 h-12 rounded-full bg-gradient-to-br from-amber-500 to-rose-500 border-2 border-black flex items-center justify-center">
                                <div className="w-2.5 h-2.5 rounded-full bg-black" />
                              </div>
                            </div>
                            <ArtImage
                              cacheKey={topAlbum.art_cache_key}
                              alt={topAlbum.album_name}
                              className="relative w-44 h-44 rounded-2xl shadow-2xl border border-white/15"
                            />
                          </button>
                        </div>

                        <div className="space-y-1 pt-1">
                          <div className="font-display text-2xl font-extrabold text-white leading-tight">
                            {topAlbum.album_name}
                          </div>
                          <div className="text-sm text-zinc-300">{topAlbum.artist_name}</div>
                          <div className="text-xs font-mono text-amber-300 pt-1 tabular-nums">
                            {Math.round(topAlbum.minutes).toLocaleString()} minutes ·{" "}
                            {topAlbum.plays.toLocaleString()} plays
                          </div>
                        </div>
                      </>
                    )}

                    {data.top_albums.length > 1 && (
                      <button
                        type="button"
                        onClick={() => setShowAlbumList((s) => !s)}
                        className="pressable px-3.5 py-1.5 rounded-full bg-white/10 hover:bg-white/20 text-xs font-medium text-zinc-200"
                      >
                        {showAlbumList ? "Back to #1 Vinyl" : "View Top 5 Albums"}
                      </button>
                    )}
                  </div>
                )}

                {/* SLIDE 8: MONTHLY TIMELINE, BIGGEST DAY & LONGEST BINGE */}
                {currentSlide === "timeline_binge" && (
                  <div className="space-y-4" data-interactive="true">
                    <div className="text-center space-y-1">
                      <h2 className="font-display text-2xl font-extrabold text-white">
                        Your Year in Motion
                      </h2>
                      <p className="text-xs text-zinc-400">Tap a month bar to inspect its leader</p>
                    </div>

                    {monthlyTimeline.length > 0 && (
                      <div className="rounded-2xl bg-black/35 border border-white/10 p-4 space-y-3">
                        <div className="flex items-end gap-1.5 h-28 pt-2">
                          {monthlyTimeline.map((m, idx) => {
                            const maxM = Math.max(1, ...monthlyTimeline.map((x) => x.minutes));
                            const hPct = Math.max(10, Math.round((m.minutes / maxM) * 100));
                            const isSelected = selectedMonthIdx === idx;
                            return (
                              <button
                                key={m.month}
                                type="button"
                                onClick={() => setSelectedMonthIdx(isSelected ? null : idx)}
                                className="flex-1 flex flex-col items-center justify-end gap-1.5 h-full group focus:outline-none"
                              >
                                <div
                                  className={`w-full rounded-t-md transition-colors ${
                                    isSelected
                                      ? "bg-amber-400"
                                      : "bg-gradient-to-t from-violet-600 to-fuchsia-400 group-hover:from-violet-500"
                                  }`}
                                  style={{ height: `${hPct}%` }}
                                />
                                <span className="text-[9px] font-mono text-zinc-400">
                                  {m.month.slice(5)}
                                </span>
                              </button>
                            );
                          })}
                        </div>

                        {selectedMonthIdx !== null && monthlyTimeline[selectedMonthIdx] ? (
                          <div className="flex items-center justify-between text-xs bg-white/5 rounded-xl px-3 py-2 border border-white/10">
                            <span className="font-mono text-amber-300">
                              {monthlyTimeline[selectedMonthIdx].month}
                            </span>
                            <span className="text-zinc-200 truncate mx-2">
                              {monthlyTimeline[selectedMonthIdx].top_artist || "—"}
                            </span>
                            <span className="font-mono text-zinc-300 tabular-nums shrink-0">
                              {Math.round(monthlyTimeline[selectedMonthIdx].minutes)}m
                            </span>
                          </div>
                        ) : (
                          <div className="text-[11px] text-center text-zinc-500">
                            {monthlyTimeline.length} active months tracked
                          </div>
                        )}
                      </div>
                    )}

                    <div className="grid grid-cols-1 gap-2.5">
                      {data.biggest_day && (
                        <div className="rounded-2xl bg-gradient-to-r from-amber-500/15 to-rose-500/15 border border-amber-400/25 p-3.5 flex items-center gap-3">
                          <div className="w-9 h-9 rounded-xl bg-amber-500/20 flex items-center justify-center shrink-0">
                            <Flame className="w-4 h-4 text-amber-300" />
                          </div>
                          <div className="min-w-0">
                            <div className="text-[11px] text-amber-200/90 font-medium">
                              Biggest Listening Day
                            </div>
                            <div className="text-sm font-bold text-white tabular-nums">
                              {data.biggest_day.date} · {Math.round(data.biggest_day.minutes)}m (
                              {data.biggest_day.plays} plays)
                            </div>
                          </div>
                        </div>
                      )}

                      {data.longest_binge && (
                        <div className="rounded-2xl bg-white/5 border border-white/10 p-3.5 flex items-center justify-between gap-3">
                          <div className="min-w-0">
                            <div className="text-[11px] text-violet-300 font-medium">
                              Longest Marathon Session
                            </div>
                            <div className="text-sm font-bold text-white tabular-nums">
                              {Math.round(data.longest_binge.minutes)} minutes non-stop
                            </div>
                            <div className="text-[11px] text-zinc-400 tabular-nums">
                              {data.longest_binge.plays} tracks · {data.longest_binge.start_utc.slice(0, 10)}
                            </div>
                          </div>
                        </div>
                      )}
                    </div>
                  </div>
                )}

                {/* SLIDE: WEEKLY RHYTHM */}
                {currentSlide === "weekly_rhythm" && (
                  <div className="space-y-5" data-interactive="true">
                    <div className="text-center space-y-1">
                      <span className="text-xs font-medium text-amber-300">Weekly Rhythm</span>
                      <h2 className="font-display text-3xl font-extrabold text-white">
                        {dailyTotals[peakDayIdx]?.label}s hit different
                      </h2>
                      <p className="text-xs text-zinc-400 tabular-nums">
                        Peak day: {dailyTotals[peakDayIdx]?.plays ?? 0} plays
                      </p>
                    </div>

                    <div className="rounded-2xl bg-black/35 border border-white/10 p-4 space-y-3">
                      <div className="flex items-end gap-2 h-32">
                        {dailyTotals.map((d, idx) => {
                          const maxD = Math.max(1, ...dailyTotals.map((x) => x.plays));
                          const hPct = Math.max(10, Math.round((d.plays / maxD) * 100));
                          const isPeak = idx === peakDayIdx;
                          const isSelected = idx === selectedDayIdx;
                          return (
                            <button
                              key={d.label}
                              type="button"
                              onClick={() => setSelectedDayIdx(isSelected ? null : idx)}
                              className="flex-1 h-full flex flex-col items-center justify-end gap-1.5 focus:outline-none"
                            >
                              <div
                                className={`w-full rounded-t-lg transition-colors ${
                                  isSelected
                                    ? "bg-white"
                                    : isPeak
                                    ? "bg-amber-400"
                                    : "bg-violet-500/60 hover:bg-violet-400"
                                }`}
                                style={{ height: `${hPct}%` }}
                              />
                              <span className="text-[10px] font-mono text-zinc-400">{d.label}</span>
                            </button>
                          );
                        })}
                      </div>
                      <div className="text-center text-xs text-zinc-300 tabular-nums">
                        {selectedDayIdx !== null
                          ? `${dailyTotals[selectedDayIdx].label}: ${dailyTotals[selectedDayIdx].plays} plays`
                          : "Tap any day to inspect"}
                      </div>
                    </div>
                  </div>
                )}

                {/* SLIDE 9: PERSONA & INTERACTIVE 24H CLOCK */}
                {currentSlide === "persona_clock" && (
                  <div className="space-y-5" data-interactive="true">
                    <div className="text-center space-y-1">
                      <span className="text-xs text-cyan-300 font-medium">
                        {data.copy.listening_clock?.headline || "Your Listening Persona"}
                      </span>
                      <h2 className="font-display text-3xl font-extrabold text-white">
                        {data.persona}
                      </h2>
                      <p className="text-xs text-zinc-400 tabular-nums">
                        Peak hour: {String(peakHour).padStart(2, "0")}:00 ({hourlyTotals[peakHour]}{" "}
                        plays)
                      </p>
                    </div>

                    <div className="rounded-2xl bg-black/35 border border-white/10 p-4 space-y-3">
                      <div className="flex items-end gap-1 h-28">
                        {hourlyTotals.map((cnt, h) => {
                          const maxH = Math.max(1, ...hourlyTotals);
                          const hPct = Math.max(8, Math.round((cnt / maxH) * 100));
                          const isPeak = h === peakHour;
                          const isSelected = h === selectedHour;
                          return (
                            <button
                              key={h}
                              type="button"
                              onClick={() => setSelectedHour(isSelected ? null : h)}
                              className="flex-1 h-full flex items-end focus:outline-none"
                              aria-label={`${h}:00 — ${cnt} plays`}
                            >
                              <div
                                className={`w-full rounded-t-sm transition-colors ${
                                  isSelected
                                    ? "bg-amber-400"
                                    : isPeak
                                    ? "bg-cyan-400"
                                    : cnt === 0
                                    ? "bg-white/10"
                                    : "bg-cyan-500/50 hover:bg-cyan-400/80"
                                }`}
                                style={{ height: `${hPct}%` }}
                              />
                            </button>
                          );
                        })}
                      </div>
                      <div className="flex justify-between text-[10px] font-mono text-zinc-500">
                        <span>00h</span>
                        <span>06h</span>
                        <span>12h</span>
                        <span>18h</span>
                        <span>23h</span>
                      </div>
                      <div className="text-center text-xs text-zinc-300 tabular-nums">
                        {selectedHour !== null
                          ? `${String(selectedHour).padStart(2, "0")}:00 — ${hourlyTotals[selectedHour]} plays`
                          : "Tap any hour bar to inspect"}
                      </div>
                    </div>
                  </div>
                )}

                {/* SLIDE: MOOD SEASONS */}
                {currentSlide === "vibe_seasons" && data.vibes.trajectory.length > 0 && (
                  <div className="space-y-4" data-interactive="true">
                    <div className="text-center space-y-1">
                      <span className="text-xs font-medium text-rose-300">Mood Seasons</span>
                      <h2 className="font-display text-2xl font-extrabold text-white">
                        How Your Sound Shifted
                      </h2>
                    </div>

                    <div className="flex justify-center gap-1.5">
                      {(["energy", "valence"] as const).map((metric) => (
                        <button
                          key={metric}
                          type="button"
                          onClick={() => setVibeMetric(metric)}
                          className={`pressable px-3.5 py-1.5 rounded-full text-xs font-semibold capitalize border ${
                            vibeMetric === metric
                              ? "bg-white text-surface-950 border-white"
                              : "bg-black/40 text-zinc-300 border-white/15"
                          }`}
                        >
                          {metric === "energy" ? "Energy" : "Positivity (Valence)"}
                        </button>
                      ))}
                    </div>

                    <div className="rounded-2xl bg-black/35 border border-white/10 p-4 space-y-2.5">
                      <div className="flex items-end gap-1.5 h-32">
                        {data.vibes.trajectory.map((pt) => {
                          const val = pt[vibeMetric];
                          const hPct = Math.max(12, Math.round((val / 5) * 100));
                          return (
                            <div
                              key={pt.month}
                              className="flex-1 h-full flex flex-col items-center justify-end gap-1"
                            >
                              <span className="text-[9px] font-mono text-zinc-400 tabular-nums">
                                {val.toFixed(1)}
                              </span>
                              <div
                                className={`w-full rounded-t-md ${
                                  vibeMetric === "energy"
                                    ? "bg-gradient-to-t from-violet-600 to-rose-400"
                                    : "bg-gradient-to-t from-cyan-600 to-amber-300"
                                }`}
                                style={{ height: `${hPct}%` }}
                              />
                              <span className="text-[9px] font-mono text-zinc-500">
                                {pt.month.slice(5)}
                              </span>
                            </div>
                          );
                        })}
                      </div>
                      <div className="text-[11px] text-center text-zinc-400">
                        1.0 = mellow / introspective · 5.0 = intense / euphoric
                      </div>
                    </div>
                  </div>
                )}

                {/* SLIDE 10: SONIC AURA & SUBGENRES */}
                {currentSlide === "sonic_aura" && (
                  <div className="space-y-5 text-center" data-interactive="true">
                    <div className="space-y-1">
                      <h2 className="font-display text-3xl font-extrabold text-white">
                        {data.copy.vibe_trajectory?.headline || "Your Sonic Aura"}
                      </h2>
                      {data.personalized_copy?.narrative && (
                        <p className="text-xs text-zinc-300 max-w-xs mx-auto leading-relaxed pt-1">
                          {data.personalized_copy.narrative}
                        </p>
                      )}
                    </div>

                    {data.vibes.moods.length > 0 ? (
                      <div className="flex flex-wrap justify-center gap-2">
                        {data.vibes.moods.slice(0, 7).map((m) => {
                          const active = selectedMood === m.mood;
                          return (
                            <button
                              key={m.mood}
                              type="button"
                              onClick={() => setSelectedMood(active ? null : m.mood)}
                              className={`pressable px-3.5 py-2 rounded-full border text-xs font-semibold capitalize ${
                                active
                                  ? "bg-rose-500/30 border-rose-300 text-white"
                                  : "bg-black/35 border-white/15 text-zinc-200 hover:border-white/30"
                              }`}
                            >
                              {m.mood} <span className="font-mono text-zinc-400 ml-1">{m.count}</span>
                            </button>
                          );
                        })}
                      </div>
                    ) : (
                      <p className="text-sm text-zinc-400">
                        Run OpenRouter vibe tagging in Admin to reveal your mood spectrum.
                      </p>
                    )}

                    {topSubgenres.length > 0 && (
                      <div className="pt-2 space-y-2">
                        <div className="text-xs text-zinc-400">Top Subgenres</div>
                        <div className="flex flex-wrap justify-center gap-1.5">
                          {topSubgenres.slice(0, 5).map((g) => (
                            <span
                              key={g.name}
                              className="px-2.5 py-1 rounded-lg bg-white/10 text-zinc-200 text-[11px] font-medium"
                            >
                              {g.name}
                            </span>
                          ))}
                        </div>
                      </div>
                    )}
                  </div>
                )}

                {/* SLIDE 11: LYRIC SPOTLIGHT */}
                {currentSlide === "lyric_moment" && data.top_track_lyric && (
                  <div className="space-y-5 text-center">
                    <div className="w-11 h-11 rounded-2xl bg-rose-500/20 border border-rose-400/30 flex items-center justify-center mx-auto">
                      <Quote className="w-5 h-5 text-rose-300" />
                    </div>
                    <div className="space-y-3 rounded-3xl bg-black/40 border border-white/10 p-5">
                      {data.top_track_lyric.lines.map((line, i) => (
                        <p
                          key={i}
                          className="font-display text-lg sm:text-xl font-bold text-white leading-snug"
                        >
                          &ldquo;{line}&rdquo;
                        </p>
                      ))}
                    </div>
                    <div className="text-xs text-zinc-300">
                      <span className="font-semibold text-white">
                        {data.top_track_lyric.track_title}
                      </span>{" "}
                      · {data.top_track_lyric.artist_name}
                    </div>
                  </div>
                )}

                {/* SLIDE: TIME CAPSULE (TAP TO FLIP) */}
                {currentSlide === "time_capsule" && (
                  <div className="space-y-4 text-center" data-interactive="true">
                    <div className="w-11 h-11 rounded-2xl bg-cyan-500/20 border border-cyan-400/30 flex items-center justify-center mx-auto">
                      <Clock className="w-5 h-5 text-cyan-300" />
                    </div>
                    <div className="space-y-1">
                      <h2 className="font-display text-2xl font-extrabold text-white">
                        Time Capsule
                      </h2>
                      <p className="text-xs text-zinc-400">Tap each card to reveal a hidden stat</p>
                    </div>

                    <div className="space-y-2.5 text-left">
                      {[
                        {
                          title: "Non-Stop Listening Equivalent",
                          reveal: `${(totalMinutesRounded / 1440).toFixed(1)} full 24-hour days of music`,
                        },
                        {
                          title: "Night Owl vs. Daylight Split",
                          reveal: (() => {
                            const night = hourlyTotals
                              .filter((_, h) => h >= 20 || h < 5)
                              .reduce((a, b) => a + b, 0);
                            const total = Math.max(
                              1,
                              hourlyTotals.reduce((a, b) => a + b, 0)
                            );
                            const nightPct = Math.round((night / total) * 100);
                            return `${nightPct}% after dark (8pm–5am) · ${100 - nightPct}% daytime`;
                          })(),
                        },
                        {
                          title: "Daily Ritual Pace",
                          reveal: `${Math.round(
                            totalMinutesRounded / Math.max(1, data.overview.active_days)
                          )} minutes per active listening day`,
                        },
                      ].map((card, idx) => {
                        const flipped = !!flippedCapsules[idx];
                        return (
                          <button
                            key={idx}
                            type="button"
                            onClick={() =>
                              setFlippedCapsules((prevMap) => ({
                                ...prevMap,
                                [idx]: !prevMap[idx],
                              }))
                            }
                            className={`pressable w-full rounded-2xl border p-4 transition-colors ${
                              flipped
                                ? "bg-cyan-500/15 border-cyan-400/40"
                                : "bg-black/40 border-white/10 hover:border-white/25"
                            }`}
                          >
                            <div className="text-[11px] font-medium text-zinc-400">
                              {card.title}
                            </div>
                            <div className="text-sm font-bold text-white mt-1">
                              {flipped ? card.reveal : "Tap to reveal"}
                            </div>
                          </button>
                        );
                      })}
                    </div>
                  </div>
                )}

                {/* SLIDE 12: 5 SHAREABLE POSTER LAYOUTS */}
                {currentSlide === "poster" && (
                  <div className="space-y-3.5" data-interactive="true">
                    {/* Card Kind Switcher */}
                    <div className="flex items-center gap-1.5 overflow-x-auto no-scrollbar pb-0.5">
                      {POSTER_KINDS.map((k) => (
                        <button
                          key={k.key}
                          type="button"
                          onClick={() => setPosterKind(k.key)}
                          className={`pressable shrink-0 px-3 py-1 rounded-full text-[11px] font-semibold border ${
                            posterKind === k.key
                              ? "bg-white text-surface-950 border-white"
                              : "bg-black/40 text-zinc-300 border-white/15"
                          }`}
                        >
                          {k.label}
                        </button>
                      ))}
                    </div>

                    {/* Exportable Card */}
                    <div
                      ref={cardRef}
                      className={`rounded-3xl bg-gradient-to-br ${POSTER_THEMES[posterTheme].bg} border ${POSTER_THEMES[posterTheme].border} p-5 space-y-4 shadow-2xl`}
                    >
                      <div className="flex items-center justify-between">
                        <span
                          className={`font-display text-sm font-extrabold ${POSTER_THEMES[posterTheme].accent}`}
                        >
                          JellyWrap {data.period_key}
                        </span>
                        <span
                          className={`px-2 py-0.5 rounded-full text-[11px] font-medium ${POSTER_THEMES[posterTheme].badge}`}
                        >
                          {data.username}
                        </span>
                      </div>

                      {posterKind === "summary" && (
                        <>
                          <div className="flex items-center gap-3.5">
                            {topArtist && (
                              <ArtImage
                                cacheKey={topArtist.art_cache_key}
                                alt={topArtist.name}
                                className="w-16 h-16 rounded-2xl border border-white/15"
                              />
                            )}
                            <div className="min-w-0">
                              <div className="text-[11px] text-zinc-400">Top Artist</div>
                              <div className="font-display text-lg font-extrabold text-white truncate">
                                {topArtist ? topArtist.name : "—"}
                              </div>
                              <div className="text-xs text-zinc-300">{data.persona}</div>
                            </div>
                          </div>

                          <div className="grid grid-cols-3 gap-2 pt-2 border-t border-white/10">
                            <div>
                              <div className="text-[10px] text-zinc-400">Minutes</div>
                              <div className="font-mono text-base font-bold text-white tabular-nums">
                                {totalMinutesRounded.toLocaleString()}
                              </div>
                            </div>
                            <div>
                              <div className="text-[10px] text-zinc-400">Artists</div>
                              <div className="font-mono text-base font-bold text-white tabular-nums">
                                {data.overview.unique_artists}
                              </div>
                            </div>
                            <div>
                              <div className="text-[10px] text-zinc-400">Streak</div>
                              <div className="font-mono text-base font-bold text-white tabular-nums">
                                {data.overview.longest_streak}d
                              </div>
                            </div>
                          </div>

                          <div className="space-y-1 pt-2 border-t border-white/10">
                            <div className="text-[10px] text-zinc-400">Heavy Rotation</div>
                            {data.top_tracks.slice(0, 3).map((t, i) => (
                              <div key={t.id} className="text-xs text-zinc-100 truncate">
                                <span className="font-mono text-zinc-400 mr-1.5">{i + 1}.</span>
                                {t.title} — <span className="text-zinc-400">{t.artist_name}</span>
                              </div>
                            ))}
                          </div>
                        </>
                      )}

                      {posterKind === "artists" && (
                        <div className="space-y-2.5">
                          <div className="text-xs font-semibold text-zinc-300">Top 5 Artists</div>
                          {data.top_artists.slice(0, 5).map((a, i) => (
                            <div key={a.id} className="flex items-center gap-2.5">
                              <span className="w-4 font-mono text-xs font-bold text-amber-300">
                                {i + 1}
                              </span>
                              <ArtImage
                                cacheKey={a.art_cache_key}
                                alt={a.name}
                                className="w-9 h-9 rounded-lg"
                              />
                              <span className="text-xs font-semibold text-white truncate flex-1">
                                {a.name}
                              </span>
                              <span className="font-mono text-[11px] text-zinc-300 tabular-nums">
                                {Math.round(a.minutes)}m
                              </span>
                            </div>
                          ))}
                        </div>
                      )}

                      {posterKind === "tracks" && (
                        <div className="space-y-2.5">
                          <div className="text-xs font-semibold text-zinc-300">Top 5 Tracks</div>
                          {data.top_tracks.slice(0, 5).map((t, i) => (
                            <div key={t.id} className="flex items-center gap-2.5">
                              <span className="w-4 font-mono text-xs font-bold text-amber-300">
                                {i + 1}
                              </span>
                              <ArtImage
                                cacheKey={t.art_cache_key}
                                alt={t.title}
                                className="w-9 h-9 rounded-lg"
                              />
                              <div className="min-w-0 flex-1">
                                <div className="text-xs font-semibold text-white truncate">
                                  {t.title}
                                </div>
                                <div className="text-[10px] text-zinc-400 truncate">
                                  {t.artist_name}
                                </div>
                              </div>
                              <span className="font-mono text-[11px] text-zinc-300 tabular-nums">
                                {t.plays}×
                              </span>
                            </div>
                          ))}
                        </div>
                      )}

                      {posterKind === "albums" && (
                        <div className="space-y-2.5">
                          <div className="text-xs font-semibold text-zinc-300">Top 5 Albums</div>
                          {data.top_albums.slice(0, 5).map((al, i) => (
                            <div key={`${al.album_name}-${i}`} className="flex items-center gap-2.5">
                              <span className="w-4 font-mono text-xs font-bold text-amber-300">
                                {i + 1}
                              </span>
                              <ArtImage
                                cacheKey={al.art_cache_key}
                                alt={al.album_name}
                                className="w-9 h-9 rounded-lg"
                              />
                              <div className="min-w-0 flex-1">
                                <div className="text-xs font-semibold text-white truncate">
                                  {al.album_name}
                                </div>
                                <div className="text-[10px] text-zinc-400 truncate">
                                  {al.artist_name}
                                </div>
                              </div>
                              <span className="font-mono text-[11px] text-zinc-300 tabular-nums">
                                {Math.round(al.minutes)}m
                              </span>
                            </div>
                          ))}
                        </div>
                      )}

                      {posterKind === "aura" && (
                        <div className="space-y-3">
                          <div>
                            <div className="text-[11px] text-zinc-400">Listening Persona</div>
                            <div className="font-display text-xl font-extrabold text-white">
                              {data.persona}
                            </div>
                            <div className="text-xs text-zinc-300 tabular-nums">
                              Peak at {String(peakHour).padStart(2, "0")}:00 ·{" "}
                              {data.overview.discovery_rate}% Discovery
                            </div>
                          </div>
                          {data.vibes.moods.length > 0 && (
                            <div className="flex flex-wrap gap-1.5 pt-1">
                              {data.vibes.moods.slice(0, 6).map((m) => (
                                <span
                                  key={m.mood}
                                  className="px-2.5 py-1 rounded-full bg-white/10 text-[11px] text-zinc-100 capitalize"
                                >
                                  {m.mood}
                                </span>
                              ))}
                            </div>
                          )}
                          {topSubgenres.length > 0 && (
                            <div className="text-[11px] text-zinc-300 pt-1 border-t border-white/10">
                              Subgenres: {topSubgenres.slice(0, 3).map((g) => g.name).join(" · ")}
                            </div>
                          )}
                        </div>
                      )}
                    </div>

                    {/* Theme Picker */}
                    <div className="flex items-center justify-center gap-2">
                      {(Object.keys(POSTER_THEMES) as PosterTheme[]).map((key) => (
                        <button
                          key={key}
                          type="button"
                          onClick={() => setPosterTheme(key)}
                          className={`pressable px-3 py-1 rounded-full text-[11px] font-medium border ${
                            posterTheme === key
                              ? "bg-white text-surface-950 border-white"
                              : "bg-black/40 text-zinc-300 border-white/15"
                          }`}
                        >
                          {POSTER_THEMES[key].label}
                        </button>
                      ))}
                    </div>

                    <div className="grid grid-cols-2 gap-2.5">
                      <button
                        type="button"
                        onClick={downloadPng}
                        disabled={exporting}
                        className="pressable flex items-center justify-center gap-2 py-2.5 rounded-xl bg-white text-surface-950 text-sm font-semibold disabled:opacity-50"
                      >
                        <Download className="w-4 h-4" />
                        {exporting ? "Saving..." : "Save PNG"}
                      </button>
                      <button
                        type="button"
                        onClick={shareCard}
                        disabled={exporting}
                        className="pressable flex items-center justify-center gap-2 py-2.5 rounded-xl bg-gradient-to-r from-violet-600 to-rose-500 text-white text-sm font-semibold disabled:opacity-50"
                      >
                        <Share2 className="w-4 h-4" />
                        Share
                      </button>
                    </div>
                  </div>
                )}
              </motion.div>
            </AnimatePresence>
          </div>

          {/* Bottom Controls */}
          <div className="relative z-20 flex items-center justify-between pt-3 border-t border-white/10">
            <button
              type="button"
              onClick={prev}
              disabled={slideIdx === 0}
              className="pressable flex items-center gap-1 px-2.5 py-1.5 rounded-lg text-xs font-medium text-zinc-300 hover:text-white disabled:opacity-30"
            >
              <ChevronLeft className="w-4 h-4" /> Prev
            </button>
            <span className="font-mono text-xs text-zinc-400 tabular-nums">
              {slideIdx + 1} / {totalSlides}
            </span>
            <button
              type="button"
              onClick={next}
              disabled={slideIdx === totalSlides - 1}
              className="pressable flex items-center gap-1 px-2.5 py-1.5 rounded-lg text-xs font-medium text-zinc-300 hover:text-white disabled:opacity-30"
            >
              Next <ChevronRight className="w-4 h-4" />
            </button>
          </div>
        </div>
      </div>
    </div>
  );

  return createPortal(deckContent, document.body);
}
