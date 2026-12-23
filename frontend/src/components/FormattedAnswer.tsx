import React from "react";

interface FormattedAnswerProps {
  text: string;
}

/**
 * Safe, zero-dependency Markdown renderer for grounded LLM responses.
 * Renders headings (## / ###), bulleted & numbered lists, **bold**, *italic*,
 * and inline `code` cleanly without using dangerouslySetInnerHTML.
 */
function renderInline(line: string): React.ReactNode[] {
  const nodes: React.ReactNode[] = [];
  const tokenRe = /(\*\*[^*]+\*\*|`[^`]+`|\*[^*]+\*)/g;
  let lastIndex = 0;
  let match: RegExpExecArray | null;
  let key = 0;

  while ((match = tokenRe.exec(line)) !== null) {
    if (match.index > lastIndex) {
      nodes.push(line.slice(lastIndex, match.index));
    }
    const tok = match[0];
    if (tok.startsWith("**") && tok.endsWith("**")) {
      nodes.push(
        <strong key={key++} className="font-semibold text-slate-100">
          {tok.slice(2, -2)}
        </strong>
      );
    } else if (tok.startsWith("`") && tok.endsWith("`")) {
      nodes.push(
        <code
          key={key++}
          className="rounded bg-slate-800 px-1.5 py-0.5 font-mono text-[12px] text-cyan-300"
        >
          {tok.slice(1, -1)}
        </code>
      );
    } else if (tok.startsWith("*") && tok.endsWith("*")) {
      nodes.push(
        <em key={key++} className="italic text-slate-300">
          {tok.slice(1, -1)}
        </em>
      );
    }
    lastIndex = match.index + tok.length;
  }

  if (lastIndex < line.length) {
    nodes.push(line.slice(lastIndex));
  }
  return nodes;
}

export const FormattedAnswer: React.FC<FormattedAnswerProps> = ({ text }) => {
  const lines = text.split(/\r?\n/);
  const blocks: React.ReactNode[] = [];
  let listItems: string[] = [];
  let orderedItems: string[] = [];
  let key = 0;

  const flushLists = () => {
    if (listItems.length > 0) {
      blocks.push(
        <ul key={key++} className="my-2 list-disc space-y-1.5 pl-5 text-slate-200">
          {listItems.map((item, idx) => (
            <li key={idx} className="leading-relaxed">
              {renderInline(item)}
            </li>
          ))}
        </ul>
      );
      listItems = [];
    }
    if (orderedItems.length > 0) {
      blocks.push(
        <ol key={key++} className="my-2 list-decimal space-y-1.5 pl-5 text-slate-200">
          {orderedItems.map((item, idx) => (
            <li key={idx} className="leading-relaxed">
              {renderInline(item)}
            </li>
          ))}
        </ol>
      );
      orderedItems = [];
    }
  };

  for (const rawLine of lines) {
    const trimmed = rawLine.trim();
    if (!trimmed) {
      flushLists();
      continue;
    }

    const headingMatch = trimmed.match(/^(#{1,4})\s+(.+)$/);
    if (headingMatch) {
      flushLists();
      const level = headingMatch[1].length;
      const content = headingMatch[2];
      blocks.push(
        <h4
          key={key++}
          className={`mt-3 mb-1 font-semibold tracking-tight text-indigo-200 first:mt-0 ${
            level <= 2 ? "text-[15px]" : "text-sm"
          }`}
        >
          {renderInline(content)}
        </h4>
      );
      continue;
    }

    const bulletMatch = trimmed.match(/^(?:[-*•●])\s+(.+)$/);
    if (bulletMatch) {
      if (orderedItems.length > 0) flushLists();
      listItems.push(bulletMatch[1]);
      continue;
    }

    const numMatch = trimmed.match(/^\d+[.)]\s+(.+)$/);
    if (numMatch) {
      if (listItems.length > 0) flushLists();
      orderedItems.push(numMatch[1]);
      continue;
    }

    flushLists();
    blocks.push(
      <p key={key++} className="my-1.5 leading-relaxed text-slate-200 first:mt-0 last:mb-0">
        {renderInline(trimmed)}
      </p>
    );
  }

  flushLists();

  return <div className="text-sm">{blocks}</div>;
};
