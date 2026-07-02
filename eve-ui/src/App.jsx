import { useState, useEffect } from "react";
import { Routes, Route, NavLink, Navigate } from "react-router-dom";
import {
  MessageCircle, ClipboardList, LineChart, Settings as SettingsIcon,
  Flower2, Menu, X,
} from "lucide-react";

import ChatPage        from "./pages/ChatPage.jsx";
import LogPage         from "./pages/LogPage.jsx";
import InsightsPage    from "./pages/InsightsPage.jsx";
import OnboardingPage  from "./pages/OnboardingPage.jsx";
import SettingsPage    from "./pages/SettingsPage.jsx";
import AuthSuccessPage from "./pages/AuthSuccessPage.jsx";
import { getProfile, isLoggedIn, getLoginUrl, logout } from "./lib/api.js";

const NAV_ITEMS = [
  { to: "/",         label: "Chat",      icon: MessageCircle },
  { to: "/log",      label: "Daily log", icon: ClipboardList },
  { to: "/insights", label: "Insights",  icon: LineChart     },
  { to: "/settings", label: "Settings",  icon: SettingsIcon  },
];

export default function App() {
  const [profile,     setProfile]     = useState(null);
  const [loading,     setLoading]     = useState(true);
  const [error,       setError]       = useState(null);
  const [sidebarOpen, setSidebarOpen] = useState(false);

  async function loadProfile() {
    if (!isLoggedIn()) {
      setLoading(false);
      return;
    }
    setLoading(true);
    setError(null);
    try {
      const p = await getProfile();
      setProfile(p);
    } catch (err) {
      // 404 = logged in but no profile yet → show onboarding, not error
      if (
        err.message.includes("404") ||
        err.message.includes("not found") ||
        err.message.includes("No profile")
      ) {
        setProfile(null);
      } else {
        setError(err.message);
      }
    } finally {
      setLoading(false);
    }
  }

  useEffect(() => {
    loadProfile();
  }, []);

  function handleLogout() {
    logout();
    setProfile(null);
    setLoading(false);
  }

  // ── Loading ────────────────────────────────────────────────────────────────
  if (loading) {
    return (
      <div style={styles.centerScreen}>
        <Flower2 size={28} color="var(--color-accent)" />
        <p style={{ color: "var(--color-text-secondary)", marginTop: 12 }}>
          Loading Eve…
        </p>
      </div>
    );
  }

  // ── Not logged in → show login screen ─────────────────────────────────────
  // But still render Routes so /auth/success works without being logged in
  if (!isLoggedIn()) {
    return (
      <Routes>
        <Route path="/auth/success" element={<AuthSuccessPage />} />
        <Route path="*"             element={<LoginScreen />} />
      </Routes>
    );
  }

  // ── Backend error ──────────────────────────────────────────────────────────
  if (error) {
    return (
      <div style={styles.centerScreen}>
        <div style={{ maxWidth: 420, textAlign: "center" }}>
          <p style={{ color: "var(--color-danger)", fontWeight: 500, marginBottom: 8 }}>
            Can't connect to Eve's backend
          </p>
          <p style={{ color: "var(--color-text-secondary)", fontSize: 14 }}>{error}</p>
          <p style={{ color: "var(--color-text-tertiary)", fontSize: 13, marginTop: 16 }}>
            Make sure <code>ollama serve</code> is running and{" "}
            <code>uvicorn server:app --reload --port 8000</code> is running.
          </p>
          <button style={styles.retryBtn} onClick={loadProfile}>Retry</button>
          <button style={{ ...styles.retryBtn, marginLeft: 8 }} onClick={handleLogout}>
            Log out
          </button>
        </div>
      </div>
    );
  }

  // ── Logged in but no profile yet → onboarding ─────────────────────────────
  if (!profile) {
    return (
      <Routes>
        <Route path="/auth/success" element={<AuthSuccessPage />} />
        <Route path="*"             element={<OnboardingPage onComplete={loadProfile} />} />
      </Routes>
    );
  }

  // ── Main app ───────────────────────────────────────────────────────────────
  return (
    <div className="app-shell">
      <button
        style={styles.mobileToggle}
        onClick={() => setSidebarOpen((s) => !s)}
        aria-label="Toggle menu"
      >
        {sidebarOpen ? <X size={20} /> : <Menu size={20} />}
      </button>

      <aside style={{ ...styles.sidebar, ...(sidebarOpen ? styles.sidebarOpen : {}) }}>
        <div style={styles.brand}>
          <Flower2 size={22} color="var(--color-accent)" />
          <span style={styles.brandText}>Eve</span>
        </div>

        <div style={styles.profileCard}>
          {profile.picture_url && (
            <img
              src={profile.picture_url}
              alt={profile.name}
              style={styles.avatar}
            />
          )}
          <p style={styles.profileName}>{profile.name}</p>
          <p style={styles.profileSubtype}>{profile.subtype_name}</p>
          <button style={styles.logoutBtn} onClick={handleLogout}>
            Log out
          </button>
        </div>

        <nav style={styles.nav}>
          {NAV_ITEMS.map(({ to, label, icon: Icon }) => (
            <NavLink
              key={to}
              to={to}
              onClick={() => setSidebarOpen(false)}
              style={({ isActive }) => ({
                ...styles.navItem,
                ...(isActive ? styles.navItemActive : {}),
              })}
              end={to === "/"}
            >
              <Icon size={18} />
              <span>{label}</span>
            </NavLink>
          ))}
        </nav>

        <p style={styles.footerNote}>
          Your data stays on your machine.<br />Nothing is shared.
        </p>
      </aside>

      <main style={styles.main}>
        <Routes>
          <Route path="/auth/success" element={<AuthSuccessPage />} />
          <Route path="/"             element={<ChatPage profile={profile} />} />
          <Route path="/log"          element={<LogPage />} />
          <Route path="/insights"     element={<InsightsPage />} />
          <Route
            path="/settings"
            element={<SettingsPage profile={profile} onProfileReset={loadProfile} />}
          />
          <Route path="*" element={<Navigate to="/" replace />} />
        </Routes>
      </main>
    </div>
  );
}

// ── Login screen ──────────────────────────────────────────────────────────────

function LoginScreen() {
  return (
    <div style={styles.centerScreen}>
      <div style={styles.loginCard}>
        <div style={styles.loginBrand}>
          <Flower2 size={36} color="var(--color-accent)" />
          <h1 style={styles.loginTitle}>Eve</h1>
        </div>
        <p style={styles.loginSubtitle}>
          Your personal PCOS research companion
        </p>
        <a href={getLoginUrl()} style={styles.googleBtn}>
          <GoogleIcon />
          <span>Continue with Google</span>
        </a>
        <p style={styles.loginNote}>
          Your data is stored locally on this machine.<br />
          Nothing is sent to external servers.
        </p>
      </div>
    </div>
  );
}

function GoogleIcon() {
  return (
    <svg width="18" height="18" viewBox="0 0 18 18" style={{ flexShrink: 0 }}>
      <path fill="#4285F4" d="M16.51 8H8.98v3h4.3c-.18 1-.74 1.48-1.6 2.04v2.01h2.6a7.8 7.8 0 0 0 2.38-5.88c0-.57-.05-.66-.15-1.18z"/>
      <path fill="#34A853" d="M8.98 17c2.16 0 3.97-.72 5.3-1.94l-2.6-2a4.8 4.8 0 0 1-7.18-2.54H1.83v2.07A8 8 0 0 0 8.98 17z"/>
      <path fill="#FBBC05" d="M4.5 10.52a4.8 4.8 0 0 1 0-3.04V5.41H1.83a8 8 0 0 0 0 7.18l2.67-2.07z"/>
      <path fill="#EA4335" d="M8.98 4.18c1.17 0 2.23.4 3.06 1.2l2.3-2.3A8 8 0 0 0 1.83 5.4L4.5 7.49a4.77 4.77 0 0 1 4.48-3.3z"/>
    </svg>
  );
}

// ── Styles ────────────────────────────────────────────────────────────────────

const styles = {
  centerScreen: {
    height:         "100vh",
    display:        "flex",
    flexDirection:  "column",
    alignItems:     "center",
    justifyContent: "center",
    background:     "var(--color-bg)",
  },
  loginCard: {
    background:   "var(--color-bg-elevated)",
    border:       "1px solid var(--color-border)",
    borderRadius: "var(--radius-lg)",
    padding:      "40px 36px",
    maxWidth:     380,
    width:        "100%",
    textAlign:    "center",
    boxShadow:    "var(--shadow-sm)",
  },
  loginBrand: {
    display:       "flex",
    flexDirection: "column",
    alignItems:    "center",
    gap:           8,
    marginBottom:  8,
  },
  loginTitle:    { fontSize: 28, fontWeight: 600, margin: 0, color: "var(--color-text-primary)" },
  loginSubtitle: { fontSize: 14, color: "var(--color-text-secondary)", marginBottom: 28, lineHeight: 1.5 },
  googleBtn: {
    display:        "flex",
    alignItems:     "center",
    justifyContent: "center",
    gap:            10,
    width:          "100%",
    padding:        "12px 20px",
    borderRadius:   "var(--radius-pill)",
    border:         "1px solid var(--color-border-strong)",
    background:     "var(--color-bg)",
    color:          "var(--color-text-primary)",
    fontSize:       14,
    fontWeight:     500,
    textDecoration: "none",
    cursor:         "pointer",
    boxSizing:      "border-box",
  },
  loginNote:    { fontSize: 11, color: "var(--color-text-tertiary)", marginTop: 20, lineHeight: 1.6 },
  retryBtn: {
    marginTop:    16,
    padding:      "8px 20px",
    borderRadius: "var(--radius-pill)",
    border:       "1px solid var(--color-border-strong)",
    background:   "var(--color-bg-elevated)",
    color:        "var(--color-text-primary)",
    fontSize:     14,
    cursor:       "pointer",
  },
  mobileToggle: {
    display:      "none",
    position:     "fixed",
    top:          16,
    left:         16,
    zIndex:       50,
    background:   "var(--color-bg-elevated)",
    border:       "1px solid var(--color-border)",
    borderRadius: "var(--radius-md)",
    padding:      8,
    boxShadow:    "var(--shadow-sm)",
  },
  sidebar: {
    width:         240,
    flexShrink:    0,
    background:    "var(--color-bg-subtle)",
    borderRight:   "1px solid var(--color-border)",
    display:       "flex",
    flexDirection: "column",
    padding:       "20px 16px",
  },
  sidebarOpen: {},
  brand:       { display: "flex", alignItems: "center", gap: 8, padding: "4px 8px 20px" },
  brandText:   { fontSize: 18, fontWeight: 500, color: "var(--color-text-primary)" },
  profileCard: {
    background:   "var(--color-bg-elevated)",
    border:       "1px solid var(--color-border)",
    borderRadius: "var(--radius-lg)",
    padding:      "12px 14px",
    marginBottom: 16,
  },
  avatar:         { width: 36, height: 36, borderRadius: "50%", marginBottom: 8, display: "block" },
  profileName:    { fontSize: 14, fontWeight: 500, margin: 0, color: "var(--color-text-primary)" },
  profileSubtype: { fontSize: 12, margin: "2px 0 0", color: "var(--color-text-secondary)" },
  logoutBtn: {
    marginTop:      8,
    fontSize:       11,
    color:          "var(--color-text-tertiary)",
    background:     "none",
    border:         "none",
    cursor:         "pointer",
    padding:        0,
    textDecoration: "underline",
  },
  nav:          { display: "flex", flexDirection: "column", gap: 2, flex: 1 },
  navItem: {
    display:        "flex",
    alignItems:     "center",
    gap:            10,
    padding:        "10px 12px",
    borderRadius:   "var(--radius-md)",
    color:          "var(--color-text-secondary)",
    textDecoration: "none",
    fontSize:       14,
    transition:     "background 0.15s, color 0.15s",
  },
  navItemActive: { background: "var(--color-accent-bg)", color: "var(--color-accent)", fontWeight: 500 },
  footerNote:    { fontSize: 11, color: "var(--color-text-tertiary)", lineHeight: 1.5, padding: "0 8px" },
  main:          { flex: 1, overflow: "hidden", display: "flex", flexDirection: "column" },
};