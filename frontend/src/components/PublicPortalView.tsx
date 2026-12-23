import React, { useEffect, useRef, useState } from "react";
import {
  AlertCircle,
  Bot,
  Briefcase,
  ChevronDown,
  ChevronRight,
  Clock,
  Lock,
  Send,
  ShieldAlert,
  ShieldCheck,
  Sparkles,
  User,
} from "lucide-react";
import { api } from "../api";
import type { PublicChatResponse, PublicProfileInfo } from "../types";
import { FormattedAnswer } from "./FormattedAnswer";

interface PublicTurn {
  id: string;
  question: string;
  response: PublicChatResponse;
}

interface PublicPortalViewProps {
  shareToken: string;
  onExitToOwner: () => void;
}

const RECRUITER_PROMPTS = [
  "Give me an executive summary of this candidate's background.",
  "How many years of experience do they have and what were their key achievements?",
  "What are their strongest technical skills and architectures built?",
  "Summarize their education, certifications, and publications.",
];

export const PublicPortalView: React.FC<PublicPortalViewProps> = ({
  shareToken,
  onExitToOwner,
}) => {
  const [profile, setProfile] = useState<PublicProfileInfo | null>(null);
  const [loadError, setLoadError] = useState<string | null>(null);
  const [loadingProfile, setLoadingProfile] = useState(true);

  const [turns, setTurns] = useState<PublicTurn[]>([]);
  const [sessionId, setSessionId] = useState<string | null>(null);
  const [question, setQuestion] = useState("");
  const [sending, setSending] = useState(false);
  const [chatError, setChatError] = useState<string | null>(null);
  const [expandedCite, setExpandedCite] = useState<Record<string, boolean>>({});
  const bottomRef = useRef<HTMLDivElement>(null);

  useEffect(() => {
    setLoadingProfile(true);
    setLoadError(null);
    api
      .publicProfile(shareToken)
      .then((data) => setProfile(data))
      .catch((err) => setLoadError(err instanceof Error ? err.message : "Share link unavailable."))
      .finally(() => setLoadingProfile(false));
  }, [shareToken]);

  useEffect(() => {
    bottomRef.current?.scrollIntoView({ behavior: "smooth" });
  }, [turns, sending]);

  const ask = async (qOverride?: string) => {
    const q = (qOverride ?? question).trim();
    if (!q || sending || !profile) return;
    setSending(true);
    setChatError(null);
    setQuestion("");
    try {
      const resp = await api.publicChat(shareToken, {
        question: q,
        session_id: sessionId,
      });
      setSessionId(resp.session_id);
      setProfile((prev) =>
        prev ? { ...prev, queries_remaining: resp.queries_remaining } : prev
      );
      setTurns((prev) => [...prev, { id: `${Date.now()}`, question: q, response: resp }]);
    } catch (err) {
      setChatError(err instanceof Error ? err.message : "Unable to answer right now.");
    } finally {
      setSending(false);
    }
  };

  if (loadingProfile) {
    return (
      <div className="flex min-h-screen items-center justify-center bg-slate-950 p-6 text-slate-300">
        <div className="flex items-center gap-3 text-sm">
          <Sparkles className="h-5 w-5 animate-pulse text-indigo-400" />
          Loading verified candidate profile...
        </div>
      </div>
    );
  }

  if (loadError || !profile) {
    return (
      <div className="flex min-h-screen items-center justify-center bg-slate-950 p-6">
        <div className="w-full max-w-md rounded-2xl border border-slate-800 bg-slate-900/80 p-6 text-center shadow-2xl">
          <div className="mx-auto mb-3 flex h-12 w-12 items-center justify-center rounded-2xl bg-rose-500/15 text-rose-400 ring-1 ring-rose-500/30">
            <AlertCircle className="h-6 w-6" />
          </div>
          <h1 className="text-lg font-semibold text-slate-100">Share Link Unavailable</h1>
          <p className="mt-2 text-sm text-slate-400">
            {loadError || "This link may have expired, been revoked, or reached its query limit."}
          </p>
          <button
            onClick={onExitToOwner}
            className="mt-5 inline-flex items-center gap-1.5 rounded-lg border border-slate-700 bg-slate-800 px-4 py-2 text-xs font-medium text-slate-200 hover:bg-slate-700"
          >
            <Lock className="h-3.5 w-3.5" />
            Owner Console Sign-In
          </button>
        </div>
      </div>
    );
  }

  return (
    <div className="flex min-h-screen flex-col bg-slate-950 text-slate-100">
      {/* Clean Recruiter Top Bar */}
      <header className="border-b border-slate-800/80 bg-slate-900/70 backdrop-blur">
        <div className="mx-auto flex max-w-4xl flex-wrap items-center justify-between gap-3 px-4 py-3.5">
          <div className="flex items-center gap-2.5">
            <div className="flex h-9 w-9 items-center justify-center rounded-xl bg-indigo-600/20 text-indigo-400 ring-1 ring-indigo-500/40">
              <Bot className="h-5 w-5" />
            </div>
            <div>
              <p className="text-sm font-bold text-slate-100">ResumeAI Profile Search</p>
              <p className="text-[11px] text-slate-400">Shared via: {profile.label}</p>
            </div>
          </div>

          <div className="flex flex-wrap items-center gap-2 text-[11px]">
            <span className="inline-flex items-center gap-1 rounded-full bg-emerald-500/15 px-2.5 py-1 font-medium text-emerald-300 ring-1 ring-emerald-500/30">
              <ShieldCheck className="h-3.5 w-3.5" />
              Verified Grounded AI
            </span>
            <span className="rounded-full bg-slate-800 px-2.5 py-1 font-mono text-slate-300">
              {profile.queries_remaining}/{profile.max_queries} queries left
            </span>
            {profile.expires_at && (
              <span className="inline-flex items-center gap-1 rounded-full bg-slate-800 px-2.5 py-1 text-slate-400">
                <Clock className="h-3 w-3" />
                Expires {new Date(profile.expires_at).toLocaleDateString()}
              </span>
            )}
          </div>
        </div>
      </header>

      {/* Main Centered Content */}
      <main className="mx-auto flex w-full max-w-4xl flex-1 flex-col gap-4 px-4 py-6">
        {/* Candidate Tier-0 Summary Hero */}
        <section className="rounded-2xl border border-slate-800 bg-gradient-to-br from-slate-900/90 to-slate-900/40 p-5">
          <div className="flex flex-wrap items-start justify-between gap-3">
            <div>
              <h1 className="text-xl font-bold text-slate-100">{profile.candidate_name}</h1>
              <p className="mt-0.5 text-sm text-indigo-300">{profile.headline}</p>
            </div>
            {profile.years_experience_estimate !== null && (
              <span className="inline-flex items-center gap-1.5 rounded-lg border border-slate-700 bg-slate-950/70 px-3 py-1.5 text-xs font-medium text-slate-200">
                <Briefcase className="h-3.5 w-3.5 text-cyan-400" />
                ~{profile.years_experience_estimate}+ yrs experience
              </span>
            )}
          </div>

          {profile.top_skills.length > 0 && (
            <div className="mt-3.5 flex flex-wrap gap-1.5">
              {profile.top_skills.slice(0, 12).map((sk) => (
                <span
                  key={sk}
                  className="rounded-md border border-indigo-500/25 bg-indigo-500/10 px-2 py-0.5 text-[11px] text-indigo-200"
                >
                  {sk}
                </span>
              ))}
            </div>
          )}
        </section>

        {/* Conversation Area */}
        <section className="flex-1 space-y-4 rounded-2xl border border-slate-800 bg-slate-900/40 p-4">
          {turns.length === 0 && (
            <div className="py-6 text-center">
              <p className="text-sm font-medium text-slate-200">
                Ask any question about {profile.candidate_name}&apos;s resume
              </p>
              <p className="mt-1 text-xs text-slate-400">
                Every answer is grounded strictly in the candidate&apos;s resume, independently verified, and backed by exact source citations.
              </p>
              <div className="mt-5 grid grid-cols-1 gap-2 text-left sm:grid-cols-2">
                {RECRUITER_PROMPTS.map((prompt, i) => (
                  <button
                    key={i}
                    onClick={() => ask(prompt)}
                    className="rounded-xl border border-slate-800 bg-slate-900/80 p-3 text-xs text-slate-300 transition hover:border-indigo-500/40 hover:bg-slate-800/80"
                  >
                    {prompt}
                  </button>
                ))}
              </div>
            </div>
          )}

          {turns.map((turn) => {
            const r = turn.response;
            const showSources = !!expandedCite[turn.id];
            return (
              <div key={turn.id} className="space-y-3">
                <div className="flex items-start justify-end gap-2.5">
                  <div className="max-w-xl rounded-2xl rounded-tr-sm bg-indigo-600/90 px-4 py-2.5 text-sm text-white">
                    {turn.question}
                  </div>
                  <div className="flex h-8 w-8 shrink-0 items-center justify-center rounded-full bg-slate-800 text-slate-300">
                    <User className="h-4 w-4" />
                  </div>
                </div>

                <div className="flex items-start gap-2.5">
                  <div
                    className={`flex h-8 w-8 shrink-0 items-center justify-center rounded-full ${
                      r.guardrail_blocked
                        ? "bg-rose-500/20 text-rose-400"
                        : "bg-emerald-500/20 text-emerald-400"
                    }`}
                  >
                    {r.guardrail_blocked ? (
                      <ShieldAlert className="h-4 w-4" />
                    ) : (
                      <Bot className="h-4 w-4" />
                    )}
                  </div>

                  <div className="min-w-0 flex-1 space-y-2.5 rounded-2xl rounded-tl-sm border border-slate-800 bg-slate-950/80 p-4">
                    <div className="flex flex-wrap items-center gap-2 text-[11px]">
                      {r.guardrail_blocked ? (
                        <span className="inline-flex items-center gap-1 rounded-full bg-rose-500/15 px-2.5 py-0.5 font-medium text-rose-300">
                          <ShieldAlert className="h-3 w-3" />
                          Blocked by Safety Policy
                        </span>
                      ) : (
                        <span className="inline-flex items-center gap-1 rounded-full bg-emerald-500/15 px-2.5 py-0.5 font-medium text-emerald-300">
                          <ShieldCheck className="h-3 w-3" />
                          Verified Grounded ({Math.round(r.verification_score * 100)}%)
                        </span>
                      )}
                      <span className="font-mono text-slate-500">{r.latency_ms.toFixed(0)} ms</span>
                    </div>

                    <FormattedAnswer text={r.answer} />

                    {r.citations.length > 0 && (
                      <div className="border-t border-slate-800/70 pt-2">
                        <button
                          onClick={() =>
                            setExpandedCite((prev) => ({ ...prev, [turn.id]: !prev[turn.id] }))
                          }
                          className="inline-flex items-center gap-1 text-xs font-medium text-indigo-400 hover:text-indigo-300"
                        >
                          {showSources ? (
                            <ChevronDown className="h-3.5 w-3.5" />
                          ) : (
                            <ChevronRight className="h-3.5 w-3.5" />
                          )}
                          View {r.citations.length} Resume Source Citation(s)
                        </button>

                        {showSources && (
                          <div className="mt-2 space-y-2">
                            {r.citations.map((c, idx) => (
                              <div
                                key={c.chunk_id}
                                className="rounded-lg border border-slate-800 bg-slate-900/70 p-2.5 text-xs"
                              >
                                <div className="mb-1 flex items-center gap-2">
                                  <span className="rounded bg-indigo-500/20 px-1.5 py-0.5 text-[10px] font-semibold text-indigo-300">
                                    Source {idx + 1}
                                  </span>
                                  <span className="font-medium text-slate-200">{c.title}</span>
                                </div>
                                <p className="text-slate-400">{c.excerpt}...</p>
                              </div>
                            ))}
                          </div>
                        )}
                      </div>
                    )}
                  </div>
                </div>
              </div>
            );
          })}

          {sending && (
            <div className="flex items-center gap-2 text-xs text-slate-400">
              <Sparkles className="h-4 w-4 animate-spin text-indigo-400" />
              Searching verified resume sections...
            </div>
          )}
          <div ref={bottomRef} />
        </section>

        {chatError && (
          <div className="rounded-lg border border-rose-500/30 bg-rose-500/10 px-3 py-2 text-xs text-rose-300">
            {chatError}
          </div>
        )}

        {/* Search Input */}
        <form
          onSubmit={(e) => {
            e.preventDefault();
            ask();
          }}
          className="flex gap-2 rounded-2xl border border-slate-800 bg-slate-900/80 p-3"
        >
          <input
            type="text"
            value={question}
            onChange={(e) => setQuestion(e.target.value)}
            disabled={sending || profile.queries_remaining <= 0}
            placeholder={
              profile.queries_remaining > 0
                ? `Ask about ${profile.candidate_name}'s skills, projects, impact, or experience...`
                : "Query quota reached for this share link."
            }
            className="flex-1 rounded-xl border border-slate-700 bg-slate-950 px-4 py-2.5 text-sm text-slate-100 placeholder-slate-500 focus:border-indigo-500 focus:outline-none disabled:opacity-50"
          />
          <button
            type="submit"
            disabled={sending || !question.trim() || profile.queries_remaining <= 0}
            className="inline-flex items-center gap-1.5 rounded-xl bg-indigo-600 px-4 py-2.5 text-sm font-semibold text-white hover:bg-indigo-500 disabled:opacity-50"
          >
            <Send className="h-4 w-4" />
            Search
          </button>
        </form>
      </main>

      <footer className="border-t border-slate-900 py-3 text-center text-[11px] text-slate-500">
        Powered by ResumeAI Grounded RAG Harness · Rate-limited ({profile.rate_limit_per_minute} req/min/IP) ·{" "}
        <button onClick={onExitToOwner} className="text-slate-400 underline hover:text-slate-200">
          Owner Console
        </button>
      </footer>
    </div>
  );
};
