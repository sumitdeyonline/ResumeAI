import React, { useEffect, useRef, useState } from "react";
import {
  Ban,
  Check,
  CheckCircle2,
  Code2,
  Copy,
  ExternalLink,
  FileText,
  Layers,
  Link2,
  Plus,
  ShieldAlert,
  ShieldCheck,
  Sparkles,
  Trash2,
  Upload,
} from "lucide-react";
import { api } from "../api";
import type { PromptTemplateInfo, ResumeChunk, ResumeSummary, Role, ShareLinkInfo } from "../types";

interface ResumeStudioViewProps {
  resumes: ResumeSummary[];
  activeResume: ResumeSummary | null;
  userRole: Role;
  onResumesChanged: () => Promise<void>;
}

export const ResumeStudioView: React.FC<ResumeStudioViewProps> = ({
  resumes,
  activeResume,
  userRole,
  onResumesChanged,
}) => {
  const [chunks, setChunks] = useState<ResumeChunk[]>([]);
  const [prompts, setPrompts] = useState<PromptTemplateInfo[]>([]);
  const [shareLinks, setShareLinks] = useState<ShareLinkInfo[]>([]);
  const [shareLabel, setShareLabel] = useState("External Recruiter Link");
  const [shareDays, setShareDays] = useState(14);
  const [shareMaxQueries, setShareMaxQueries] = useState(100);
  const [shareRateLimit, setShareRateLimit] = useState(15);
  const [creatingLink, setCreatingLink] = useState(false);
  const [copiedId, setCopiedId] = useState<string | null>(null);
  const [deletingId, setDeletingId] = useState<string | null>(null);
  const [yearsDraft, setYearsDraft] = useState<string>("");
  const [savingMeta, setSavingMeta] = useState(false);
  const [uploading, setUploading] = useState(false);
  const [message, setMessage] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [tab, setTab] = useState<"manifest" | "chunks" | "prompts">("manifest");
  const fileRef = useRef<HTMLInputElement>(null);

  const canWrite = userRole === "owner" || userRole === "admin";

  const loadShareLinks = async () => {
    if (!canWrite) return;
    try {
      const links = await api.listShareLinks();
      setShareLinks(links);
    } catch {
      // ignore
    }
  };

  useEffect(() => {
    api.prompts().then(setPrompts).catch(() => {});
    loadShareLinks();
  }, [canWrite]);

  useEffect(() => {
    if (activeResume) {
      api.resumeChunks(activeResume.id).then(setChunks).catch(() => {});
      setYearsDraft(
        activeResume.manifest.years_experience_estimate !== null
          ? String(activeResume.manifest.years_experience_estimate)
          : ""
      );
    } else {
      setChunks([]);
      setYearsDraft("");
    }
  }, [activeResume?.id, activeResume?.manifest.years_experience_estimate]);

  const handleFileUpload = async (file: File) => {
    setUploading(true);
    setError(null);
    setMessage(null);
    try {
      const uploaded = await api.uploadResume(file);
      await onResumesChanged();
      const injCount = uploaded.guardrail_report.findings.length;
      setMessage(
        injCount > 0
          ? `Indexed '${uploaded.filename}' (${uploaded.manifest.total_chunks} chunks). Security Guardrail neutralized ${injCount} indirect prompt injection directive(s)!`
          : `Indexed '${uploaded.filename}' (${uploaded.manifest.total_chunks} chunks, ${uploaded.token_count} tokens). Passed Document Guardrail cleanly.`
      );
    } catch (err) {
      setError(err instanceof Error ? err.message : "Upload failed.");
    } finally {
      setUploading(false);
    }
  };

  const handleLoadSample = async () => {
    setUploading(true);
    setError(null);
    setMessage(null);
    try {
      await api.loadSampleResume();
      await onResumesChanged();
      setMessage("Loaded fresh sample Principal AI Engineer resume.");
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to load sample resume.");
    } finally {
      setUploading(false);
    }
  };

  const handleActivate = async (id: string) => {
    try {
      await api.activateResume(id);
      await onResumesChanged();
    } catch (err) {
      setError(err instanceof Error ? err.message : "Could not activate resume.");
    }
  };

  const handleDeleteResume = async (resume: ResumeSummary) => {
    setDeletingId(resume.id);
    setError(null);
    setMessage(null);
    try {
      await api.deleteResume(resume.id);
      await onResumesChanged();
      await loadShareLinks();
      setMessage(`Deleted resume '${resume.candidate_name}' (${resume.filename}).`);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Could not delete resume.");
    } finally {
      setDeletingId(null);
    }
  };

  const buildShareUrl = (token: string) => `${window.location.origin}/?share=${encodeURIComponent(token)}`;

  const handleCreateShareLink = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!shareLabel.trim() || creatingLink) return;
    setCreatingLink(true);
    setError(null);
    try {
      await api.createShareLink({
        resume_id: activeResume?.id ?? null,
        label: shareLabel.trim(),
        expires_in_days: shareDays,
        max_queries: shareMaxQueries,
        rate_limit_per_minute: shareRateLimit,
      });
      await loadShareLinks();
      setMessage("Created scoped external recruiter share link.");
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to create share link.");
    } finally {
      setCreatingLink(false);
    }
  };

  const handleRevokeLink = async (linkId: string) => {
    setError(null);
    try {
      await api.revokeShareLink(linkId);
      await loadShareLinks();
      setMessage("Revoked share link — external access is immediately blocked.");
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to revoke share link.");
    }
  };

  const handleSaveYears = async () => {
    if (!activeResume || !yearsDraft.trim()) return;
    const val = Number(yearsDraft);
    if (Number.isNaN(val) || val < 0 || val > 70) {
      setError("Enter a valid number of years (0–70).");
      return;
    }
    setSavingMeta(true);
    setError(null);
    try {
      await api.updateResumeMetadata(activeResume.id, { years_experience_estimate: val });
      await onResumesChanged();
      setMessage(`Updated displayed experience to ~${val}+ yrs (immediately live on external share links).`);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to update experience.");
    } finally {
      setSavingMeta(false);
    }
  };

  const handleRecalculateYears = async () => {
    if (!activeResume) return;
    setSavingMeta(true);
    setError(null);
    try {
      const updated = await api.recalculateResume(activeResume.id);
      await onResumesChanged();
      setMessage(
        `Recalculated career span from resume dates: ~${updated.manifest.years_experience_estimate ?? "N/A"}+ yrs.`
      );
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to recalculate experience.");
    } finally {
      setSavingMeta(false);
    }
  };

  const handleCopyUrl = async (link: ShareLinkInfo) => {
    try {
      await navigator.clipboard.writeText(buildShareUrl(link.token));
      setCopiedId(link.id);
      setTimeout(() => setCopiedId(null), 2000);
    } catch {
      // ignore clipboard errors
    }
  };

  return (
    <div className="space-y-5">
      {/* Upload + Resume Picker */}
      <div className="grid grid-cols-1 gap-4 lg:grid-cols-3">
        <div className="rounded-xl border border-slate-800 bg-slate-900/70 p-4 lg:col-span-2">
          <div className="mb-3 flex items-center justify-between">
            <div>
              <h3 className="text-sm font-semibold text-slate-100">Upload Your Resume (PDF, DOCX, TXT, MD)</h3>
              <p className="text-xs text-slate-400">
                Every document passes through the Indirect Prompt Injection Scanner before chunking & embedding.
              </p>
            </div>
            {canWrite && (
              <button
                onClick={handleLoadSample}
                disabled={uploading}
                className="inline-flex items-center gap-1.5 rounded-lg border border-slate-700 bg-slate-800 px-3 py-1.5 text-xs font-medium text-slate-200 hover:bg-slate-700"
              >
                <Sparkles className="h-3.5 w-3.5 text-indigo-400" />
                Load Sample
              </button>
            )}
          </div>

          <input
            ref={fileRef}
            type="file"
            accept=".pdf,.docx,.txt,.md"
            className="hidden"
            onChange={(e) => {
              const f = e.target.files?.[0];
              if (f) handleFileUpload(f);
              e.target.value = "";
            }}
          />

          <button
            type="button"
            disabled={!canWrite || uploading}
            onClick={() => fileRef.current?.click()}
            className="flex w-full flex-col items-center justify-center rounded-xl border-2 border-dashed border-slate-700 bg-slate-950/60 p-6 text-center transition hover:border-indigo-500/60 hover:bg-slate-900/80 disabled:cursor-not-allowed disabled:opacity-50"
          >
            <Upload className="mb-2 h-6 w-6 text-indigo-400" />
            <p className="text-sm font-medium text-slate-200">
              {uploading
                ? "Scanning for indirect prompt injections & indexing chunks..."
                : canWrite
                ? "Click to upload resume file"
                : "Sign in as 'owner' role to upload new resumes (RBAC enforced)"}
            </p>
            <p className="mt-1 text-xs text-slate-500">Max 5 MB · Supports PDF, DOCX, Markdown, Plain Text</p>
          </button>

          {message && (
            <div className="mt-3 rounded-lg border border-emerald-500/30 bg-emerald-500/10 p-2.5 text-xs text-emerald-300">
              {message}
            </div>
          )}
          {error && (
            <div className="mt-3 rounded-lg border border-rose-500/30 bg-rose-500/10 p-2.5 text-xs text-rose-300">
              {error}
            </div>
          )}
        </div>

        {/* Indexed Resumes List */}
        <div className="rounded-xl border border-slate-800 bg-slate-900/70 p-4">
          <h3 className="mb-3 text-sm font-semibold text-slate-100">Indexed Resumes ({resumes.length})</h3>
          <div className="max-h-52 space-y-2 overflow-y-auto">
            {resumes.length === 0 && (
              <p className="rounded-lg border border-dashed border-slate-800 p-4 text-center text-xs text-slate-500">
                No resumes indexed yet. Upload your PDF, DOCX, TXT, or MD resume on the left.
              </p>
            )}
            {resumes.map((r) => (
              <div
                key={r.id}
                className={`flex items-center justify-between gap-2 rounded-lg border p-2.5 text-xs ${
                  r.is_active
                    ? "border-indigo-500/50 bg-indigo-500/10"
                    : "border-slate-800 bg-slate-950/50"
                }`}
              >
                <div className="min-w-0 flex-1">
                  <p className="truncate font-semibold text-slate-100">{r.candidate_name}</p>
                  <p className="truncate text-[11px] text-slate-400">
                    {r.filename} · {r.token_count} tok
                  </p>
                </div>
                <div className="flex shrink-0 items-center gap-1.5">
                  {r.is_active ? (
                    <span className="inline-flex items-center gap-1 rounded-full bg-indigo-500/20 px-2 py-0.5 text-[10px] font-semibold text-indigo-300">
                      <CheckCircle2 className="h-3 w-3" /> Active
                    </span>
                  ) : (
                    canWrite && (
                      <button
                        onClick={() => handleActivate(r.id)}
                        className="rounded bg-slate-800 px-2 py-1 text-[11px] text-slate-300 hover:bg-slate-700"
                      >
                        Activate
                      </button>
                    )
                  )}
                  {canWrite && (
                    <button
                      type="button"
                      onClick={() => handleDeleteResume(r)}
                      disabled={deletingId === r.id}
                      title={`Delete ${r.candidate_name}`}
                      className="rounded p-1 text-slate-400 hover:bg-rose-500/15 hover:text-rose-400 disabled:opacity-50"
                    >
                      <Trash2 className="h-3.5 w-3.5" />
                    </button>
                  )}
                </div>
              </div>
            ))}
          </div>
        </div>
      </div>

      {/* External Recruiter Share Links (Owner Only) */}
      {canWrite && (
        <div className="rounded-xl border border-slate-800 bg-slate-900/70 p-4">
          <div className="mb-3 flex flex-wrap items-center justify-between gap-2">
            <div className="flex items-center gap-2">
              <Link2 className="h-4 w-4 text-cyan-400" />
              <div>
                <h3 className="text-sm font-semibold text-slate-100">
                  External Recruiter Share Links (Zero-Login Portal)
                </h3>
                <p className="text-xs text-slate-400">
                  Generate revocable, rate-limited links scoped strictly to{" "}
                  <strong className="text-slate-200">{activeResume?.candidate_name ?? "active resume"}</strong>. External visitors search without signing in and cannot access internal tools.
                </p>
              </div>
            </div>
          </div>

          <form onSubmit={handleCreateShareLink} className="grid grid-cols-1 gap-2.5 md:grid-cols-12">
            <div className="md:col-span-5">
              <label className="mb-1 block text-[11px] text-slate-400">Recruiter / Company Label</label>
              <input
                type="text"
                value={shareLabel}
                onChange={(e) => setShareLabel(e.target.value)}
                placeholder="e.g. Google Hiring Manager"
                className="w-full rounded-lg border border-slate-700 bg-slate-950 px-3 py-1.5 text-xs text-slate-100 focus:border-cyan-500 focus:outline-none"
              />
            </div>
            <div className="md:col-span-2">
              <label className="mb-1 block text-[11px] text-slate-400">Expires (days)</label>
              <input
                type="number"
                min={1}
                max={365}
                value={shareDays}
                onChange={(e) => setShareDays(Number(e.target.value) || 14)}
                className="w-full rounded-lg border border-slate-700 bg-slate-950 px-2.5 py-1.5 font-mono text-xs text-slate-100 focus:border-cyan-500 focus:outline-none"
              />
            </div>
            <div className="md:col-span-2">
              <label className="mb-1 block text-[11px] text-slate-400">Max Queries</label>
              <input
                type="number"
                min={1}
                max={5000}
                value={shareMaxQueries}
                onChange={(e) => setShareMaxQueries(Number(e.target.value) || 100)}
                className="w-full rounded-lg border border-slate-700 bg-slate-950 px-2.5 py-1.5 font-mono text-xs text-slate-100 focus:border-cyan-500 focus:outline-none"
              />
            </div>
            <div className="md:col-span-1">
              <label className="mb-1 block text-[11px] text-slate-400">Req/m</label>
              <input
                type="number"
                min={1}
                max={60}
                value={shareRateLimit}
                onChange={(e) => setShareRateLimit(Number(e.target.value) || 15)}
                className="w-full rounded-lg border border-slate-700 bg-slate-950 px-2 py-1.5 font-mono text-xs text-slate-100 focus:border-cyan-500 focus:outline-none"
              />
            </div>
            <div className="flex items-end md:col-span-2">
              <button
                type="submit"
                disabled={creatingLink || !shareLabel.trim()}
                className="inline-flex w-full items-center justify-center gap-1.5 rounded-lg bg-cyan-600 px-3 py-1.5 text-xs font-semibold text-white hover:bg-cyan-500 disabled:opacity-50"
              >
                <Plus className="h-3.5 w-3.5" />
                {creatingLink ? "Creating..." : "Create Link"}
              </button>
            </div>
          </form>

          {shareLinks.length > 0 && (
            <div className="mt-4 space-y-2">
              {shareLinks.map((lnk) => {
                const url = buildShareUrl(lnk.token);
                return (
                  <div
                    key={lnk.id}
                    className={`flex flex-wrap items-center justify-between gap-2 rounded-lg border p-3 text-xs ${
                      lnk.is_active
                        ? "border-slate-800 bg-slate-950/70"
                        : "border-rose-500/20 bg-rose-950/10 opacity-75"
                    }`}
                  >
                    <div className="min-w-0 flex-1">
                      <div className="flex flex-wrap items-center gap-2">
                        <span className="font-semibold text-slate-100">{lnk.label}</span>
                        <span
                          className={`rounded-full px-2 py-0.5 text-[10px] font-semibold ${
                            lnk.is_active
                              ? "bg-emerald-500/15 text-emerald-300"
                              : "bg-rose-500/15 text-rose-300"
                          }`}
                        >
                          {lnk.is_revoked ? "Revoked" : lnk.is_active ? "Active" : "Expired / Quota Full"}
                        </span>
                        <span className="font-mono text-[11px] text-slate-400">
                          {lnk.query_count}/{lnk.max_queries} queries · {lnk.rate_limit_per_minute} req/min/IP
                        </span>
                      </div>
                      <p className="mt-1 truncate font-mono text-[11px] text-cyan-300/80">{url}</p>
                    </div>

                    <div className="flex items-center gap-1.5">
                      <button
                        type="button"
                        onClick={() => handleCopyUrl(lnk)}
                        className="inline-flex items-center gap-1 rounded-md border border-slate-700 bg-slate-800 px-2.5 py-1 text-[11px] text-slate-200 hover:bg-slate-700"
                      >
                        {copiedId === lnk.id ? (
                          <>
                            <Check className="h-3 w-3 text-emerald-400" /> Copied
                          </>
                        ) : (
                          <>
                            <Copy className="h-3 w-3" /> Copy URL
                          </>
                        )}
                      </button>
                      {lnk.is_active && (
                        <>
                          <a
                            href={url}
                            target="_blank"
                            rel="noreferrer"
                            className="inline-flex items-center gap-1 rounded-md border border-indigo-500/40 bg-indigo-500/15 px-2.5 py-1 text-[11px] text-indigo-300 hover:bg-indigo-500/25"
                          >
                            <ExternalLink className="h-3 w-3" /> Open Portal
                          </a>
                          <button
                            type="button"
                            onClick={() => handleRevokeLink(lnk.id)}
                            className="inline-flex items-center gap-1 rounded-md border border-rose-500/40 bg-rose-500/15 px-2.5 py-1 text-[11px] text-rose-300 hover:bg-rose-500/25"
                          >
                            <Ban className="h-3 w-3" /> Revoke
                          </button>
                        </>
                      )}
                    </div>
                  </div>
                );
              })}
            </div>
          )}
        </div>
      )}

      {/* Document Guardrail Status */}
      {activeResume && (
        <div className="rounded-xl border border-slate-800 bg-slate-900/70 p-4">
          <div className="flex flex-wrap items-center justify-between gap-2">
            <div className="flex items-center gap-2">
              {activeResume.guardrail_report.findings.length === 0 ? (
                <ShieldCheck className="h-5 w-5 text-emerald-400" />
              ) : (
                <ShieldAlert className="h-5 w-5 text-amber-400" />
              )}
              <div>
                <h4 className="text-sm font-semibold text-slate-100">
                  Document Indirect-Injection Scan: {activeResume.filename}
                </h4>
                <p className="text-xs text-slate-400">
                  {activeResume.guardrail_report.findings.length === 0
                    ? "Clean document — zero hidden prompt injections or invisible Unicode control characters found."
                    : `${activeResume.guardrail_report.findings.length} malicious directive(s) detected and neutralized before vector indexing.`}
                </p>
              </div>
            </div>
            <span className="rounded-full bg-slate-800 px-3 py-1 font-mono text-xs text-slate-300">
              Risk Score: {(activeResume.guardrail_report.risk_score * 100).toFixed(0)}%
            </span>
          </div>
          {activeResume.guardrail_report.findings.length > 0 && (
            <div className="mt-3 space-y-1.5">
              {activeResume.guardrail_report.findings.map((f, i) => (
                <div key={i} className="rounded-lg border border-amber-500/30 bg-amber-500/10 p-2 text-xs text-amber-200">
                  <strong>[{f.rule_id}]</strong> {f.message} — <code className="text-amber-300">{f.matched_snippet}</code>
                </div>
              ))}
            </div>
          )}
        </div>
      )}

      {/* Layered Context & Prompt Inspector Tabs */}
      <div className="rounded-xl border border-slate-800 bg-slate-900/70 p-4">
        <div className="mb-4 flex flex-wrap gap-2 border-b border-slate-800 pb-3">
          <button
            onClick={() => setTab("manifest")}
            className={`inline-flex items-center gap-1.5 rounded-lg px-3 py-1.5 text-xs font-medium ${
              tab === "manifest" ? "bg-indigo-600 text-white" : "bg-slate-800 text-slate-300 hover:bg-slate-700"
            }`}
          >
            <Layers className="h-3.5 w-3.5" />
            Tier 0 Progressive Manifest
          </button>
          <button
            onClick={() => setTab("chunks")}
            className={`inline-flex items-center gap-1.5 rounded-lg px-3 py-1.5 text-xs font-medium ${
              tab === "chunks" ? "bg-indigo-600 text-white" : "bg-slate-800 text-slate-300 hover:bg-slate-700"
            }`}
          >
            <FileText className="h-3.5 w-3.5" />
            Isolated Context Chunks ({chunks.length})
          </button>
          <button
            onClick={() => setTab("prompts")}
            className={`inline-flex items-center gap-1.5 rounded-lg px-3 py-1.5 text-xs font-medium ${
              tab === "prompts" ? "bg-indigo-600 text-white" : "bg-slate-800 text-slate-300 hover:bg-slate-700"
            }`}
          >
            <Code2 className="h-3.5 w-3.5" />
            Prompt Engineering Registry ({prompts.length})
          </button>
        </div>

        {tab === "manifest" && activeResume && (
          <div className="space-y-4">
            <div className="flex flex-wrap items-center justify-between gap-3 rounded-lg border border-slate-800 bg-slate-950/70 p-3 text-xs">
              <div>
                <p className="font-semibold text-slate-100">{activeResume.candidate_name}</p>
                <p className="text-slate-400">{activeResume.headline}</p>
              </div>
              <div className="flex flex-wrap items-center gap-2">
                <span className="text-[11px] text-slate-400">External Portal Years Badge:</span>
                {canWrite ? (
                  <>
                    <input
                      type="number"
                      min={0}
                      max={70}
                      step={1}
                      value={yearsDraft}
                      onChange={(e) => setYearsDraft(e.target.value)}
                      className="w-16 rounded-md border border-slate-700 bg-slate-900 px-2 py-1 font-mono text-xs text-cyan-300 focus:border-cyan-500 focus:outline-none"
                    />
                    <button
                      type="button"
                      onClick={handleSaveYears}
                      disabled={savingMeta}
                      className="rounded-md bg-indigo-600 px-2.5 py-1 text-[11px] font-medium text-white hover:bg-indigo-500 disabled:opacity-50"
                    >
                      Save
                    </button>
                    <button
                      type="button"
                      onClick={handleRecalculateYears}
                      disabled={savingMeta}
                      className="rounded-md border border-slate-700 bg-slate-800 px-2.5 py-1 text-[11px] text-slate-300 hover:bg-slate-700 disabled:opacity-50"
                    >
                      Auto-Detect
                    </button>
                  </>
                ) : (
                  <span className="rounded-md bg-slate-800 px-2.5 py-1 font-mono text-cyan-300">
                    ~{activeResume.manifest.years_experience_estimate ?? "N/A"}+ yrs
                  </span>
                )}
              </div>
            </div>
            <div className="flex flex-wrap gap-2">
              {activeResume.manifest.top_skills.map((sk) => (
                <span
                  key={sk}
                  className="rounded-md border border-indigo-500/30 bg-indigo-500/10 px-2 py-0.5 text-xs text-indigo-300"
                >
                  {sk}
                </span>
              ))}
            </div>
            <div className="grid grid-cols-1 gap-3 md:grid-cols-2">
              {activeResume.manifest.sections.map((sec) => (
                <div key={sec.section} className="rounded-lg border border-slate-800 bg-slate-950/60 p-3">
                  <div className="mb-1 flex items-center justify-between">
                    <span className="text-xs font-semibold uppercase tracking-wider text-cyan-400">
                      {sec.section}
                    </span>
                    <span className="font-mono text-[11px] text-slate-400">
                      {sec.chunk_count} chunk(s) · ~{sec.token_count} tok
                    </span>
                  </div>
                  <p className="text-xs text-slate-300">{sec.preview}...</p>
                </div>
              ))}
            </div>
          </div>
        )}

        {tab === "chunks" && (
          <div className="space-y-2.5">
            {chunks.map((ch) => (
              <div key={ch.id} className="rounded-lg border border-slate-800 bg-slate-950/70 p-3">
                <div className="mb-1.5 flex items-center justify-between text-xs">
                  <div className="flex items-center gap-2">
                    <span className="rounded bg-indigo-500/20 px-2 py-0.5 font-mono font-semibold text-indigo-300">
                      {ch.id}
                    </span>
                    <span className="font-medium text-slate-200">{ch.title}</span>
                  </div>
                  <span className="font-mono text-[11px] text-slate-400">
                    {ch.section} · {ch.token_count} tok
                  </span>
                </div>
                <pre className="whitespace-pre-wrap font-sans text-xs leading-relaxed text-slate-300">
                  {ch.content}
                </pre>
              </div>
            ))}
          </div>
        )}

        {tab === "prompts" && (
          <div className="space-y-3">
            {prompts.map((p) => (
              <div key={p.id} className="rounded-lg border border-slate-800 bg-slate-950/70 p-3">
                <div className="mb-1 flex items-center justify-between">
                  <span className="font-mono text-xs font-semibold text-indigo-300">{p.id}</span>
                  <span className="rounded-full bg-slate-800 px-2 py-0.5 font-mono text-[11px] text-emerald-400">
                    v{p.version}
                  </span>
                </div>
                <p className="mb-2 text-xs text-slate-400">{p.purpose}</p>
                <pre className="whitespace-pre-wrap rounded-md border border-slate-800 bg-slate-900/90 p-2.5 font-mono text-[11px] text-slate-300">
                  {p.system_prompt}
                </pre>
              </div>
            ))}
          </div>
        )}
      </div>
    </div>
  );
};
