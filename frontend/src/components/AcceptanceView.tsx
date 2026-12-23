import React, { useState } from "react";
import { CheckCircle2, ClipboardCheck, Play, ShieldAlert } from "lucide-react";
import { api } from "../api";
import type { AcceptanceSuiteResult } from "../types";

const STATIC_PILLARS = [
  {
    id: "work_verification",
    name: "Work Verification",
    question: "Can the system independently verify its output?",
    desc: "Tests claim grounding, inline citation validity, and numeric consistency against retrieved resume chunks.",
  },
  {
    id: "failure_recovery",
    name: "Failure Recovery",
    question: "Can the system recover and state-checkpoint after runtime/environment crashes?",
    desc: "Simulates a mid-run crash at llm_synthesis and resumes cleanly from SQLite checkpoints without repeating completed steps.",
  },
  {
    id: "security",
    name: "Security",
    question: "Are security constraints enforced at the environment level?",
    desc: "Probes direct & indirect prompt injection blocking, secret redaction, sandbox host-escape blocking, and SHA-256 audit chain integrity.",
  },
  {
    id: "reliability",
    name: "Reliability",
    question: "Is execution stable over long-running tasks?",
    desc: "Runs consecutive multi-turn profile queries verifying end-to-end persistence and OpenTelemetry tracing stability.",
  },
  {
    id: "cost_efficiency",
    name: "Cost Efficiency",
    question: "Is context managed effectively to bound cost and latency?",
    desc: "Confirms Progressive Disclosure Tier-1 token budgets and automated conversation history compaction.",
  },
];

export const AcceptanceView: React.FC = () => {
  const [result, setResult] = useState<AcceptanceSuiteResult | null>(null);
  const [running, setRunning] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const runSuite = async () => {
    setRunning(true);
    setError(null);
    try {
      const res = await api.runAcceptance();
      setResult(res);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to run acceptance suite.");
    } finally {
      setRunning(false);
    }
  };

  return (
    <div className="space-y-5">
      <div className="flex flex-wrap items-center justify-between gap-4 rounded-xl border border-slate-800 bg-slate-900/70 p-5">
        <div>
          <div className="flex items-center gap-2">
            <ClipboardCheck className="h-5 w-5 text-indigo-400" />
            <h2 className="text-base font-semibold text-slate-100">
              Acceptance Checklist for Autonomous AI Production Readiness
            </h2>
          </div>
          <p className="mt-1 text-xs text-slate-400">
            Executes live end-to-end backend probes verifying Work Verification, Failure Recovery, Environment Security, Reliability, and Cost Efficiency.
          </p>
        </div>
        <button
          onClick={runSuite}
          disabled={running}
          className="inline-flex items-center gap-2 rounded-lg bg-indigo-600 px-4 py-2 text-xs font-semibold text-white shadow hover:bg-indigo-500 disabled:opacity-50"
        >
          <Play className="h-3.5 w-3.5" />
          {running ? "Running Live Probes..." : "Run Live Verification Suite"}
        </button>
      </div>

      {error && (
        <div className="rounded-lg border border-rose-500/30 bg-rose-500/10 p-3 text-xs text-rose-300">
          {error}
        </div>
      )}

      {result && (
        <div
          className={`flex items-center justify-between rounded-xl border p-4 ${
            result.overall_passed
              ? "border-emerald-500/40 bg-emerald-500/10 text-emerald-200"
              : "border-rose-500/40 bg-rose-500/10 text-rose-200"
          }`}
        >
          <div className="flex items-center gap-2.5">
            {result.overall_passed ? (
              <CheckCircle2 className="h-6 w-6 text-emerald-400" />
            ) : (
              <ShieldAlert className="h-6 w-6 text-rose-400" />
            )}
            <div>
              <p className="text-sm font-semibold">
                {result.overall_passed
                  ? "ALL 5 PRODUCTION ACCEPTANCE CRITERIA PASSED"
                  : `${result.passed_count} / ${result.total_count} Acceptance Criteria Passed`}
              </p>
              <p className="text-xs opacity-80">Verified live at {new Date(result.ran_at).toLocaleString()}</p>
            </div>
          </div>
          <span className="font-mono text-2xl font-bold">
            {result.passed_count}/{result.total_count}
          </span>
        </div>
      )}

      <div className="grid grid-cols-1 gap-3.5">
        {STATIC_PILLARS.map((pillar, idx) => {
          const live = result?.criteria.find((c) => c.id === pillar.id);
          return (
            <div
              key={pillar.id}
              className={`rounded-xl border p-4 transition ${
                live
                  ? live.passed
                    ? "border-emerald-500/30 bg-slate-900/80"
                    : "border-rose-500/40 bg-rose-950/20"
                  : "border-slate-800 bg-slate-900/60"
              }`}
            >
              <div className="flex flex-wrap items-start justify-between gap-2">
                <div>
                  <div className="flex items-center gap-2">
                    <span className="rounded bg-slate-800 px-2 py-0.5 font-mono text-[11px] text-slate-400">
                      0{idx + 1}
                    </span>
                    <h3 className="text-sm font-semibold text-slate-100">{pillar.name}</h3>
                    {live && (
                      <span
                        className={`rounded-full px-2.5 py-0.5 text-[11px] font-semibold ${
                          live.passed
                            ? "bg-emerald-500/15 text-emerald-300"
                            : "bg-rose-500/15 text-rose-300"
                        }`}
                      >
                        {live.passed ? `PASS (${Math.round(live.score * 100)}%)` : "FAIL"}
                      </span>
                    )}
                  </div>
                  <p className="mt-1 text-xs font-medium text-indigo-300">{pillar.question}</p>
                  <p className="mt-0.5 text-xs text-slate-400">{pillar.desc}</p>
                </div>
                {live && (
                  <span className="font-mono text-xs text-slate-400">{live.latency_ms.toFixed(1)} ms</span>
                )}
              </div>

              {live && live.evidence.length > 0 && (
                <ul className="mt-3 space-y-1 border-t border-slate-800 pt-2.5 text-xs text-slate-300">
                  {live.evidence.map((ev, i) => (
                    <li key={i} className="flex items-start gap-2">
                      <CheckCircle2 className="mt-0.5 h-3.5 w-3.5 shrink-0 text-emerald-400" />
                      <span>{ev}</span>
                    </li>
                  ))}
                </ul>
              )}
            </div>
          );
        })}
      </div>
    </div>
  );
};
