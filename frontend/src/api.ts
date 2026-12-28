export interface UserProfile {
  user_id: string;
  username: string;
  display_name: string;
  is_admin: boolean;
  timezone: string;
  min_play_sec: number;
  allow_shared_blend: boolean;
  last_login_at: string | null;
}

export interface OverviewStats {
  total_plays: number;
  total_minutes: number;
  unique_tracks: number;
  unique_artists: number;
  active_days: number;
  longest_streak: number;
  current_streak: number;
  discovery_rate: number;
  new_artists: number;
}

export interface TopArtist {
  id: number;
  name: string;
  art_cache_key: string | null;
  plays: number;
  minutes: number;
  moods: string[];
  energy: number | null;
  valence: number | null;
  vibe_summary: string | null;
}

export interface TopAlbum {
  album_name: string;
  artist_name: string;
  artist_id: number | null;
  art_cache_key: string | null;
  plays: number;
  minutes: number;
}

export interface TopTrack {
  id: number;
  title: string;
  album_name: string;
  artist_name: string;
  artist_id: number | null;
  art_cache_key: string | null;
  is_orphaned: boolean;
  plays: number;
  minutes: number;
}

export interface ArtistDetail {
  id: number;
  name: string;
  art_cache_key: string | null;
  moods: string[];
  subgenres: string[];
  energy: number | null;
  valence: number | null;
  vibe_summary: string | null;
  first_played_utc: string | null;
  total_plays: number;
  total_minutes: number;
  top_tracks: { id: number; title: string; album_name: string; plays: number; minutes: number }[];
  timeline: { date: string; plays: number; minutes: number }[];
}

export interface VibeData {
  moods: { mood: string; count: number }[];
  trajectory: { month: string; energy: number; valence: number }[];
}

export interface DeviceStat {
  client_name: string;
  device_name: string;
  plays: number;
  minutes: number;
}

export interface LastfmPreview {
  total_parsed: number;
  new_plays: number;
  duplicates: number;
  orphan_reconciled: number;
  committed: boolean;
}

export interface AdminStatus {
  sync_state: Record<string, string>;
  user_count: number;
  play_count: number;
  untagged_artists: number;
  legacy_vibes_count: number;
  low_confidence_count: number;
  openrouter_configured: boolean;
  lastfm_configured: boolean;
  musicbrainz_enabled: boolean;
  web_fallback_enabled: boolean;
}

export interface CopyTemplate {
  template_key: string;
  headline: string;
  subtext: string;
  generated_at: string;
}

export interface WrappedPayload {
  period_key: string;
  username: string;
  overview: OverviewStats;
  top_artists: TopArtist[];
  top_artist_first_played_utc: string | null;
  top_artist_share_pct: number;
  top_tracks: TopTrack[];
  top_track_lyric?: { track_title: string; artist_name: string; lines: string[] } | null;
  top_albums: TopAlbum[];
  persona: string;
  heatmap: number[][];
  vibes: VibeData;
  top_subgenres: { name: string; count: number }[];
  biggest_day: { date: string; minutes: number; plays: number } | null;
  longest_binge: { start_utc: string; end_utc: string; plays: number; minutes: number } | null;
  monthly_timeline: { month: string; minutes: number; plays: number; top_artist: string | null }[];
  personalized_copy: { headline: string; tagline: string; narrative: string };
  copy: Record<string, { headline: string; subtext: string }>;
}

export interface BlendPartner {
  user_id: string;
  username: string;
  display_name: string;
}

export interface BlendPayload {
  partner: BlendPartner;
  compatibility_score: number;
  shared_artists: {
    id: number;
    name: string;
    art_cache_key: string | null;
    user_plays: number;
    user_minutes: number;
    partner_plays: number;
    partner_minutes: number;
    first_listener: "you" | "partner";
  }[];
  shared_tracks: {
    id: number;
    title: string;
    album_name: string;
    art_cache_key: string | null;
    artist_name: string;
    user_plays: number;
    partner_plays: number;
    first_listener: "you" | "partner";
  }[];
  vibes: {
    you: { avg_energy: number; avg_valence: number; top_moods: string[] };
    partner: { avg_energy: number; avg_valence: number; top_moods: string[] };
  };
  hourly_overlap: { hour: number; you_pct: number; partner_pct: number }[];
}

export interface ApiKeyRecord {
  id: number;
  owner_user_id: string;
  name: string;
  key_prefix: string;
  scopes: string[];
  allowed_user_ids: string[];
  expires_at: string | null;
  revoked_at: string | null;
  last_used_at: string | null;
  created_at: string;
}

export interface ApiKeyCreated extends ApiKeyRecord {
  token: string;
}

export interface AuditLogEntry {
  id: number;
  key_id: number;
  target_user_id: string | null;
  transport: string;
  action: string;
  status_code: number;
  duration_ms: number;
  created_at: string;
}

export interface ScopingUser {
  user_id: string;
  username: string;
  display_name: string;
}

async function apiFetch<T>(path: string, init?: RequestInit): Promise<T> {
  const cleanPath = path.startsWith("/") ? path.slice(1) : path;
  const res = await fetch(cleanPath, {
    credentials: "include",
    ...init,
    headers: {
      ...(init?.body instanceof FormData ? {} : { "Content-Type": "application/json" }),
      ...(init?.headers || {}),
    },
  });
  if (!res.ok) {
    const text = await res.text();
    let msg = res.statusText;
    try {
      const parsed = JSON.parse(text);
      msg = parsed.detail || msg;
    } catch {
      if (text) msg = text;
    }
    throw new Error(msg);
  }
  return (await res.json()) as T;
}

export const api = {
  me: () => apiFetch<UserProfile>("/api/auth/me"),
  login: (username: string, password: string) =>
    apiFetch<UserProfile>("/api/auth/login", {
      method: "POST",
      body: JSON.stringify({ username, password }),
    }),
  logout: () => apiFetch<{ status: string }>("/api/auth/logout", { method: "POST" }),
  updatePreferences: (prefs: Partial<Pick<UserProfile, "timezone" | "min_play_sec" | "allow_shared_blend">>) =>
    apiFetch("/api/users/me/preferences", {
      method: "PATCH",
      body: JSON.stringify(prefs),
    }),
  overview: (q: string) => apiFetch<OverviewStats>(`/api/analytics/overview?${q}`),
  top: <T>(kind: "artists" | "albums" | "tracks", sort: "minutes" | "plays", q: string) =>
    apiFetch<{ items: T[] }>(`/api/analytics/top?kind=${kind}&sort=${sort}&limit=20&${q}`),
  artistDetail: (id: number) => apiFetch<ArtistDetail>(`/api/analytics/artist/${id}`),
  heatmap: (q: string) => apiFetch<{ matrix: number[][] }>(`/api/analytics/heatmap?${q}`),
  vibes: (q: string) => apiFetch<VibeData>(`/api/analytics/vibes?${q}`),
  devices: (q: string) => apiFetch<{ devices: DeviceStat[] }>(`/api/analytics/devices?${q}`),
  previewLastfm: (file: File) => {
    const fd = new FormData();
    fd.append("file", file);
    return apiFetch<LastfmPreview>("/api/imports/lastfm/preview", { method: "POST", body: fd });
  },
  commitLastfm: (file: File) => {
    const fd = new FormData();
    fd.append("file", file);
    return apiFetch<LastfmPreview>("/api/imports/lastfm/commit", { method: "POST", body: fd });
  },
  adminStatus: () => apiFetch<AdminStatus>("/api/admin/status"),
  adminSync: (full_backfill = false) =>
    apiFetch<Record<string, unknown>>("/api/admin/sync", {
      method: "POST",
      body: JSON.stringify({ full_backfill }),
    }),
  adminTagVibes: (payload?: {
    mode?: "untagged" | "upgrade_legacy" | "artist_ids";
    artist_ids?: number[];
    force_refresh_sources?: boolean;
    limit?: number;
  }) =>
    apiFetch<Record<string, unknown>>("/api/admin/vibes/tag", {
      method: "POST",
      body: JSON.stringify(payload ?? { mode: "untagged" }),
    }),
  adminCopy: () => apiFetch<{ templates: CopyTemplate[] }>("/api/admin/copy"),
  adminUpdateCopy: (key: string, headline: string, subtext: string) =>
    apiFetch<CopyTemplate>(`/api/admin/copy/${key}`, {
      method: "PUT",
      body: JSON.stringify({ headline, subtext }),
    }),
  listWrapped: () => apiFetch<{ snapshots: { period_key: string; generated_at: string }[] }>("/api/wrapped"),
  generateWrapped: (period_key: string, start?: string, end?: string) =>
    apiFetch<WrappedPayload>("/api/wrapped/generate", {
      method: "POST",
      body: JSON.stringify({ period_key, start, end }),
    }),
  getWrapped: (period_key: string) => apiFetch<WrappedPayload>(`/api/wrapped/${period_key}`),
  blendPartners: () => apiFetch<{ partners: BlendPartner[] }>("/api/blend/partners"),
  getBlend: (partnerId: string) => apiFetch<BlendPayload>(`/api/blend/${partnerId}`),
  listApiKeys: (all = false) =>
    apiFetch<{ keys: ApiKeyRecord[] }>(`/api/keys${all ? "?all=true" : ""}`),
  createApiKey: (payload: {
    name: string;
    scopes: string[];
    allowed_user_ids?: string[];
    expires_at?: string | null;
  }) =>
    apiFetch<ApiKeyCreated>("/api/keys", {
      method: "POST",
      body: JSON.stringify(payload),
    }),
  revokeApiKey: (keyId: number) =>
    apiFetch<ApiKeyRecord>(`/api/keys/${keyId}`, { method: "DELETE" }),
  getApiKeyLogs: (keyId: number, limit = 100) =>
    apiFetch<{ logs: AuditLogEntry[] }>(`/api/keys/${keyId}/logs?limit=${limit}`),
  listKeyUsers: () => apiFetch<{ users: ScopingUser[] }>("/api/keys/users"),
};
