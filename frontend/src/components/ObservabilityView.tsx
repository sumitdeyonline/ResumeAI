import React, { useEffect, useState } from "react";
import {
  Activity,
  AlertOctagon,
  Clock,
  Coins,
  Cpu,
  RefreshCw,
  ShieldCheck,
  Sparkles,
} from "lucide-react";
import {
  Area,
  AreaChart,
  Bar,
  BarChart,
  CartesianGrid,
  ResponsiveContainer,
  Tooltip,
  XAxis,
  YAxis,
} from "recharts";
import { api } from "../api";
import type { ObservabilitySummary, SpanItem, TraceRow } from "../types";

interface ObservabilityViewProps {
  selectedTraceId: string | null;
  onSelectTraceId: (id: string | null) => void;
}

export const ObservabilityView: React.FC<ObservabilityViewProps> = ({
  selectedTraceId,
  onSelectTraceId,
}) => {
  const [summary, setSummary] = useState<ObservabilitySummary | null>(null);
  const [traceDetail, setTraceDetail] = useState<{ trace: TraceRow | null; spans: SpanItem[] } | null>(null);
  const [loading, setLoading] = useState(false);

  const loadSummary = async () => {
    setLoading(true);
    try {
      const data = await api.observabilitySummary();
      setSummary(data);
      if (!selectedTraceId && data.recent_traces.length > 0) {
        onSelectTraceId(data.recent_traces[0].trace_id);
      }
    } finally {
      setLoading(false);
    }
  };

  useEffect(() => {
    loadSummary();
  }, []);

  useEffect(() => {
    if (selectedTraceId) {
      api.traceDetail(selectedTraceId).then(setTraceDetail).catch(() => setTraceDetail(null));
    }
  }, [selectedTraceId]);

  const kpis = summary?.kpis;
  const chartSeries = (summary?.recent_traces ?? [])
    .slice()
    .reverse()
    .map((t, idx) => ({
      name: `#${idx + 1}`,
      tokens: t.total_tokens,
      latency: t.total_latency_ms,
      evalPct: Math.round(t.eval_score * 100),
    }));

  const maxSpanEnd = Math.max(
    1,
    ...(traceDetail?.spans.map((s) => s.offset_ms + s.duration_ms) ?? [1])
  );

  return (
    <div className="space-y-5">
      {/* Header & Exporter Status */}
      <div className="flex flex-wrap items-center justify-between gap-3 rounded-xl border border-slate-800 bg-slate-900/70 p-4">
        <div>
          <h2 className="text-base font-semibold text-slate-100">
            Real-Time Observability — OpenTelemetry & Langfuse
          </h2>
          <div className="mt-1.5 flex flex-wrap gap-2 text-[11px]">
            <span className="rounded-full bg-emerald-500/15 px-2.5 py-0.5 text-emerald-300 ring-1 ring-emerald-500/30">
              OTel Service: {summary?.exporters.otel_service_name ?? "resumeai-rag-harness"}
            </span>
            <span className="rounded-full bg-cyan-500/15 px-2.5 py-0.5 text-cyan-300 ring-1 ring-cyan-500/30">
              SQLite Span Mirror: Active
            </span>
            <span className="rounded-full bg-slate-800 px-2.5 py-0.5 text-slate-300">
              OTLP Exporter: {summary?.exporters.otel_otlp_endpoint ?? "Local (set OTEL_EXPORTER_OTLP_ENDPOINT)"}
            </span>
            <span
              className={`rounded-full px-2.5 py-0.5 ${
                summary?.exporters.langfuse.enabled
                  ? "bg-indigo-500/20 text-indigo-300 ring-1 ring-indigo-500/30"
                  : "bg-slate-800 text-slate-400"
              }`}
            >
              Langfuse: {summary?.exporters.langfuse.enabled ? "Connected" : "Ready (set LANGFUSE_* keys in .env)"}
            </span>
          </div>
        </div>
        <button
          onClick={loadSummary}
          disabled={loading}
          className="inline-flex items-center gap-1.5 rounded-lg border border-slate-700 bg-slate-800 px-3 py-1.5 text-xs font-medium text-slate-200 hover:bg-slate-700"
        >
          <RefreshCw className={`h-3.5 w-3.5 ${loading ? "animate-spin" : ""}`} />
          Refresh Telemetry
        </button>
      </div>

      {/* KPI Grid */}
      <div className="grid grid-cols-2 gap-3 lg:grid-cols-6">
        <div className="rounded-xl border border-slate-800 bg-slate-900/70 p-3.5">
          <div className="flex items-center justify-between text-xs text-slate-400">
            <span>Total Tasks</span>
            <Activity className="h-4 w-4 text-indigo-400" />
          </div>
          <p className="mt-2 font-mono text-2xl font-bold text-slate-100">{kpis?.total_tasks ?? 0}</p>
        </div>

        <div className="rounded-xl border border-slate-800 bg-slate-900/70 p-3.5">
          <div className="flex items-center justify-between text-xs text-slate-400">
            <span>Total Tokens</span>
            <Cpu className="h-4 w-4 text-cyan-400" />
          </div>
          <p className="mt-2 font-mono text-2xl font-bold text-slate-100">
            {(kpis?.total_tokens ?? 0).toLocaleString()}
          </p>
          <p className="text-[11px] text-emerald-400">
            Saved: +{(kpis?.total_compacted_tokens_saved ?? 0).toLocaleString()}
          </p>
        </div>

        <div className="rounded-xl border border-slate-800 bg-slate-900/70 p-3.5">
          <div className="flex items-center justify-between text-xs text-slate-400">
            <span>Avg Latency</span>
            <Clock className="h-4 w-4 text-amber-400" />
          </div>
          <p className="mt-2 font-mono text-2xl font-bold text-slate-100">
            {(kpis?.avg_latency_ms ?? 0).toFixed(1)}
            <span className="ml-0.5 text-xs font-normal text-slate-400">ms</span>
          </p>
        </div>

        <div className="rounded-xl border border-slate-800 bg-slate-900/70 p-3.5">
          <div className="flex items-center justify-between text-xs text-slate-400">
            <span>Total Cost</span>
            <Coins className="h-4 w-4 text-emerald-400" />
          </div>
          <p className="mt-2 font-mono text-2xl font-bold text-slate-100">
            ${(kpis?.total_cost_usd ?? 0).toFixed(5)}
          </p>
        </div>

        <div className="rounded-xl border border-slate-800 bg-slate-900/70 p-3.5">
          <div className="flex items-center justify-between text-xs text-slate-400">
            <span>Avg Eval Score</span>
            <ShieldCheck className="h-4 w-4 text-emerald-400" />
          </div>
          <p className="mt-2 font-mono text-2xl font-bold text-emerald-400">
            {((kpis?.avg_eval_score ?? 0) * 100).toFixed(0)}%
          </p>
          <p className="text-[11px] text-slate-400">
            Pass rate: {((kpis?.verification_pass_rate ?? 1) * 100).toFixed(0)}%
          </p>
        </div>

        <div className="rounded-xl border border-slate-800 bg-slate-900/70 p-3.5">
          <div className="flex items-center justify-between text-xs text-slate-400">
            <span>Error Count</span>
            <AlertOctagon className="h-4 w-4 text-rose-400" />
          </div>
          <p className="mt-2 font-mono text-2xl font-bold text-rose-300">{kpis?.total_errors ?? 0}</p>
        </div>
      </div>

      {/* Charts */}
      <div className="grid grid-cols-1 gap-4 lg:grid-cols-2">
        <div className="rounded-xl border border-slate-800 bg-slate-900/70 p-4">
          <h3 className="mb-3 text-sm font-semibold text-slate-200">Avg Latency per Harness Step (ms)</h3>
          <div className="h-56">
            <ResponsiveContainer width="100%" height="100%">
              <BarChart data={summary?.step_latencies ?? []} layout="vertical" margin={{ left: 30, right: 16 }}>
                <CartesianGrid strokeDasharray="3 3" stroke="#1e293b" />
                <XAxis type="number" stroke="#94a3b8" fontSize={11} />
                <YAxis type="category" dataKey="step_name" stroke="#94a3b8" fontSize={10} width={130} />
                <Tooltip
                  contentStyle={{ backgroundColor: "#0f172a", border: "1px solid #334155", fontSize: 12 }}
                />
                <Bar dataKey="avg_ms" fill="#6366f1" radius={[0, 4, 4, 0]} name="Avg ms" />
              </BarChart>
            </ResponsiveContainer>
          </div>
        </div>

        <div className="rounded-xl border border-slate-800 bg-slate-900/70 p-4">
          <h3 className="mb-3 text-sm font-semibold text-slate-200">Token Consumption Across Recent Tasks</h3>
          <div className="h-56">
            <ResponsiveContainer width="100%" height="100%">
              <AreaChart data={chartSeries} margin={{ left: 0, right: 16 }}>
                <CartesianGrid strokeDasharray="3 3" stroke="#1e293b" />
                <XAxis dataKey="name" stroke="#94a3b8" fontSize={11} />
                <YAxis stroke="#94a3b8" fontSize={11} />
                <Tooltip
                  contentStyle={{ backgroundColor: "#0f172a", border: "1px solid #334155", fontSize: 12 }}
                />
                <Area
                  type="monotone"
                  dataKey="tokens"
                  stroke="#22d3ee"
                  fill="#06b6d4"
                  fillOpacity={0.2}
                  name="Total Tokens"
                />
              </AreaChart>
            </ResponsiveContainer>
          </div>
        </div>
      </div>

      {/* Trace List + OpenTelemetry Span Waterfall */}
      <div className="grid grid-cols-1 gap-4 lg:grid-cols-12">
        <div className="rounded-xl border border-slate-800 bg-slate-900/70 p-4 lg:col-span-5">
          <h3 className="mb-3 text-sm font-semibold text-slate-200">Recent Execution Traces</h3>
          <div className="max-h-80 space-y-2 overflow-y-auto">
            {(summary?.recent_traces ?? []).length === 0 && (
              <p className="text-xs text-slate-500">Ask a question in Profile Chat or run Acceptance Checks to generate traces.</p>
            )}
            {(summary?.recent_traces ?? []).map((t) => (
              <button
                key={t.trace_id}
                onClick={() => onSelectTraceId(t.trace_id)}
                className={`w-full rounded-lg border p-2.5 text-left text-xs transition ${
                  selectedTraceId === t.trace_id
                    ? "border-indigo-500/60 bg-indigo-500/10"
                    : "border-slate-800 bg-slate-950/60 hover:bg-slate-800/60"
                }`}
              >
                <div className="flex items-center justify-between">
                  <span className="font-mono font-semibold text-slate-200">{t.run_id}</span>
                  <span
                    className={`rounded-full px-2 py-0.5 text-[10px] font-medium ${
                      t.status === "completed"
                        ? "bg-emerald-500/15 text-emerald-300"
                        : t.status === "blocked"
                        ? "bg-rose-500/15 text-rose-300"
                        : "bg-amber-500/15 text-amber-300"
                    }`}
                  >
                    {t.status}
                  </span>
                </div>
                <div className="mt-1 flex flex-wrap items-center gap-2 font-mono text-[11px] text-slate-400">
                  <span>{t.total_tokens} tok</span>
                  <span>·</span>
                  <span>{t.total_latency_ms.toFixed(1)} ms</span>
                  <span>·</span>
                  <span>eval {(t.eval_score * 100).toFixed(0)}%</span>
                  <span>·</span>
                  <span>${t.total_cost_usd.toFixed(5)}</span>
                </div>
              </button>
            ))}
          </div>
        </div>

        <div className="rounded-xl border border-slate-800 bg-slate-900/70 p-4 lg:col-span-7">
          <div className="mb-3 flex items-center justify-between">
            <h3 className="flex items-center gap-1.5 text-sm font-semibold text-slate-200">
              <Sparkles className="h-4 w-4 text-indigo-400" />
              OpenTelemetry Span Waterfall
            </h3>
            {selectedTraceId && (
              <span className="font-mono text-[11px] text-slate-400">trace: {selectedTraceId.slice(0, 16)}...</span>
            )}
          </div>

          {!traceDetail || traceDetail.spans.length === 0 ? (
            <p className="text-xs text-slate-500">Select a trace on the left to inspect its OpenTelemetry spans.</p>
          ) : (
            <div className="space-y-2">
              {traceDetail.spans.map((sp) => {
                const leftPct = Math.min(95, (sp.offset_ms / maxSpanEnd) * 100);
                const widthPct = Math.max(2, Math.min(100 - leftPct, (sp.duration_ms / maxSpanEnd) * 100));
                const isRoot = !sp.parent_span_id;
                return (
                  <div key={sp.span_id} className="rounded-lg border border-slate-800/80 bg-slate-950/70 p-2.5">
                    <div className="mb-1.5 flex items-center justify-between text-xs">
                      <span className={`font-mono ${isRoot ? "font-bold text-indigo-300" : "pl-3 text-slate-200"}`}>
                        {sp.name}
                      </span>
                      <span className="font-mono text-[11px] text-slate-400">{sp.duration_ms.toFixed(2)} ms</span>
                    </div>
                    <div className="relative h-2 w-full overflow-hidden rounded bg-slate-800">
                      <div
                        className={`absolute top-0 h-full rounded ${
                          sp.status === "ERROR"
                            ? "bg-rose-500"
                            : isRoot
                            ? "bg-indigo-500"
                            : "bg-cyan-500"
                        }`}
                        style={{ left: `${leftPct}%`, width: `${widthPct}%` }}
                      />
                    </div>
                    {Object.keys(sp.attributes).length > 0 && (
                      <div className="mt-1.5 flex flex-wrap gap-1.5">
                        {Object.entries(sp.attributes)
                          .slice(0, 6)
                          .map(([k, v]) => (
                            <span
                              key={k}
                              className="rounded bg-slate-900 px-1.5 py-0.5 font-mono text-[10px] text-slate-400"
                            >
                              {k}={String(v)}
                            </span>
                          ))}
                      </div>
                    )}
                  </div>
                );
              })}
            </div>
          )}
        </div>
      </div>
    </div>
  );
};
