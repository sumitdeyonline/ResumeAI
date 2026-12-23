"""Independent Work Verification Engine.

Satisfies Acceptance Criterion #1 (Work Verification):
Independently checks every generated claim, inline citation [chk_XX], and
numeric/date literal against the retrieved resume chunks and verified sandbox output.
"""

from __future__ import annotations

import re
from typing import Any

from app.config import get_settings
from app.models import ResumeChunk, VerificationDetail


CITATION_RE = re.compile(r"\[(chk_\d+)\]")
NUMBER_RE = re.compile(r"\b\d+(?:\.\d+)?%?\b")
WORD_RE = re.compile(r"[A-Za-z0-9+#._\-]{3,}")

STOPWORDS = frozenset(
    {
        "the", "and", "for", "with", "from", "that", "this", "are", "was", "were",
        "has", "have", "had", "based", "resume", "candidate", "profile", "about",
        "their", "they", "into", "over", "using", "such", "also", "more", "most",
        "verified", "sandbox", "computation", "summary", "experience", "skills",
        "projects", "education", "section", "includes", "including", "mentioned",
        "not", "could", "find", "relevant", "sections", "answer", "question",
    }
)


def _content_tokens(text: str) -> set[str]:
    return {
        t.lower()
        for t in WORD_RE.findall(text)
        if t.lower() not in STOPWORDS and not t.lower().startswith("chk_")
    }


def verify_answer_against_context(
    *,
    answer: str,
    chunks: list[ResumeChunk],
    sandbox_output: dict[str, Any] | None = None,
    retries_used: int = 0,
) -> VerificationDetail:
    """Independently score grounding, citation accuracy, and numeric/date consistency."""
    settings = get_settings()
    chunk_map = {c.id: c for c in chunks}
    combined_source = "\n".join(f"{c.title} {c.content}" for c in chunks)
    if sandbox_output and sandbox_output.get("success"):
        combined_source += "\n" + str(sandbox_output.get("result", "")) + "\n" + str(sandbox_output.get("stdout", ""))

    source_tokens = _content_tokens(combined_source)
    source_numbers = set(NUMBER_RE.findall(combined_source))

    # 1. Explicit citation validity check (if any [chk_XX] markers were emitted)
    cited_ids = CITATION_RE.findall(answer)
    explicit_cite_accuracy: float | None = None
    if cited_ids:
        valid_cites = sum(1 for cid in cited_ids if cid in chunk_map)
        explicit_cite_accuracy = valid_cites / len(cited_ids)

    # 2. Claim-by-claim lexical & entity grounding check + automatic chunk attribution
    raw_lines = [ln.strip("•-*# \t") for ln in answer.splitlines() if ln.strip()]
    claims = [
        ln
        for ln in raw_lines
        if len(ln) >= 22
        and not ln.lower().startswith(("based on ", "from ", "here is", "note:"))
    ]
    if not claims and answer.strip():
        claims = [answer.strip()]

    chunk_token_sets = {
        c.id: _content_tokens(f"{c.title} {c.content}") for c in chunks
    }
    supported = 0
    attributed = 0
    unsupported_claims: list[str] = []
    claim_scores: list[float] = []

    for claim in claims:
        claim_toks = _content_tokens(claim)
        if not claim_toks:
            supported += 1
            attributed += 1
            claim_scores.append(1.0)
            continue

        # Check cited chunks first if present, else full retrieved context
        claim_cites = [cid for cid in CITATION_RE.findall(claim) if cid in chunk_map]
        if claim_cites:
            target_text = " ".join(f"{chunk_map[cid].title} {chunk_map[cid].content}" for cid in claim_cites)
            if sandbox_output and sandbox_output.get("success"):
                target_text += " " + str(sandbox_output.get("result", ""))
            target_tokens = _content_tokens(target_text)
        else:
            target_tokens = source_tokens

        overlap = len(claim_toks & target_tokens) / max(1, len(claim_toks))
        claim_scores.append(min(1.0, overlap / 0.42))
        if overlap >= 0.30:
            supported += 1
            # Check attribution against individual chunks or combined context
            if any(len(claim_toks & ctoks) >= 2 for ctoks in chunk_token_sets.values()) or overlap >= 0.35:
                attributed += 1
        else:
            unsupported_claims.append(claim[:140])

    grounding_score = round(sum(claim_scores) / max(1, len(claim_scores)), 3)
    if explicit_cite_accuracy is not None:
        citation_accuracy = explicit_cite_accuracy
    else:
        is_abstention = any(
            phrase in answer.lower()
            for phrase in ("could not find", "not mentioned", "does not contain", "does not explicitly list", "no explicit", "no evidence")
        )
        citation_accuracy = 1.0 if is_abstention else round(attributed / max(1, len(claims)), 3)

    # 3. Numeric & Date consistency check
    answer_clean = CITATION_RE.sub("", answer)
    ans_numbers = [n for n in NUMBER_RE.findall(answer_clean) if len(n) >= 2 or n.endswith("%")]
    if ans_numbers:
        matched_nums = sum(1 for n in ans_numbers if n in source_numbers)
        numeric_consistency = round(matched_nums / len(ans_numbers), 3)
    else:
        numeric_consistency = 1.0

    overall = round(
        0.55 * grounding_score + 0.25 * citation_accuracy + 0.20 * numeric_consistency,
        3,
    )
    passed = overall >= settings.verification_min_score and citation_accuracy >= 0.65

    notes = (
        f"Checked {len(claims)} claims ({supported} supported), "
        f"source attribution {citation_accuracy:.0%}, "
        f"numeric consistency {numeric_consistency:.0%}."
    )
    if unsupported_claims:
        notes += f" Flagged {len(unsupported_claims)} weakly grounded claim(s)."

    return VerificationDetail(
        passed=passed,
        overall_score=overall,
        grounding_score=grounding_score,
        citation_accuracy=round(citation_accuracy, 3),
        numeric_consistency=numeric_consistency,
        claims_checked=len(claims),
        supported_claims=supported,
        unsupported_claims=unsupported_claims[:5],
        retries_used=retries_used,
        notes=notes,
    )
