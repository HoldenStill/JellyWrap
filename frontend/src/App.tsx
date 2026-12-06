import { useEffect, useState } from "react";
import { BarChart3, Disc3, LogOut, Settings, Shield, Sparkles, Users } from "lucide-react";
import { api, UserProfile, WrappedPayload } from "./api";
import { WrappedDeck } from "./components/WrappedDeck";
import { AdminPage } from "./pages/AdminPage";
import { BlendPage } from "./pages/BlendPage";
import { DashboardPage } from "./pages/DashboardPage";
import { LoginPage } from "./pages/LoginPage";
import { SettingsPage } from "./pages/SettingsPage";
import { WrappedPage } from "./pages/WrappedPage";

type View = "dashboard" | "wrapped" | "blend" | "settings" | "admin";

export default function App() {
  const [user, setUser] = useState<UserProfile | null>(null);
  const [checking, setChecking] = useState(true);
  const [view, setView] = useState<View>("dashboard");
  const [autoWrapped, setAutoWrapped] = useState<WrappedPayload | null>(null);

  useEffect(() => {
    api
      .me()
      .then(setUser)
      .catch(() => setUser(null))
      .finally(() => setChecking(false));
  }, []);

  useEffect(() => {
    if (!user) return;
    const currentYear = String(new Date().getFullYear());
    const prevYear = String(Number(currentYear) - 1);
    const seenKey = `jellywrap_seen_wrapped_${user.user_id}_${currentYear}`;
    if (localStorage.getItem(seenKey)) return;

    let active = true;
    api
      .listWrapped()
      .then(async ({ snapshots }) => {
        if (!active || snapshots.length === 0) return;
        const match =
          snapshots.find((s) => s.period_key === currentYear) ??
          snapshots.find((s) => s.period_key === prevYear);
        if (!match) return;
        const payload = await api.getWrapped(match.period_key);
        if (active) setAutoWrapped(payload);
      })
      .catch(() => {});

    return () => {
      active = false;
    };
  }, [user]);

  if (checking) {
    return (
      <div className="min-h-[100dvh] flex flex-col items-center justify-center gap-3 bg-surface-950 text-zinc-400">
        <div className="w-10 h-10 rounded-xl bg-gradient-to-br from-violet-600 to-amber-500 flex items-center justify-center shadow-lg shadow-violet-950/50">
          <Disc3 className="w-5 h-5 text-white animate-spin" />
        </div>
        <span className="text-sm font-medium tracking-wide text-zinc-400">Loading JellyWrap</span>
      </div>
    );
  }

  if (!user) {
    return <LoginPage onLogin={setUser} />;
  }

  async function handleLogout() {
    await api.logout();
    setUser(null);
  }

  const navItems: { key: View; label: string; icon: React.ReactNode; show: boolean }[] = [
    { key: "dashboard", label: "Dashboard", icon: <BarChart3 className="w-4 h-4" />, show: true },
    { key: "wrapped", label: "Wrapped", icon: <Sparkles className="w-4 h-4" />, show: true },
    { key: "blend", label: "Blend", icon: <Users className="w-4 h-4" />, show: true },
    { key: "settings", label: "Settings", icon: <Settings className="w-4 h-4" />, show: true },
    { key: "admin", label: "Admin", icon: <Shield className="w-4 h-4" />, show: user.is_admin },
  ];

  const visibleNav = navItems.filter((n) => n.show);

  return (
    <div className="min-h-[100dvh] bg-surface-950 text-zinc-100 pb-[calc(5.25rem+env(safe-area-inset-bottom))] md:pb-10">
      <header className="sticky top-0 z-30 border-b border-white/[0.07] bg-surface-950/85 backdrop-blur-xl pt-[env(safe-area-inset-top)]">
        <div className="max-w-6xl mx-auto px-4 h-14 flex items-center justify-between gap-4">
          <button
            type="button"
            onClick={() => setView("dashboard")}
            className="flex items-center gap-2.5 pressable focus:outline-none focus-visible:ring-2 focus-visible:ring-violet-500 rounded-lg"
          >
            <div className="w-8 h-8 rounded-lg bg-gradient-to-br from-violet-600 via-fuchsia-600 to-amber-500 flex items-center justify-center shadow-md shadow-violet-950/60">
              <Disc3 className="w-4 h-4 text-white" />
            </div>
            <span className="font-display font-bold text-lg tracking-tight text-white">
              JellyWrap
            </span>
          </button>

          <nav className="hidden md:flex items-center gap-1 bg-surface-900/90 p-1 rounded-xl border border-white/[0.06]">
            {visibleNav.map((n) => {
              const active = view === n.key;
              return (
                <button
                  key={n.key}
                  onClick={() => setView(n.key)}
                  className={`pressable flex items-center gap-1.5 px-3 py-1.5 rounded-lg text-sm font-medium focus:outline-none focus-visible:ring-2 focus-visible:ring-violet-500 ${
                    active
                      ? n.key === "wrapped"
                        ? "bg-gradient-to-r from-violet-600 to-rose-500 text-white shadow-sm"
                        : "bg-surface-800 text-white"
                      : "text-zinc-400 hover:text-zinc-100"
                  }`}
                >
                  {n.icon}
                  {n.label}
                </button>
              );
            })}
          </nav>

          <div className="flex items-center gap-2.5 text-sm">
            <span className="text-xs font-medium text-zinc-400 hidden sm:inline px-2.5 py-1 rounded-full bg-surface-900 border border-white/[0.06]">
              {user.display_name}
            </span>
            <button
              onClick={handleLogout}
              className="pressable p-2 rounded-lg bg-surface-900 hover:bg-surface-800 border border-white/[0.08] text-zinc-400 hover:text-white focus:outline-none focus-visible:ring-2 focus-visible:ring-violet-500"
              title="Sign out"
              aria-label="Sign out"
            >
              <LogOut className="w-4 h-4" />
            </button>
          </div>
        </div>
      </header>

      <main className="max-w-6xl mx-auto px-4 py-5 md:py-7">
        {view === "dashboard" && <DashboardPage />}
        {view === "settings" && <SettingsPage user={user} onUserUpdated={setUser} />}
        {view === "admin" && user.is_admin && <AdminPage />}
        {view === "wrapped" && <WrappedPage />}
        {view === "blend" && <BlendPage />}
      </main>

      {/* Mobile Bottom Nav */}
      <nav
        aria-label="Primary navigation"
        className="md:hidden fixed bottom-0 inset-x-0 z-30 bg-surface-900/95 backdrop-blur-xl border-t border-white/[0.08] pb-[env(safe-area-inset-bottom)]"
      >
        <div className="flex justify-around items-center px-1 py-1.5">
          {visibleNav.map((n) => {
            const active = view === n.key;
            return (
              <button
                key={n.key}
                onClick={() => setView(n.key)}
                className={`pressable relative flex flex-col items-center justify-center gap-0.5 min-w-[56px] min-h-[44px] px-2 py-1 rounded-xl text-[11px] font-medium ${
                  active ? "text-white" : "text-zinc-400"
                }`}
              >
                {active && (
                  <span
                    className={`absolute inset-x-2 top-0.5 h-0.5 rounded-full ${
                      n.key === "wrapped"
                        ? "bg-gradient-to-r from-violet-400 to-amber-400"
                        : "bg-violet-400"
                    }`}
                  />
                )}
                <span className={active ? "text-violet-300" : ""}>{n.icon}</span>
                <span>{n.label}</span>
              </button>
            );
          })}
        </div>
      </nav>

      {autoWrapped && (
        <WrappedDeck
          data={autoWrapped}
          onClose={() => {
            const currentYear = String(new Date().getFullYear());
            localStorage.setItem(`jellywrap_seen_wrapped_${user.user_id}_${currentYear}`, "1");
            setAutoWrapped(null);
          }}
        />
      )}
    </div>
  );
}
