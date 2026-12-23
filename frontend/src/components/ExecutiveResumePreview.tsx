import React from "react";

interface ParsedSubsection {
  title: string;
  meta: string;
  bullets: string[];
  paragraphs: string[];
}

interface ParsedSection {
  heading: string;
  kind: "profile" | "skills" | "experience" | "publications" | "generic";
  paragraphs: string[];
  bullets: string[];
  subsections: ParsedSubsection[];
}

interface ParsedResume {
  name: string;
  headline: string;
  linksLine: string;
  experienceLine: string;
  sections: ParsedSection[];
}

function stripMdMarkers(s: string): string {
  return s.replace(/^\*+|\*+$/g, "").replace(/^#+/, "").trim();
}

function classifySection(heading: string): ParsedSection["kind"] {
  const h = heading.toLowerCase();
  if (h.includes("profile") || h.includes("summary")) return "profile";
  if (h.includes("competenc") || h.includes("technical stack") || h.includes("skills")) return "skills";
  if (h.includes("experience") || h.includes("employment")) return "experience";
  if (h.includes("open source") || h.includes("publication") || h.includes("blog")) return "publications";
  return "generic";
}

function parseTailoredResume(text: string): ParsedResume {
  const lines = text.split(/\r?\n/);
  const headerLines: string[] = [];
  const sections: ParsedSection[] = [];
  let currentSec: ParsedSection | null = null;
  let currentSub: ParsedSubsection | null = null;

  for (const raw of lines) {
    const trimmed = raw.trim();
    if (!trimmed) continue;

    // Top-level section header (## Heading)
    const h2 = trimmed.match(/^##\s+(.+)$/);
    if (h2) {
      const heading = stripMdMarkers(h2[1]);
      currentSec = {
        heading,
        kind: classifySection(heading),
        paragraphs: [],
        bullets: [],
        subsections: [],
      };
      sections.push(currentSec);
      currentSub = null;
      continue;
    }

    // Fallback plain ALL-CAPS or exact section heading before any ## appears
    if (
      !currentSec &&
      headerLines.length >= 2 &&
      /^(professional profile|professional summary|core competencies.*|technical skills|professional experience|open source.*|education|certifications|key projects)$/i.test(
        trimmed
      )
    ) {
      currentSec = {
        heading: trimmed,
        kind: classifySection(trimmed),
        paragraphs: [],
        bullets: [],
        subsections: [],
      };
      sections.push(currentSec);
      currentSub = null;
      continue;
    }

    if (!currentSec) {
      headerLines.push(stripMdMarkers(trimmed));
      continue;
    }

    // Subheading (### Role or ### Skill Pillar or ### Publication Title)
    const h3 = trimmed.match(/^###\s+(.+)$/);
    if (h3) {
      currentSub = {
        title: stripMdMarkers(h3[1]),
        meta: "",
        bullets: [],
        paragraphs: [],
      };
      currentSec.subsections.push(currentSub);
      continue;
    }

    // Bullet item
    const bullet = trimmed.match(/^(?:[-*•●])\s+(.+)$/);
    if (bullet) {
      const cleanBullet = bullet[1].trim();
      if (currentSub) {
        currentSub.bullets.push(cleanBullet);
      } else {
        currentSec.bullets.push(cleanBullet);
      }
      continue;
    }

    // Date line or URL line right beneath a ### subheading
    if (
      currentSub &&
      !currentSub.meta &&
      currentSub.bullets.length === 0 &&
      currentSub.paragraphs.length === 0 &&
      (trimmed.startsWith("*") ||
        /(?:19|20)\d{2}/.test(trimmed) ||
        /(?:github\.com|http|wixsite|linkedin\.com|\.com\/)/i.test(trimmed))
    ) {
      currentSub.meta = stripMdMarkers(trimmed);
      continue;
    }

    if (currentSub) {
      currentSub.paragraphs.push(trimmed);
    } else {
      currentSec.paragraphs.push(trimmed);
    }
  }

  const name = headerLines[0] || "Candidate";
  const headline = headerLines[1] || "";
  const remainingHeader = headerLines.slice(2);
  const linksLine =
    remainingHeader.find((l) => /github|linkedin|http|@|blog|\|/i.test(l)) || "";
  const experienceLine =
    remainingHeader.find((l) => /^experience\s*:/i.test(l)) ||
    remainingHeader.find((l) => l !== linksLine) ||
    "";

  return { name, headline, linksLine, experienceLine, sections };
}

function renderBoldInline(text: string): React.ReactNode[] {
  const parts = text.split(/(\*\*[^*]+\*\*)/g);
  return parts.map((part, idx) => {
    if (part.startsWith("**") && part.endsWith("**")) {
      return (
        <strong key={idx} className="font-semibold text-slate-900">
          {part.slice(2, -2)}
        </strong>
      );
    }
    return <React.Fragment key={idx}>{part}</React.Fragment>;
  });
}

function escapeHtml(s: string): string {
  return s
    .replace(/&/g, "&amp;")
    .replace(/</g, "&lt;")
    .replace(/>/g, "&gt;")
    .replace(/"/g, "&quot;");
}

function boldToHtml(s: string): string {
  return escapeHtml(s).replace(/\*\*([^*]+)\*\*/g, "<strong>$1</strong>");
}

/**
 * Generates a standalone print-ready HTML document matching Sumit_Dey_Resume.pdf
 * (white executive layout, navy headings, 3-column Core Competencies grid, crisp bullets).
 */
export function openPrintableExecutiveResume(text: string, documentTitle: string): void {
  const parsed = parseTailoredResume(text);

  const sectionsHtml = parsed.sections
    .map((sec) => {
      if (sec.kind === "skills" && sec.subsections.length > 0) {
        const cols = sec.subsections
          .map(
            (sub) => `
            <div class="skill-card">
              <div class="skill-title">${escapeHtml(sub.title)}</div>
              <ul>${sub.bullets.map((b) => `<li>${boldToHtml(b)}</li>`).join("")}</ul>
            </div>`
          )
          .join("");
        return `
          <section>
            <h2>${escapeHtml(sec.heading)}</h2>
            <div class="skills-grid">${cols}</div>
          </section>`;
      }

      if (sec.kind === "experience" && sec.subsections.length > 0) {
        const roles = sec.subsections
          .map(
            (sub) => `
            <div class="role">
              <div class="role-title">${escapeHtml(sub.title)}</div>
              ${sub.meta ? `<div class="role-date">${escapeHtml(sub.meta)}</div>` : ""}
              ${sub.paragraphs.map((p) => `<p>${boldToHtml(p)}</p>`).join("")}
              ${
                sub.bullets.length
                  ? `<ul>${sub.bullets.map((b) => `<li>${boldToHtml(b)}</li>`).join("")}</ul>`
                  : ""
              }
            </div>`
          )
          .join("");
        return `<section><h2>${escapeHtml(sec.heading)}</h2>${roles}</section>`;
      }

      if (sec.kind === "publications" && sec.subsections.length > 0) {
        const pubs = sec.subsections
          .map(
            (sub) => `
            <div class="pub">
              <div class="pub-title">${escapeHtml(sub.title)}</div>
              ${sub.meta ? `<div class="pub-url">${escapeHtml(sub.meta)}</div>` : ""}
              ${sub.paragraphs.map((p) => `<p>${boldToHtml(p)}</p>`).join("")}
              ${
                sub.bullets.length
                  ? `<ul>${sub.bullets.map((b) => `<li>${boldToHtml(b)}</li>`).join("")}</ul>`
                  : ""
              }
            </div>`
          )
          .join("");
        return `<section><h2>${escapeHtml(sec.heading)}</h2>${pubs}</section>`;
      }

      return `
        <section>
          <h2>${escapeHtml(sec.heading)}</h2>
          ${sec.paragraphs.map((p) => `<p>${boldToHtml(p)}</p>`).join("")}
          ${sec.bullets.length ? `<ul>${sec.bullets.map((b) => `<li>${boldToHtml(b)}</li>`).join("")}</ul>` : ""}
          ${sec.subsections
            .map(
              (sub) => `
              <div class="role">
                <div class="role-title">${escapeHtml(sub.title)}</div>
                ${sub.meta ? `<div class="role-date">${escapeHtml(sub.meta)}</div>` : ""}
                ${sub.paragraphs.map((p) => `<p>${boldToHtml(p)}</p>`).join("")}
                ${sub.bullets.length ? `<ul>${sub.bullets.map((b) => `<li>${boldToHtml(b)}</li>`).join("")}</ul>` : ""}
              </div>`
            )
            .join("")}
        </section>`;
    })
    .join("");

  const html = `<!doctype html>
<html>
<head>
  <meta charset="utf-8" />
  <title>${escapeHtml(documentTitle)}</title>
  <style>
    @page { margin: 0.55in 0.6in; size: letter; }
    * { box-sizing: border-box; }
    body {
      font-family: "Segoe UI", -apple-system, BlinkMacSystemFont, Roboto, Arial, sans-serif;
      color: #1e293b;
      line-height: 1.42;
      font-size: 10.2pt;
      margin: 0;
      padding: 24px;
      background: #fff;
    }
    @media print { body { padding: 0; } }
    header {
      border-bottom: 2px solid #1e3a8a;
      padding-bottom: 10px;
      margin-bottom: 14px;
    }
    h1 {
      margin: 0;
      font-size: 20pt;
      color: #0f172a;
      letter-spacing: -0.02em;
    }
    .headline {
      margin: 2px 0 4px;
      font-size: 11.5pt;
      font-weight: 600;
      color: #1d4ed8;
    }
    .meta-line {
      font-size: 9.2pt;
      color: #475569;
      margin: 2px 0;
    }
    section { margin-bottom: 14px; }
    h2 {
      font-size: 11.5pt;
      color: #1e3a8a;
      border-bottom: 1px solid #cbd5e1;
      padding-bottom: 3px;
      margin: 0 0 8px;
      letter-spacing: 0.01em;
    }
    p { margin: 4px 0 6px; text-align: left; }
    .skills-grid {
      display: grid;
      grid-template-columns: repeat(3, 1fr);
      gap: 10px 14px;
    }
    .skill-card { break-inside: avoid; }
    .skill-title {
      font-weight: 700;
      font-size: 9.6pt;
      color: #0f172a;
      margin-bottom: 4px;
    }
    ul {
      margin: 3px 0 6px;
      padding-left: 16px;
    }
    li { margin-bottom: 3px; }
    .skill-card ul { font-size: 9.1pt; padding-left: 14px; }
    .role, .pub { margin-bottom: 10px; break-inside: avoid; }
    .role-title, .pub-title {
      font-weight: 700;
      font-size: 10.5pt;
      color: #0f172a;
    }
    .role-date {
      font-style: italic;
      font-size: 9.3pt;
      color: #475569;
      margin-bottom: 4px;
    }
    .pub-url {
      font-size: 9.2pt;
      color: #1d4ed8;
      margin-bottom: 3px;
    }
  </style>
</head>
<body>
  <header>
    <h1>${escapeHtml(parsed.name)}</h1>
    ${parsed.headline ? `<div class="headline">${escapeHtml(parsed.headline)}</div>` : ""}
    ${parsed.linksLine ? `<div class="meta-line">${escapeHtml(parsed.linksLine)}</div>` : ""}
    ${parsed.experienceLine ? `<div class="meta-line"><strong>${escapeHtml(parsed.experienceLine)}</strong></div>` : ""}
  </header>
  ${sectionsHtml}
  <script>window.onload = function() { window.print(); };</script>
</body>
</html>`;

  const win = window.open("", "_blank");
  if (win) {
    win.document.open();
    win.document.write(html);
    win.document.close();
  }
}

interface ExecutiveResumePreviewProps {
  text: string;
}

export const ExecutiveResumePreview: React.FC<ExecutiveResumePreviewProps> = ({ text }) => {
  const parsed = parseTailoredResume(text);

  return (
    <div className="rounded-lg bg-white p-6 text-slate-800 shadow-inner ring-1 ring-slate-300">
      {/* Executive 4-Line Header matching Sumit_Dey_Resume.pdf */}
      <header className="mb-4 border-b-2 border-blue-900 pb-3">
        <h2 className="text-2xl font-bold tracking-tight text-slate-950">{parsed.name}</h2>
        {parsed.headline && (
          <p className="mt-0.5 text-sm font-semibold text-blue-700">{parsed.headline}</p>
        )}
        {parsed.linksLine && (
          <p className="mt-1 text-xs text-slate-600">{parsed.linksLine}</p>
        )}
        {parsed.experienceLine && (
          <p className="mt-0.5 text-xs font-medium text-slate-700">{parsed.experienceLine}</p>
        )}
      </header>

      <div className="space-y-4">
        {parsed.sections.map((sec, sIdx) => (
          <section key={sIdx}>
            <h3 className="mb-2 border-b border-slate-300 pb-1 text-sm font-bold text-blue-900">
              {sec.heading}
            </h3>

            {/* 3-Column x 2-Row Core Competencies Grid */}
            {sec.kind === "skills" && sec.subsections.length > 0 ? (
              <div className="grid grid-cols-1 gap-3.5 md:grid-cols-3">
                {sec.subsections.map((sub, i) => (
                  <div key={i} className="rounded-md bg-slate-50 p-2.5 ring-1 ring-slate-200/80">
                    <h4 className="mb-1.5 text-xs font-bold text-slate-900">{sub.title}</h4>
                    <ul className="list-disc space-y-1 pl-4 text-[11.5px] leading-snug text-slate-700">
                      {sub.bullets.map((b, bi) => (
                        <li key={bi}>{renderBoldInline(b)}</li>
                      ))}
                    </ul>
                  </div>
                ))}
              </div>
            ) : sec.kind === "experience" && sec.subsections.length > 0 ? (
              <div className="space-y-3.5">
                {sec.subsections.map((sub, i) => (
                  <div key={i}>
                    <h4 className="text-[13px] font-bold text-slate-950">{sub.title}</h4>
                    {sub.meta && (
                      <p className="mb-1.5 text-xs italic text-slate-500">{sub.meta}</p>
                    )}
                    {sub.paragraphs.map((p, pi) => (
                      <p key={pi} className="mb-1 text-xs leading-relaxed text-slate-700">
                        {renderBoldInline(p)}
                      </p>
                    ))}
                    {sub.bullets.length > 0 && (
                      <ul className="list-disc space-y-1 pl-4 text-xs leading-relaxed text-slate-700">
                        {sub.bullets.map((b, bi) => (
                          <li key={bi}>{renderBoldInline(b)}</li>
                        ))}
                      </ul>
                    )}
                  </div>
                ))}
              </div>
            ) : sec.kind === "publications" && sec.subsections.length > 0 ? (
              <div className="space-y-3">
                {sec.subsections.map((sub, i) => (
                  <div key={i}>
                    <h4 className="text-[13px] font-bold text-slate-950">{sub.title}</h4>
                    {sub.meta && (
                      <p className="text-xs font-medium text-blue-700">{sub.meta}</p>
                    )}
                    {sub.paragraphs.map((p, pi) => (
                      <p key={pi} className="mt-0.5 text-xs leading-relaxed text-slate-700">
                        {renderBoldInline(p)}
                      </p>
                    ))}
                    {sub.bullets.length > 0 && (
                      <ul className="mt-1 list-disc space-y-1 pl-4 text-xs leading-relaxed text-slate-700">
                        {sub.bullets.map((b, bi) => (
                          <li key={bi}>{renderBoldInline(b)}</li>
                        ))}
                      </ul>
                    )}
                  </div>
                ))}
              </div>
            ) : (
              <div className="space-y-1.5 text-xs leading-relaxed text-slate-700">
                {sec.paragraphs.map((p, pi) => (
                  <p key={pi}>{renderBoldInline(p)}</p>
                ))}
                {sec.bullets.length > 0 && (
                  <ul className="list-disc space-y-1 pl-4">
                    {sec.bullets.map((b, bi) => (
                      <li key={bi}>{renderBoldInline(b)}</li>
                    ))}
                  </ul>
                )}
                {sec.subsections.map((sub, i) => (
                  <div key={i} className="pt-1">
                    <h4 className="text-[13px] font-bold text-slate-950">{sub.title}</h4>
                    {sub.meta && <p className="text-xs italic text-slate-500">{sub.meta}</p>}
                    {sub.paragraphs.map((p, pi) => (
                      <p key={pi} className="mt-0.5">{renderBoldInline(p)}</p>
                    ))}
                    {sub.bullets.length > 0 && (
                      <ul className="mt-1 list-disc space-y-1 pl-4">
                        {sub.bullets.map((b, bi) => (
                          <li key={bi}>{renderBoldInline(b)}</li>
                        ))}
                      </ul>
                    )}
                  </div>
                ))}
              </div>
            )}
          </section>
        ))}
      </div>
    </div>
  );
};
