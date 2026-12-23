import React, { useEffect, useState } from "react";
import {
  Ban,
  Check,
  CheckCircle2,
  Copy,
  Download,
  ExternalLink,
  Eye,
  FileEdit,
  Link2,
  Printer,
  ShieldCheck,
  Sparkles,
  Target,
  Wand2,
} from "lucide-react";
import { api } from "../api";
import type { ResumeSummary, ShareLinkInfo, TailorResumeDraft } from "../types";
import {
  ExecutiveResumePreview,
  openPrintableExecutiveResume,
} from "./ExecutiveResumePreview";

interface JdResumeBuilderViewProps {
  resumes: ResumeSummary[];
  activeResume: ResumeSummary | null;
  onResumesChanged: () => Promise<void>;
}

export const JdResumeBuilderView: React.FC<JdResumeBuilderViewProps> = ({
  resumes,
  activeResume,
  onResumesChanged,
}) => {
  const [sourceResumeId, setSourceResumeId] = useState<string>(activeResume?.id ?? "");
  const [targetCompany, setTargetCompany] = useState("");
  const [targetRole, setTargetRole] = useState("");
  const [jobDescription, setJobDescription] = useState("");
  const [customInstructions, setCustomInstructions] = useState(
    "Emphasize relevant architecture leadership, measurable outcomes, and JD-matched skills. Keep concise and ATS-friendly."
  );

  const [generating, setGenerating] = useState(false);
  const [draft, setDraft] = useState<TailorResumeDraft | null>(null);
  const [editableText, setEditableText] = useState("");
  const [viewMode, setViewMode] = useState<"edit" | "preview">("edit");

  // Save + Scoped Share Link controls
  const [filename, setFilename] = useState("");
  const [shareLabel, setShareLabel] = useState("");
  const [createShareLink, setCreateShareLink] = useState(true);
  const [setAsActive, setSetAsActive] = useState(false);
  const [expiresDays, setExpiresDays] = useState(14);
  const [maxQueries, setMaxQueries] = useState(100);
  const [rateLimit, setRateLimit] = useState(15);
  const [saving, setSaving] = useState(false);

  const [createdShareLink, setCreatedShareLink] = useState<ShareLinkInfo | null>(null);
  const [shareLinks, setShareLinks] = useState<ShareLinkInfo[]>([]);
  const [copiedId, setCopiedId] = useState<string | null>(null);
  const [statusMsg, setStatusMsg] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    if (!sourceResumeId && activeResume) {
      setSourceResumeId(activeResume.id);
    }
  }, [activeResume?.id]);

  const loadShareLinks = async () => {
    try {
      const list = await api.listShareLinks();
      setShareLinks(list);
    } catch {
      // ignore
    }
  };

  useEffect(() => {
    loadShareLinks();
  }, []);

  const buildShareUrl = (token: string) =>
    `${window.location.origin}/?share=${encodeURIComponent(token)}`;

  const handleGenerate = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!targetCompany.trim() || !targetRole.trim() || jobDescription.trim().length < 30) {
      setError("Please provide a Target Company, Target Role, and Job Description (at least 30 characters).");
      return;
    }
    setGenerating(true);
    setError(null);
    setStatusMsg(null);
    setCreatedShareLink(null);
    try {
      const res = await api.tailorResumeGenerate({
        source_resume_id: sourceResumeId || activeResume?.id || null,
        target_company: targetCompany.trim(),
        target_role: targetRole.trim(),
        job_description: jobDescription.trim(),
        custom_instructions: customInstructions.trim(),
      });
      setDraft(res);
      setEditableText(res.tailored_resume_text);
      setFilename(res.suggested_filename);
      setShareLabel(`${res.target_company} — ${res.target_role}`);
      setViewMode("preview");
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to generate tailored resume.");
    } finally {
      setGenerating(false);
    }
  };

  const handleSaveAndPublish = async () => {
    if (!editableText.trim() || !filename.trim() || saving) return;
    setSaving(true);
    setError(null);
    setStatusMsg(null);
    try {
      const res = await api.tailorResumeSave({
        filename: filename.trim(),
        tailored_text: editableText.trim(),
        set_as_active: setAsActive,
        create_share_link: createShareLink,
        share_label: shareLabel.trim() || `${targetCompany} — ${targetRole}`,
        expires_in_days: expiresDays,
        max_queries: maxQueries,
        rate_limit_per_minute: rateLimit,
      });
      await onResumesChanged();
      await loadShareLinks();
      setCreatedShareLink(res.share_link);
      setStatusMsg(
        res.share_link
          ? `Indexed tailored resume '${res.resume.filename}' (${res.resume.manifest.total_chunks} chunks) and created a dedicated recruiter search link!`
          : `Saved & indexed tailored resume '${res.resume.filename}' (${res.resume.manifest.total_chunks} chunks).`
      );
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to save tailored resume.");
    } finally {
      setSaving(false);
    }
  };

  const handleDownload = () => {
    if (!editableText.trim()) return;
    const blob = new Blob([editableText], { type: "text/markdown;charset=utf-8" });
    const url = URL.createObjectURL(blob);
    const a = document.createElement("a");
    a.href = url;
    a.download = filename.trim() || "Tailored_Resume.md";
    a.click();
    URL.revokeObjectURL(url);
  };

  const handleCopy = async (id: string, token: string) => {
    try {
      await navigator.clipboard.writeText(buildShareUrl(token));
      setCopiedId(id);
      setTimeout(() => setCopiedId(null), 2000);
    } catch {
      // ignore
    }
  };

  const handleRevoke = async (linkId: string) => {
    try {
      await api.revokeShareLink(linkId);
      await loadShareLinks();
      if (createdShareLink?.id === linkId) {
        setCreatedShareLink(null);
      }
      setStatusMsg("Revoked recruiter share link immediately.");
    } catch (err) {
      setError(err instanceof Error ? err.message : "Could not revoke link.");
    }
  };

  return (
    <div className="space-y-5">
      {/* Header Banner */}
      <div className="rounded-xl border border-slate-800 bg-gradient-to-r from-indigo-950/60 via-slate-900/80 to-cyan-950/40 p-4">
        <div className="flex flex-wrap items-center justify-between gap-3">
          <div className="flex items-center gap-3">
            <div className="flex h-10 w-10 items-center justify-center rounded-xl bg-indigo-500/20 text-indigo-300 ring-1 ring-indigo-500/40">
              <Wand2 className="h-5 w-5" />
            </div>
            <div>
              <h2 className="text-base font-semibold text-slate-100">
                JD-Tailored Resume Builder & Scoped Recruiter Links
              </h2>
              <p className="text-xs text-slate-400">
                Tailor your master resume to a specific Job Description (strictly grounded — zero fabrication), index it separately, and generate a dedicated zero-login search URL for that recruiter.
              </p>
            </div>
          </div>
          <span className="inline-flex items-center gap-1 rounded-full bg-emerald-500/15 px-3 py-1 text-[11px] font-medium text-emerald-300 ring-1 ring-emerald-500/30">
            <ShieldCheck className="h-3.5 w-3.5" />
            Owner-Only · Truthfulness Verified
          </span>
        </div>
      </div>

      {error && (
        <div className="rounded-lg border border-rose-500/30 bg-rose-500/10 p-3 text-xs text-rose-300">
          {error}
        </div>
      )}
      {statusMsg && (
        <div className="rounded-lg border border-emerald-500/30 bg-emerald-500/10 p-3 text-xs text-emerald-300">
          {statusMsg}
        </div>
      )}

      {/* Main Two-Column Builder */}
      <div className="grid grid-cols-1 gap-5 lg:grid-cols-12">
        {/* Left: Job Description Form */}
        <form
          onSubmit={handleGenerate}
          className="space-y-3.5 rounded-xl border border-slate-800 bg-slate-900/70 p-4 lg:col-span-5"
        >
          <div className="flex items-center gap-2 border-b border-slate-800 pb-2.5">
            <Target className="h-4 w-4 text-cyan-400" />
            <h3 className="text-sm font-semibold text-slate-100">1. Target Job Description</h3>
          </div>

          <div>
            <label className="mb-1 block text-xs font-medium text-slate-300">Base / Master Resume</label>
            <select
              value={sourceResumeId}
              onChange={(e) => setSourceResumeId(e.target.value)}
              className="w-full rounded-lg border border-slate-700 bg-slate-950 px-3 py-2 text-xs text-slate-100 focus:border-indigo-500 focus:outline-none"
            >
              {resumes.map((r) => (
                <option key={r.id} value={r.id}>
                  {r.candidate_name} — {r.filename} {r.is_active ? "(Active)" : ""}
                </option>
              ))}
            </select>
          </div>

          <div className="grid grid-cols-1 gap-3 sm:grid-cols-2">
            <div>
              <label className="mb-1 block text-xs font-medium text-slate-300">Target Company</label>
              <input
                type="text"
                value={targetCompany}
                onChange={(e) => setTargetCompany(e.target.value)}
                placeholder="e.g. Google, Stripe, Anthropic"
                className="w-full rounded-lg border border-slate-700 bg-slate-950 px-3 py-2 text-xs text-slate-100 placeholder-slate-500 focus:border-indigo-500 focus:outline-none"
              />
            </div>
            <div>
              <label className="mb-1 block text-xs font-medium text-slate-300">Target Role Title</label>
              <input
                type="text"
                value={targetRole}
                onChange={(e) => setTargetRole(e.target.value)}
                placeholder="e.g. Principal AI Architect"
                className="w-full rounded-lg border border-slate-700 bg-slate-950 px-3 py-2 text-xs text-slate-100 placeholder-slate-500 focus:border-indigo-500 focus:outline-none"
              />
            </div>
          </div>

          <div>
            <label className="mb-1 block text-xs font-medium text-slate-300">
              Job Description (Paste Full JD)
            </label>
            <textarea
              rows={9}
              value={jobDescription}
              onChange={(e) => setJobDescription(e.target.value)}
              placeholder="Paste the role responsibilities, required skills, cloud/AI stack, and qualifications here..."
              className="w-full rounded-lg border border-slate-700 bg-slate-950 p-3 text-xs leading-relaxed text-slate-100 placeholder-slate-500 focus:border-indigo-500 focus:outline-none"
            />
          </div>

          <div>
            <label className="mb-1 block text-xs font-medium text-slate-300">
              Tailoring Instructions (Optional)
            </label>
            <input
              type="text"
              value={customInstructions}
              onChange={(e) => setCustomInstructions(e.target.value)}
              className="w-full rounded-lg border border-slate-700 bg-slate-950 px-3 py-2 text-xs text-slate-200 focus:border-indigo-500 focus:outline-none"
            />
          </div>

          <button
            type="submit"
            disabled={generating || resumes.length === 0}
            className="flex w-full items-center justify-center gap-2 rounded-lg bg-indigo-600 py-2.5 text-xs font-semibold text-white shadow hover:bg-indigo-500 disabled:opacity-50"
          >
            <Sparkles className={`h-4 w-4 ${generating ? "animate-spin" : ""}`} />
            {generating ? "Tailoring Resume with Grounded LLM..." : "Generate JD-Tailored Resume"}
          </button>
        </form>

        {/* Right: Alignment Analysis, Draft Editor & Save + Create Recruiter Link */}
        <div className="space-y-4 rounded-xl border border-slate-800 bg-slate-900/70 p-4 lg:col-span-7">
          <div className="flex flex-wrap items-center justify-between gap-2 border-b border-slate-800 pb-2.5">
            <h3 className="text-sm font-semibold text-slate-100">
              2. Review Tailored Resume & Create Recruiter Search Link
            </h3>
            {draft && (
              <div className="flex items-center gap-1.5">
                <button
                  type="button"
                  onClick={() => setViewMode("preview")}
                  className={`inline-flex items-center gap-1 rounded-md px-2.5 py-1 text-[11px] font-medium ${
                    viewMode === "preview"
                      ? "bg-indigo-600 text-white"
                      : "bg-slate-800 text-slate-300 hover:bg-slate-700"
                  }`}
                >
                  <Eye className="h-3 w-3" /> Preview
                </button>
                <button
                  type="button"
                  onClick={() => setViewMode("edit")}
                  className={`inline-flex items-center gap-1 rounded-md px-2.5 py-1 text-[11px] font-medium ${
                    viewMode === "edit"
                      ? "bg-indigo-600 text-white"
                      : "bg-slate-800 text-slate-300 hover:bg-slate-700"
                  }`}
                >
                  <FileEdit className="h-3 w-3" /> Edit Text
                </button>
                <button
                  type="button"
                  onClick={() =>
                    openPrintableExecutiveResume(
                      editableText,
                      filename.replace(/\.(md|txt)$/i, "") || "Tailored_Resume"
                    )
                  }
                  className="inline-flex items-center gap-1 rounded-md border border-indigo-500/40 bg-indigo-500/15 px-2.5 py-1 text-[11px] font-medium text-indigo-200 hover:bg-indigo-500/25"
                >
                  <Printer className="h-3 w-3" /> Print / Save PDF
                </button>
                <button
                  type="button"
                  onClick={handleDownload}
                  className="inline-flex items-center gap-1 rounded-md border border-slate-700 bg-slate-800 px-2.5 py-1 text-[11px] text-slate-200 hover:bg-slate-700"
                >
                  <Download className="h-3 w-3" /> .md
                </button>
              </div>
            )}
          </div>

          {!draft ? (
            <div className="flex h-80 flex-col items-center justify-center rounded-xl border border-dashed border-slate-800 bg-slate-950/40 p-6 text-center">
              <Wand2 className="mb-3 h-8 w-8 text-slate-600" />
              <p className="text-sm font-medium text-slate-300">No Tailored Draft Yet</p>
              <p className="mt-1 max-w-md text-xs text-slate-500">
                Paste a Job Description on the left and click <strong>Generate JD-Tailored Resume</strong>. The harness extracts JD keywords, tailors your real achievements without fabricating anything, verifies grounding, and lets you publish a dedicated recruiter search URL.
              </p>
            </div>
          ) : (
            <div className="space-y-4">
              {/* Alignment KPI Strip */}
              <div className="grid grid-cols-2 gap-2.5 sm:grid-cols-4">
                <div className="rounded-lg border border-slate-800 bg-slate-950/70 p-2.5">
                  <p className="text-[10px] uppercase text-slate-400">JD Match</p>
                  <p className="mt-0.5 font-mono text-lg font-bold text-cyan-300">
                    {Math.round(draft.match_score * 100)}%
                  </p>
                </div>
                <div className="rounded-lg border border-slate-800 bg-slate-950/70 p-2.5">
                  <p className="text-[10px] uppercase text-slate-400">Truth Grounding</p>
                  <p className="mt-0.5 font-mono text-lg font-bold text-emerald-400">
                    {Math.round(draft.verification_score * 100)}%
                  </p>
                </div>
                <div className="rounded-lg border border-slate-800 bg-slate-950/70 p-2.5">
                  <p className="text-[10px] uppercase text-slate-400">Model</p>
                  <p className="mt-1 truncate font-mono text-xs text-slate-200">
                    {draft.provider}/{draft.model}
                  </p>
                </div>
                <div className="rounded-lg border border-slate-800 bg-slate-950/70 p-2.5">
                  <p className="text-[10px] uppercase text-slate-400">Tokens / Cost</p>
                  <p className="mt-1 font-mono text-xs text-slate-300">
                    {draft.total_tokens} · ${draft.total_cost_usd.toFixed(5)}
                  </p>
                </div>
              </div>

              {/* Matched & Missing Keywords */}
              <div className="grid grid-cols-1 gap-2.5 sm:grid-cols-2">
                <div className="rounded-lg border border-emerald-500/20 bg-emerald-500/5 p-2.5">
                  <p className="mb-1.5 text-[11px] font-semibold text-emerald-300">
                    Matched JD Keywords ({draft.matched_keywords.length})
                  </p>
                  <div className="flex flex-wrap gap-1">
                    {draft.matched_keywords.slice(0, 14).map((kw) => (
                      <span
                        key={kw}
                        className="rounded bg-emerald-500/15 px-1.5 py-0.5 font-mono text-[10px] text-emerald-200"
                      >
                        {kw}
                      </span>
                    ))}
                  </div>
                </div>
                <div className="rounded-lg border border-amber-500/20 bg-amber-500/5 p-2.5">
                  <p className="mb-1.5 text-[11px] font-semibold text-amber-300">
                    JD Terms Not in Master Resume ({draft.missing_keywords.length})
                  </p>
                  <div className="flex flex-wrap gap-1">
                    {draft.missing_keywords.length === 0 ? (
                      <span className="text-[11px] text-slate-400">Full keyword coverage!</span>
                    ) : (
                      draft.missing_keywords.slice(0, 12).map((kw) => (
                        <span
                          key={kw}
                          className="rounded bg-amber-500/15 px-1.5 py-0.5 font-mono text-[10px] text-amber-200"
                        >
                          {kw}
                        </span>
                      ))
                    )}
                  </div>
                </div>
              </div>

              {/* Editor or Executive PDF-Style Sheet Preview */}
              {viewMode === "edit" ? (
                <textarea
                  rows={16}
                  value={editableText}
                  onChange={(e) => setEditableText(e.target.value)}
                  className="w-full rounded-lg border border-slate-700 bg-slate-950 p-3 font-mono text-xs leading-relaxed text-slate-100 focus:border-indigo-500 focus:outline-none"
                />
              ) : (
                <div className="max-h-[34rem] overflow-y-auto rounded-lg border border-slate-700 bg-slate-950/60 p-2">
                  <ExecutiveResumePreview text={editableText} />
                </div>
              )}

              {/* Save & Create Scoped External Recruiter Link */}
              <div className="space-y-3 rounded-xl border border-cyan-500/30 bg-cyan-500/5 p-3.5">
                <div className="flex items-center gap-2 text-xs font-semibold text-cyan-300">
                  <Link2 className="h-4 w-4" />
                  Save Tailored Resume & Generate Dedicated Recruiter Search URL
                </div>

                <div className="grid grid-cols-1 gap-2.5 sm:grid-cols-2">
                  <div>
                    <label className="mb-1 block text-[11px] text-slate-400">Tailored Resume Filename</label>
                    <input
                      type="text"
                      value={filename}
                      onChange={(e) => setFilename(e.target.value)}
                      className="w-full rounded-lg border border-slate-700 bg-slate-950 px-2.5 py-1.5 font-mono text-xs text-slate-100 focus:border-cyan-500 focus:outline-none"
                    />
                  </div>
                  <div>
                    <label className="mb-1 block text-[11px] text-slate-400">Recruiter Share Label</label>
                    <input
                      type="text"
                      value={shareLabel}
                      onChange={(e) => setShareLabel(e.target.value)}
                      className="w-full rounded-lg border border-slate-700 bg-slate-950 px-2.5 py-1.5 text-xs text-slate-100 focus:border-cyan-500 focus:outline-none"
                    />
                  </div>
                </div>

                <div className="grid grid-cols-3 gap-2.5">
                  <div>
                    <label className="mb-1 block text-[11px] text-slate-400">Expires (days)</label>
                    <input
                      type="number"
                      min={1}
                      max={365}
                      value={expiresDays}
                      onChange={(e) => setExpiresDays(Number(e.target.value) || 14)}
                      className="w-full rounded-lg border border-slate-700 bg-slate-950 px-2.5 py-1.5 font-mono text-xs text-slate-100"
                    />
                  </div>
                  <div>
                    <label className="mb-1 block text-[11px] text-slate-400">Max Queries</label>
                    <input
                      type="number"
                      min={1}
                      max={5000}
                      value={maxQueries}
                      onChange={(e) => setMaxQueries(Number(e.target.value) || 100)}
                      className="w-full rounded-lg border border-slate-700 bg-slate-950 px-2.5 py-1.5 font-mono text-xs text-slate-100"
                    />
                  </div>
                  <div>
                    <label className="mb-1 block text-[11px] text-slate-400">Rate (req/min/IP)</label>
                    <input
                      type="number"
                      min={1}
                      max={60}
                      value={rateLimit}
                      onChange={(e) => setRateLimit(Number(e.target.value) || 15)}
                      className="w-full rounded-lg border border-slate-700 bg-slate-950 px-2.5 py-1.5 font-mono text-xs text-slate-100"
                    />
                  </div>
                </div>

                <div className="flex flex-wrap items-center justify-between gap-3 pt-1">
                  <div className="flex flex-wrap gap-4 text-xs text-slate-300">
                    <label className="flex cursor-pointer items-center gap-1.5">
                      <input
                        type="checkbox"
                        checked={createShareLink}
                        onChange={(e) => setCreateShareLink(e.target.checked)}
                        className="rounded border-slate-700 bg-slate-900 text-cyan-500"
                      />
                      <span>Generate Recruiter Search Link</span>
                    </label>
                    <label className="flex cursor-pointer items-center gap-1.5 text-slate-400">
                      <input
                        type="checkbox"
                        checked={setAsActive}
                        onChange={(e) => setSetAsActive(e.target.checked)}
                        className="rounded border-slate-700 bg-slate-900 text-indigo-500"
                      />
                      <span>Also set as active default resume</span>
                    </label>
                  </div>

                  <button
                    type="button"
                    onClick={handleSaveAndPublish}
                    disabled={saving || !editableText.trim()}
                    className="inline-flex items-center gap-1.5 rounded-lg bg-cyan-600 px-4 py-2 text-xs font-semibold text-white hover:bg-cyan-500 disabled:opacity-50"
                  >
                    <CheckCircle2 className="h-3.5 w-3.5" />
                    {saving
                      ? "Indexing & Creating Link..."
                      : createShareLink
                      ? "Save & Create Recruiter Link"
                      : "Save Tailored Resume"}
                  </button>
                </div>

                {/* Immediate Created Link Banner */}
                {createdShareLink && (
                  <div className="rounded-lg border border-emerald-500/40 bg-emerald-500/10 p-3 text-xs">
                    <p className="font-semibold text-emerald-300">
                      External Recruiter Link Ready (Scoped exclusively to {createdShareLink.resume_filename}):
                    </p>
                    <div className="mt-1.5 flex flex-wrap items-center justify-between gap-2">
                      <code className="truncate font-mono text-[11px] text-emerald-100">
                        {buildShareUrl(createdShareLink.token)}
                      </code>
                      <div className="flex items-center gap-1.5">
                        <button
                          type="button"
                          onClick={() => handleCopy(createdShareLink.id, createdShareLink.token)}
                          className="inline-flex items-center gap-1 rounded bg-slate-900 px-2.5 py-1 text-[11px] text-slate-100 hover:bg-slate-800"
                        >
                          {copiedId === createdShareLink.id ? (
                            <>
                              <Check className="h-3 w-3 text-emerald-400" /> Copied
                            </>
                          ) : (
                            <>
                              <Copy className="h-3 w-3" /> Copy Link
                            </>
                          )}
                        </button>
                        <a
                          href={buildShareUrl(createdShareLink.token)}
                          target="_blank"
                          rel="noreferrer"
                          className="inline-flex items-center gap-1 rounded bg-indigo-600 px-2.5 py-1 text-[11px] font-medium text-white hover:bg-indigo-500"
                        >
                          <ExternalLink className="h-3 w-3" /> Open Recruiter Portal
                        </a>
                      </div>
                    </div>
                  </div>
                )}
              </div>
            </div>
          )}
        </div>
      </div>

      {/* All Scoped Recruiter Links (Shows Which Particular Resume Each Link Searches!) */}
      <div className="rounded-xl border border-slate-800 bg-slate-900/70 p-4">
        <div className="mb-3 flex items-center justify-between">
          <div className="flex items-center gap-2">
            <Link2 className="h-4 w-4 text-indigo-400" />
            <h3 className="text-sm font-semibold text-slate-100">
              Active Scoped Recruiter Links ({shareLinks.length})
            </h3>
          </div>
          <span className="text-[11px] text-slate-400">
            Each link searches ONLY its assigned resume variant
          </span>
        </div>

        {shareLinks.length === 0 ? (
          <p className="text-xs text-slate-500">
            No recruiter links yet. Tailor a resume above and click Save & Create Recruiter Link.
          </p>
        ) : (
          <div className="space-y-2">
            {shareLinks.map((lnk) => {
              const url = buildShareUrl(lnk.token);
              return (
                <div
                  key={lnk.id}
                  className={`flex flex-wrap items-center justify-between gap-2 rounded-lg border p-3 text-xs ${
                    lnk.is_active
                      ? "border-slate-800 bg-slate-950/70"
                      : "border-rose-500/20 bg-rose-950/10 opacity-70"
                  }`}
                >
                  <div className="min-w-0 flex-1">
                    <div className="flex flex-wrap items-center gap-2">
                      <span className="font-semibold text-slate-100">{lnk.label}</span>
                      <span className="rounded bg-indigo-500/15 px-2 py-0.5 font-mono text-[10px] text-indigo-300">
                        Resume: {lnk.resume_filename}
                      </span>
                      <span
                        className={`rounded-full px-2 py-0.5 text-[10px] font-semibold ${
                          lnk.is_active
                            ? "bg-emerald-500/15 text-emerald-300"
                            : "bg-rose-500/15 text-rose-300"
                        }`}
                      >
                        {lnk.is_revoked ? "Revoked" : lnk.is_active ? "Active" : "Expired"}
                      </span>
                      <span className="font-mono text-[11px] text-slate-400">
                        {lnk.query_count}/{lnk.max_queries} queries
                      </span>
                    </div>
                    <p className="mt-1 truncate font-mono text-[11px] text-cyan-300/80">{url}</p>
                  </div>
                  <div className="flex items-center gap-1.5">
                    <button
                      type="button"
                      onClick={() => handleCopy(lnk.id, lnk.token)}
                      className="inline-flex items-center gap-1 rounded-md border border-slate-700 bg-slate-800 px-2.5 py-1 text-[11px] text-slate-200 hover:bg-slate-700"
                    >
                      {copiedId === lnk.id ? (
                        <>
                          <Check className="h-3 w-3 text-emerald-400" /> Copied
                        </>
                      ) : (
                        <>
                          <Copy className="h-3 w-3" /> Copy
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
                          <ExternalLink className="h-3 w-3" /> Open
                        </a>
                        <button
                          type="button"
                          onClick={() => handleRevoke(lnk.id)}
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
    </div>
  );
};
