import React, { useEffect, useState } from "react";
import {
  Activity,
  Bot,
  ClipboardCheck,
  Cpu,
  FileText,
  KeyRound,
  LogOut,
  MessageSquare,
  Shield,
  Wand2,
} from "lucide-react";
import { api, getStoredToken, registerTokenProvider, setStoredToken } from "./api";
import type { Auth0Adapter } from "./components/Auth0Bridge";
import { AcceptanceView } from "./components/AcceptanceView";
import { ChatView } from "./components/ChatView";
import { JdResumeBuilderView } from "./components/JdResumeBuilderView";
import { ObservabilityView } from "./components/ObservabilityView";
import { PublicPortalView } from "./components/PublicPortalView";
import { ResumeStudioView } from "./components/ResumeStudioView";
import { SecuritySandboxView } from "./components/SecuritySandboxView";
import type { AuthConfigInfo, HealthInfo, ResumeSummary, UserInfo } from "./types";

type NavKey = "chat" | "resume" | "builder" | "observability" | "security" | "acceptance";

const NAV_ITEMS: Array<{
  key: NavKey;
  label: string;
  icon: React.FC<{ className?: string }>;
  ownerOnly?: boolean;
}> = [
  { key: "chat", label: "Profile RAG Chat", icon: MessageSquare },
  { key: "resume", label: "Resume & Context Studio", icon: FileText },
  { key: "builder", label: "JD Resume Builder", icon: Wand2, ownerOnly: true },
  { key: "observability", label: "Observability & Traces", icon: Activity },
  { key: "security", label: "Security & Sandbox", icon: Shield },
  { key: "acceptance", label: "Acceptance Checklist", icon: ClipboardCheck },
];

function readShareTokenFromUrl(): string | null {
  const params = new URLSearchParams(window.location.search);
  const q = params.get("share")?.trim();
  if (q) return q;
  const hashMatch = window.location.hash.match(/^#\/share\/([^/?#]+)/);
  return hashMatch ? decodeURIComponent(hashMatch[1]) : null;
}

interface AppProps {
  authConfig: AuthConfigInfo;
  auth0: Auth0Adapter | null;
}

export default function App({ authConfig, auth0 }: AppProps) {
  const [shareToken, setShareToken] = useState<string | null>(() => readShareTokenFromUrl());
  const [user, setUser] = useState<UserInfo | null>(null);
  const [authProviderTag, setAuthProviderTag] = useState<"auth0" | "local">("local");
  const [health, setHealth] = useState<HealthInfo | null>(null);
  const [resumes, setResumes] = useState<ResumeSummary[]>([]);
  const [activeNav, setActiveNav] = useState<NavKey>("chat");
  const [selectedTraceId, setSelectedTraceId] = useState<string | null>(null);

  // Login form state
  const [username, setUsername] = useState("owner");
  const [password, setPassword] = useState("resumeai-owner-pass");
  const [authError, setAuthError] = useState<string | null>(null);
  const [authLoading, setAuthLoading] = useState(true);

  const loadProtectedData = async () => {
    const me = await api.me();
    const resList = await api.listResumes();
    setUser(me);
    setResumes(resList);
  };

  useEffect(() => {
    const onPop = () => setShareToken(readShareTokenFromUrl());
    window.addEventListener("popstate", onPop);
    return () => window.removeEventListener("popstate", onPop);
  }, []);

  useEffect(() => {
    if (shareToken) {
      setAuthLoading(false);
      return;
    }
    api.health().then(setHealth).catch(() => {});

    // 1. Wait for Auth0 SDK redirect/session check if Auth0 is enabled
    if (auth0 && auth0.isLoading) {
      setAuthLoading(true);
      return;
    }

    // 2. If authenticated via Auth0 OIDC, register live RS256 token provider and hydrate profile
    if (auth0 && auth0.isAuthenticated) {
      setAuthLoading(true);
      setAuthError(null);
      registerTokenProvider(auth0.getAccessToken);
      loadProtectedData()
        .then(() => setAuthProviderTag("auth0"))
        .catch((err) => {
          setAuthError(
            err instanceof Error
              ? `Auth0 token verification failed: ${err.message}`
              : "Auth0 session verification failed."
          );
          registerTokenProvider(null);
          setUser(null);
        })
        .finally(() => setAuthLoading(false));
      return;
    }

    // 3. Fallback to local stored Bearer JWT ONLY when explicitly enabled
    registerTokenProvider(null);
    if (!authConfig.local_login_enabled) {
      setStoredToken(null);
      setUser(null);
      setAuthLoading(false);
      return;
    }
    if (getStoredToken()) {
      setAuthLoading(true);
      loadProtectedData()
        .then(() => setAuthProviderTag("local"))
        .catch(() => {
          setStoredToken(null);
          setUser(null);
        })
        .finally(() => setAuthLoading(false));
    } else {
      setAuthLoading(false);
    }
  }, [shareToken, auth0?.isLoading, auth0?.isAuthenticated, authConfig.local_login_enabled]);

  const handleLogin = async (e?: React.FormEvent, u = username, p = password) => {
    e?.preventDefault();
    setAuthError(null);
    setAuthLoading(true);
    try {
      registerTokenProvider(null);
      const res = await api.login(u, p);
      setStoredToken(res.access_token);
      setAuthProviderTag("local");
      setUser(res.user);
      const resList = await api.listResumes();
      setResumes(resList);
    } catch (err) {
      setAuthError(err instanceof Error ? err.message : "Authentication failed.");
    } finally {
      setAuthLoading(false);
    }
  };

  const handleLogout = () => {
    const wasAuth0 = authProviderTag === "auth0" && auth0?.isAuthenticated;
    registerTokenProvider(null);
    setStoredToken(null);
    setUser(null);
    setResumes([]);
    if (wasAuth0 && auth0) {
      auth0.logout();
    }
  };

  const activeResume = resumes.find((r) => r.is_active) ?? resumes[0] ?? null;

  if (shareToken) {
    return (
      <PublicPortalView
        shareToken={shareToken}
        onExitToOwner={() => {
          window.history.pushState({}, "", "/");
          setShareToken(null);
        }}
      />
    );
  }

  if (!user) {
    return (
      <div className="flex min-h-screen items-center justify-center bg-slate-950 p-4">
        <div className="w-full max-w-md rounded-2xl border border-slate-800 bg-slate-900/80 p-6 shadow-2xl">
          <div className="mb-6 text-center">
            <div className="mx-auto mb-3 flex h-12 w-12 items-center justify-center rounded-2xl bg-indigo-600/20 text-indigo-400 ring-1 ring-indigo-500/40">
              <Bot className="h-6 w-6" />
            </div>
            <h1 className="text-xl font-bold text-slate-100">ResumeAI Harness Console</h1>
            <p className="mt-1 text-xs text-slate-400">
              Auth0 OIDC (RS256 JWKS) & RBAC · Prompt, Context & Harness Engineering
            </p>
          </div>

          {/* Auth0 Universal Login CTA */}
          {authConfig.auth0_enabled && auth0 ? (
            <div className="mb-4">
              <button
                type="button"
                disabled={authLoading}
                onClick={() => auth0.loginWithRedirect()}
                className="flex w-full items-center justify-center gap-2 rounded-lg bg-gradient-to-r from-indigo-600 to-cyan-600 py-2.5 text-sm font-semibold text-white shadow hover:from-indigo-500 hover:to-cyan-500 disabled:opacity-50"
              >
                <Shield className="h-4 w-4" />
                {authLoading ? "Verifying Auth0 Session..." : "Continue with Auth0 (OIDC / SSO)"}
              </button>
              <p className="mt-1.5 text-center font-mono text-[10px] text-slate-500">
                Tenant: {authConfig.auth0_domain}
              </p>
            </div>
          ) : (
            <div className="mb-4 rounded-lg border border-slate-800 bg-slate-950/70 p-2.5 text-[11px] text-slate-400">
              <span className="font-semibold text-cyan-300">Auth0 Ready:</span> Set{" "}
              <code className="text-slate-300">AUTH0_DOMAIN</code>,{" "}
              <code className="text-slate-300">AUTH0_CLIENT_ID</code> &{" "}
              <code className="text-slate-300">AUTH0_AUDIENCE</code> in <code className="text-slate-300">.env</code> to enable Auth0 Universal Login.
            </div>
          )}

          {(authError || auth0?.error) && (
            <div className="mb-3 rounded-lg border border-rose-500/30 bg-rose-500/10 p-2.5 text-xs text-rose-300">
              {authError || auth0?.error?.message}
            </div>
          )}

          {authConfig.local_login_enabled && (
            <>
              {authConfig.auth0_enabled && (
                <div className="my-4 flex items-center gap-2 text-[11px] text-slate-500">
                  <div className="h-px flex-1 bg-slate-800" />
                  <span>or local development login</span>
                  <div className="h-px flex-1 bg-slate-800" />
                </div>
              )}

              <form onSubmit={handleLogin} className="space-y-3.5">
                <div>
                  <label className="mb-1 block text-xs font-medium text-slate-300">Username</label>
                  <input
                    type="text"
                    value={username}
                    onChange={(e) => setUsername(e.target.value)}
                    className="w-full rounded-lg border border-slate-700 bg-slate-950 px-3 py-2 text-sm text-slate-100 focus:border-indigo-500 focus:outline-none"
                  />
                </div>
                <div>
                  <label className="mb-1 block text-xs font-medium text-slate-300">Password</label>
                  <input
                    type="password"
                    value={password}
                    onChange={(e) => setPassword(e.target.value)}
                    className="w-full rounded-lg border border-slate-700 bg-slate-950 px-3 py-2 text-sm text-slate-100 focus:border-indigo-500 focus:outline-none"
                  />
                </div>

                <button
                  type="submit"
                  disabled={authLoading}
                  className="flex w-full items-center justify-center gap-2 rounded-lg bg-indigo-600 py-2.5 text-sm font-semibold text-white hover:bg-indigo-500 disabled:opacity-50"
                >
                  <KeyRound className="h-4 w-4" />
                  {authLoading ? "Authenticating..." : "Sign In"}
                </button>
              </form>

              <div className="mt-5 border-t border-slate-800 pt-4">
                <p className="mb-2 text-[11px] font-medium uppercase tracking-wider text-slate-500">
                  Quick Demo RBAC Accounts
                </p>
                <div className="grid grid-cols-2 gap-2">
                  <button
                    type="button"
                    onClick={() => {
                      setUsername("owner");
                      setPassword("resumeai-owner-pass");
                      handleLogin(undefined, "owner", "resumeai-owner-pass");
                    }}
                    className="rounded-lg border border-indigo-500/30 bg-indigo-500/10 p-2 text-left text-xs hover:bg-indigo-500/20"
                  >
                    <p className="font-semibold text-indigo-300">Owner Role</p>
                    <p className="text-[10px] text-slate-400">Upload, JD Builder, Sandbox</p>
                  </button>
                  <button
                    type="button"
                    onClick={() => {
                      setUsername("reviewer");
                      setPassword("resumeai-reviewer-pass");
                      handleLogin(undefined, "reviewer", "resumeai-reviewer-pass");
                    }}
                    className="rounded-lg border border-slate-700 bg-slate-800/70 p-2 text-left text-xs hover:bg-slate-800"
                  >
                    <p className="font-semibold text-slate-200">Reviewer Role</p>
                    <p className="text-[10px] text-slate-400">Read-only Q&A & Traces</p>
                  </button>
                </div>
              </div>
            </>
          )}
        </div>
      </div>
    );
  }

  return (
    <div className="flex h-screen overflow-hidden bg-slate-950 text-slate-100">
      {/* Sidebar */}
      <aside className="flex w-64 shrink-0 flex-col border-r border-slate-800/80 bg-slate-900/60">
        <div className="flex items-center gap-2.5 border-b border-slate-800/80 px-4 py-4">
          <div className="flex h-9 w-9 items-center justify-center rounded-xl bg-indigo-600/20 text-indigo-400 ring-1 ring-indigo-500/40">
            <Bot className="h-5 w-5" />
          </div>
          <div>
            <h1 className="text-sm font-bold tracking-tight text-slate-100">ResumeAI</h1>
            <p className="text-[11px] text-slate-400">RAG Agent Harness v1.0</p>
          </div>
        </div>

        <nav className="flex-1 space-y-1 p-3">
          {NAV_ITEMS.filter(
            (item) => !item.ownerOnly || user.role === "owner" || user.role === "admin"
          ).map((item) => {
            const Icon = item.icon;
            const active = activeNav === item.key;
            return (
              <button
                key={item.key}
                onClick={() => setActiveNav(item.key)}
                className={`flex w-full items-center gap-2.5 rounded-lg px-3 py-2.5 text-xs font-medium transition ${
                  active
                    ? "bg-indigo-600/20 text-indigo-300 ring-1 ring-indigo-500/40"
                    : "text-slate-400 hover:bg-slate-800/70 hover:text-slate-200"
                }`}
              >
                <Icon className="h-4 w-4" />
                {item.label}
              </button>
            );
          })}
        </nav>

        {/* System Telemetry Badges */}
        <div className="space-y-2 border-t border-slate-800/80 p-3 text-[11px]">
          <div className="rounded-lg border border-slate-800 bg-slate-950/70 p-2.5">
            <div className="flex items-center gap-1.5 font-medium text-slate-300">
              <Cpu className="h-3.5 w-3.5 text-cyan-400" />
              <span>
                {health ? `${health.llm.active_provider} / ${health.llm.active_model}` : "Connecting..."}
              </span>
            </div>
            <p className="mt-1 text-[10px] text-slate-500">
              Sandbox: {health?.sandbox.mode ?? "subprocess"} · Budget: {health?.context_budgets.max_context_tokens ?? 2400} tok
            </p>
          </div>

          <div className="flex items-center justify-between rounded-lg border border-slate-800 bg-slate-950/70 px-2.5 py-2">
            <div className="min-w-0 pr-1">
              <p className="truncate font-semibold text-slate-200">{user.username}</p>
              <p className="text-[10px] uppercase tracking-wider text-indigo-400">
                Role: {user.role} · {authProviderTag === "auth0" ? "Auth0 OIDC" : "Local JWT"}
              </p>
            </div>
            <button
              onClick={handleLogout}
              title="Sign Out"
              className="rounded-md p-1.5 text-slate-400 hover:bg-slate-800 hover:text-rose-400"
            >
              <LogOut className="h-4 w-4" />
            </button>
          </div>
        </div>
      </aside>

      {/* Main Content */}
      <main className="flex flex-1 flex-col overflow-hidden">
        <header className="flex items-center justify-between border-b border-slate-800/80 bg-slate-900/40 px-6 py-3">
          <div>
            <h2 className="text-sm font-semibold text-slate-100">
              {NAV_ITEMS.find((n) => n.key === activeNav)?.label}
            </h2>
            <p className="text-[11px] text-slate-400">
              Layered Prompt Engineering · Context Engineering · Harness Engineering
            </p>
          </div>
          <div className="flex items-center gap-2 text-[11px]">
            <span className="inline-flex items-center gap-1.5 rounded-full bg-emerald-500/10 px-2.5 py-1 text-emerald-300 ring-1 ring-emerald-500/30">
              <span className="h-1.5 w-1.5 rounded-full bg-emerald-400" />
              OTel Active
            </span>
            <span className="rounded-full bg-slate-800 px-2.5 py-1 text-slate-300">
              Langfuse: {health?.observability.langfuse.enabled ? "Connected" : "Local Mirror"}
            </span>
          </div>
        </header>

        <div className="flex-1 overflow-y-auto p-6">
          {activeNav === "chat" && (
            <ChatView
              activeResume={activeResume}
              onInspectTrace={(traceId) => {
                setSelectedTraceId(traceId);
                setActiveNav("observability");
              }}
            />
          )}
          {activeNav === "resume" && (
            <ResumeStudioView
              resumes={resumes}
              activeResume={activeResume}
              userRole={user.role}
              onResumesChanged={async () => {
                const updated = await api.listResumes();
                setResumes(updated);
              }}
            />
          )}
          {activeNav === "builder" && (user.role === "owner" || user.role === "admin") && (
            <JdResumeBuilderView
              resumes={resumes}
              activeResume={activeResume}
              onResumesChanged={async () => {
                const updated = await api.listResumes();
                setResumes(updated);
              }}
            />
          )}
          {activeNav === "observability" && (
            <ObservabilityView
              selectedTraceId={selectedTraceId}
              onSelectTraceId={setSelectedTraceId}
            />
          )}
          {activeNav === "security" && <SecuritySandboxView userRole={user.role} />}
          {activeNav === "acceptance" && <AcceptanceView />}
        </div>
      </main>
    </div>
  );
}
