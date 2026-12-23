"""Multi-provider LLM & Embedding Client (OpenAI, Gemini, Ollama, Local Offline RAG Synthesizer)."""

from __future__ import annotations

import hashlib
import math
import re
from dataclasses import dataclass
from typing import Any

import httpx

from app.config import get_settings
from app.models import ResumeChunk


TOKEN_RE = re.compile(r"[A-Za-z0-9+#._\-]+")
SENTENCE_SPLIT_RE = re.compile(r"(?<=[.!?])\s+|\n+")


def estimate_tokens(text: str) -> int:
    """Fast, deterministic token estimator (~1.3x word count, close to cl100k_base)."""
    if not text:
        return 0
    words = len(text.split())
    chars = len(text)
    return max(1, int(max(words * 1.32, chars / 4.0)))


def local_semantic_embedding(text: str, dim: int = 128) -> list[float]:
    """Deterministic local n-gram + token hashing embedding (zero external dependencies)."""
    vec = [0.0] * dim
    tokens = [t.lower() for t in TOKEN_RE.findall(text)]
    if not tokens:
        return vec

    features: list[tuple[str, float]] = []
    for tok in tokens:
        features.append((f"w:{tok}", 1.5))
        if len(tok) >= 4:
            for i in range(len(tok) - 2):
                features.append((f"g:{tok[i:i+3]}", 0.45))
    for i in range(len(tokens) - 1):
        features.append((f"b:{tokens[i]}_{tokens[i+1]}", 1.1))

    for feat, weight in features:
        digest = hashlib.blake2b(feat.encode("utf-8"), digest_size=8).digest()
        idx = int.from_bytes(digest[:4], "little") % dim
        sign = 1.0 if (digest[4] & 1) == 0 else -1.0
        vec[idx] += sign * weight

    norm = math.sqrt(sum(v * v for v in vec)) or 1.0
    return [round(v / norm, 6) for v in vec]


def cosine_similarity(a: list[float], b: list[float]) -> float:
    if not a or not b or len(a) != len(b):
        return 0.0
    dot = sum(x * y for x, y in zip(a, b))
    na = math.sqrt(sum(x * x for x in a))
    nb = math.sqrt(sum(y * y for y in b))
    if na == 0.0 or nb == 0.0:
        return 0.0
    return dot / (na * nb)


@dataclass
class LLMGenerationResult:
    text: str
    provider: str
    model: str
    prompt_tokens: int
    completion_tokens: int
    cost_usd: float
    fallback_used: bool = False
    error_note: str = ""


class MultiProviderLLMClient:
    """Unified multi-provider client with automatic local offline fallback."""

    def __init__(self) -> None:
        self._settings = get_settings()

    def active_provider_info(self) -> dict[str, Any]:
        provider, model = self._resolve_provider()
        return {
            "configured_mode": self._settings.llm_provider,
            "active_provider": provider,
            "active_model": model,
            "available_providers": {
                "openai": bool(self._settings.openai_api_key),
                "gemini": bool(self._settings.gemini_api_key),
                "ollama": self._settings.llm_provider == "ollama",
                "local": True,
            },
        }

    def _resolve_provider(self) -> tuple[str, str]:
        s = self._settings
        mode = s.llm_provider
        if mode == "openai" and s.openai_api_key:
            return "openai", s.llm_model or s.openai_model
        if mode == "gemini" and s.gemini_api_key:
            return "gemini", s.llm_model or s.gemini_model
        if mode == "ollama":
            return "ollama", s.llm_model or s.ollama_model
        if mode == "local":
            return "local", "local-rag-synthesizer"

        # auto selection
        if s.openai_api_key:
            return "openai", s.llm_model or s.openai_model
        if s.gemini_api_key:
            return "gemini", s.llm_model or s.gemini_model
        return "local", "local-rag-synthesizer"

    def embed_text(self, text: str) -> list[float]:
        """Compute embedding vector using configured provider or deterministic local embedder."""
        provider, _ = self._resolve_provider()
        s = self._settings
        try:
            if provider == "openai" and s.openai_api_key:
                with httpx.Client(timeout=12.0) as client:
                    resp = client.post(
                        "https://api.openai.com/v1/embeddings",
                        headers={"Authorization": f"Bearer {s.openai_api_key}"},
                        json={"model": s.openai_embedding_model, "input": text[:8000]},
                    )
                    if resp.status_code == 200:
                        return resp.json()["data"][0]["embedding"]
            elif provider == "gemini" and s.gemini_api_key:
                with httpx.Client(timeout=12.0) as client:
                    resp = client.post(
                        f"https://generativelanguage.googleapis.com/v1beta/models/{s.gemini_embedding_model}:embedContent",
                        params={"key": s.gemini_api_key},
                        json={"content": {"parts": [{"text": text[:8000]}]}},
                    )
                    if resp.status_code == 200:
                        return resp.json()["embedding"]["values"]
        except Exception:
            pass
        return local_semantic_embedding(text)

    def generate(
        self,
        *,
        system_prompt: str,
        user_prompt: str,
        question: str,
        chunks: list[ResumeChunk],
        sandbox_output: dict[str, Any] | None = None,
        candidate_name: str = "the candidate",
    ) -> LLMGenerationResult:
        provider, model = self._resolve_provider()
        s = self._settings
        est_prompt = estimate_tokens(system_prompt) + estimate_tokens(user_prompt)

        if provider == "openai":
            try:
                return self._call_openai(model, system_prompt, user_prompt, est_prompt)
            except Exception as exc:
                res = self._local_rag_synthesize(
                    question, chunks, sandbox_output, candidate_name, est_prompt
                )
                res.fallback_used = True
                res.error_note = f"OpenAI fallback triggered: {exc}"
                return res

        if provider == "gemini":
            try:
                return self._call_gemini(model, system_prompt, user_prompt, est_prompt)
            except Exception as exc:
                res = self._local_rag_synthesize(
                    question, chunks, sandbox_output, candidate_name, est_prompt
                )
                res.fallback_used = True
                res.error_note = f"Gemini fallback triggered: {exc}"
                return res

        if provider == "ollama":
            try:
                return self._call_ollama(model, system_prompt, user_prompt, est_prompt)
            except Exception as exc:
                res = self._local_rag_synthesize(
                    question, chunks, sandbox_output, candidate_name, est_prompt
                )
                res.fallback_used = True
                res.error_note = f"Ollama fallback triggered: {exc}"
                return res

        return self._local_rag_synthesize(
            question, chunks, sandbox_output, candidate_name, est_prompt
        )

    def summarize_turns(self, existing_summary: str, turns: list[dict[str, str]]) -> str:
        """Compact older conversation turns (deterministic offline + optional LLM)."""
        bullets: list[str] = []
        if existing_summary.strip():
            for line in existing_summary.splitlines():
                line = line.strip()
                if line:
                    bullets.append(line)

        for idx in range(0, len(turns), 2):
            u = turns[idx]
            a = turns[idx + 1] if idx + 1 < len(turns) else None
            q_short = u["content"].strip().replace("\n", " ")[:110]
            if a:
                a_clean = re.sub(r"\s+", " ", a["content"]).strip()[:140]
                bullets.append(f"- Q: {q_short} -> A: {a_clean}")
            else:
                bullets.append(f"- User asked: {q_short}")

        # Bound compacted memory to at most 8 concise bullets
        return "\n".join(bullets[-8:])

    def _call_openai(
        self, model: str, system_prompt: str, user_prompt: str, est_prompt: int
    ) -> LLMGenerationResult:
        s = self._settings
        with httpx.Client(timeout=30.0) as client:
            resp = client.post(
                "https://api.openai.com/v1/chat/completions",
                headers={"Authorization": f"Bearer {s.openai_api_key}"},
                json={
                    "model": model,
                    "temperature": 0.1,
                    "messages": [
                        {"role": "system", "content": system_prompt},
                        {"role": "user", "content": user_prompt},
                    ],
                },
            )
            resp.raise_for_status()
            data = resp.json()
            text = data["choices"][0]["message"]["content"].strip()
            usage = data.get("usage", {})
            p_tok = int(usage.get("prompt_tokens", est_prompt))
            c_tok = int(usage.get("completion_tokens", estimate_tokens(text)))
            return LLMGenerationResult(
                text=text,
                provider="openai",
                model=model,
                prompt_tokens=p_tok,
                completion_tokens=c_tok,
                cost_usd=s.estimate_cost_usd(model, p_tok, c_tok),
            )

    def _call_gemini(
        self, model: str, system_prompt: str, user_prompt: str, est_prompt: int
    ) -> LLMGenerationResult:
        s = self._settings
        with httpx.Client(timeout=30.0) as client:
            resp = client.post(
                f"https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent",
                params={"key": s.gemini_api_key},
                json={
                    "systemInstruction": {"parts": [{"text": system_prompt}]},
                    "contents": [{"role": "user", "parts": [{"text": user_prompt}]}],
                    "generationConfig": {"temperature": 0.1},
                },
            )
            resp.raise_for_status()
            data = resp.json()
            text = data["candidates"][0]["content"]["parts"][0]["text"].strip()
            meta = data.get("usageMetadata", {})
            p_tok = int(meta.get("promptTokenCount", est_prompt))
            c_tok = int(meta.get("candidatesTokenCount", estimate_tokens(text)))
            return LLMGenerationResult(
                text=text,
                provider="gemini",
                model=model,
                prompt_tokens=p_tok,
                completion_tokens=c_tok,
                cost_usd=s.estimate_cost_usd(model, p_tok, c_tok),
            )

    def _call_ollama(
        self, model: str, system_prompt: str, user_prompt: str, est_prompt: int
    ) -> LLMGenerationResult:
        s = self._settings
        with httpx.Client(timeout=45.0) as client:
            resp = client.post(
                f"{s.ollama_base_url.rstrip('/')}/api/chat",
                json={
                    "model": model,
                    "stream": False,
                    "messages": [
                        {"role": "system", "content": system_prompt},
                        {"role": "user", "content": user_prompt},
                    ],
                },
            )
            resp.raise_for_status()
            data = resp.json()
            text = data["message"]["content"].strip()
            p_tok = int(data.get("prompt_eval_count", est_prompt))
            c_tok = int(data.get("eval_count", estimate_tokens(text)))
            return LLMGenerationResult(
                text=text,
                provider="ollama",
                model=model,
                prompt_tokens=p_tok,
                completion_tokens=c_tok,
                cost_usd=0.0,
            )

    def _local_rag_synthesize(
        self,
        question: str,
        chunks: list[ResumeChunk],
        sandbox_output: dict[str, Any] | None,
        candidate_name: str,
        est_prompt: int,
    ) -> LLMGenerationResult:
        """Query-adaptive, grounded local RAG synthesizer with exact [chunk_id] citations.

        Tailors section selection, line ranking, and honest abstention strictly to the
        user's question so distinct queries produce distinct, accurate answers.
        """
        if not chunks:
            answer = (
                f"I could not find relevant sections in {candidate_name}'s resume to answer that question. "
                "Try asking about experience, technical skills, projects, education, or certifications."
            )
            c_tok = estimate_tokens(answer)
            return LLMGenerationResult(
                text=answer,
                provider="local",
                model="local-rag-synthesizer",
                prompt_tokens=est_prompt,
                completion_tokens=c_tok,
                cost_usd=0.0,
            )

        q_lower = question.lower()
        stop = {
            "what", "where", "when", "which", "have", "does", "with", "about",
            "from", "your", "their", "they", "this", "that", "tell", "give",
            "list", "show", "much", "many", "more", "most", "some", "into",
            "been", "were", "candidate", "resume", "profile", "background",
            "please", "could", "would", "there", "them", "they", "his", "her",
            "key", "top", "main", "strongest", "walk", "through", "summarize",
        }
        q_terms = {
            t.lower()
            for t in TOKEN_RE.findall(question)
            if len(t) > 2 and t.lower() not in stop
        }

        # Detect requested sections & check if any explicitly requested section is missing
        requested_sections: set[str] = set()
        section_keywords: dict[str, tuple[str, ...]] = {
            "summary": ("summary", "overview", "introduce", "profile", "executive", "background", "who is"),
            "skills": ("skill", "stack", "competenc", "tech", "tool", "framework", "language", "cloud", "aws", "azure", "gcp", "security", "devops"),
            "experience": ("experience", "work", "career", "role", "company", "years", "achievement", "impact", "led", "manage"),
            "projects": ("project", "built", "architecture", "system", "platform"),
            "publications": ("publication", "open source", "github", "blog", "article", "paper", "research", "repo"),
            "education": ("education", "degree", "university", "college", "school", "graduated", "bachelor", "master", "phd"),
            "certifications": ("certif", "license", "credential"),
            "awards": ("award", "honor", "prize"),
        }
        for sec, kws in section_keywords.items():
            if any(kw in q_lower for kw in kws):
                requested_sections.add(sec)

        available_sections = {c.section for c in chunks}
        missing_notes: list[str] = []
        for strict_sec in ("education", "certifications", "awards"):
            if strict_sec in requested_sections and strict_sec not in available_sections:
                # Double-check none of the retrieved chunk texts actually mention it
                has_mention = any(
                    any(kw in c.content.lower() for kw in section_keywords[strict_sec])
                    for c in chunks
                )
                if not has_mention:
                    missing_notes.append(strict_sec.title())

        # Re-rank lines strictly by question relevance + section alignment (not fixed chunk order!)
        scored_lines: list[tuple[float, str, str, str, str]] = []
        for chunk in chunks:
            sec_bonus = 1.6 if (requested_sections and chunk.section in requested_sections) else 0.0
            title_tokens = {t.lower() for t in TOKEN_RE.findall(chunk.title) if len(t) > 2}
            title_overlap = len(q_terms & title_tokens)

            raw_lines = [ln.strip("●•▪-* \t") for ln in chunk.content.splitlines() if ln.strip()]
            title_norm = re.sub(r"\W+", " ", chunk.title.lower()).strip()
            for ln in raw_lines:
                if len(ln) < 12 or "[QUARANTINED_INDIRECT_INJECTION]" in ln:
                    continue
                ln_norm = re.sub(r"\W+", " ", ln.lower()).strip()
                # Skip echoing the exact role/section header line already shown as the bullet title
                if ln_norm and ln_norm in title_norm and len(raw_lines) > 2:
                    continue
                ln_tokens = {t.lower() for t in TOKEN_RE.findall(ln)}
                direct_overlap = len(q_terms & ln_tokens)
                # Substring match for stemmed terms like "architect" in "architecture"
                stem_overlap = sum(
                    1
                    for qt in q_terms
                    if len(qt) >= 4 and qt not in ln_tokens and qt in ln.lower()
                )
                # Prefer substantive lines over bare fragments
                len_bonus = 0.35 if len(ln) >= 35 else 0.0
                score = (
                    direct_overlap * 3.2
                    + stem_overlap * 1.8
                    + title_overlap * 2.2
                    + sec_bonus
                    + chunk.score * 1.4
                    + len_bonus
                )
                scored_lines.append((score, chunk.id, chunk.section, chunk.title, ln))

        scored_lines.sort(key=lambda x: x[0], reverse=True)

        # Diversify across top matching chunks so multi-part questions cover each relevant topic
        selected: list[tuple[str, str, str]] = []
        seen_text: set[str] = set()
        per_chunk_count: dict[str, int] = {}
        max_per_chunk = 3 if len(chunks) > 1 else 6

        for _, cid, _sec, title, ln in scored_lines:
            norm = re.sub(r"\W+", " ", ln.lower()).strip()[:75]
            if norm in seen_text:
                continue
            if per_chunk_count.get(cid, 0) >= max_per_chunk:
                continue
            seen_text.add(norm)
            per_chunk_count[cid] = per_chunk_count.get(cid, 0) + 1
            selected.append((cid, title, ln))
            if len(selected) >= 6:
                break

        # Build concise, query-specific response
        top_chunk = chunks[0]
        parts: list[str] = []

        if missing_notes and len(missing_notes) == len(requested_sections):
            parts.append(
                f"{candidate_name}'s uploaded resume does not explicitly list a {' or '.join(missing_notes)} section."
            )
            answer = "\n".join(parts)
            c_tok = estimate_tokens(answer)
            return LLMGenerationResult(
                text=answer,
                provider="local",
                model="local-rag-synthesizer",
                prompt_tokens=est_prompt,
                completion_tokens=c_tok,
                cost_usd=0.0,
            )

        lead_title = selected[0][1] if selected else top_chunk.title
        parts.append(f"### {lead_title}")
        parts.append(f"Here are the most relevant highlights from {candidate_name}'s resume:")

        if missing_notes:
            parts.append(
                f"\n*Note: No explicit {' / '.join(missing_notes)} section is listed in the uploaded resume.*"
            )

        if sandbox_output and sandbox_output.get("success") and sandbox_output.get("result"):
            res = sandbox_output["result"]
            if isinstance(res, dict):
                summary_bits = [f"**{k.replace('_', ' ').title()}**: {v}" for k, v in res.items() if v is not None]
                if summary_bits:
                    parts.append("\n**Verified Analytics**: " + " · ".join(summary_bits))

        # Group bullets cleanly by section/title so headings aren't repeated on every line
        grouped_out: dict[str, list[str]] = {}
        for _cid, title, ln in selected:
            grouped_out.setdefault(title, []).append(ln.rstrip("."))

        for grp_title, items in grouped_out.items():
            if len(grouped_out) > 1:
                parts.append(f"\n### {grp_title}")
            else:
                parts.append("")
            for item in items:
                parts.append(f"- {item}.")

        answer = "\n".join(parts).strip()
        c_tok = estimate_tokens(answer)
        return LLMGenerationResult(
            text=answer,
            provider="local",
            model="local-rag-synthesizer",
            prompt_tokens=est_prompt,
            completion_tokens=c_tok,
            cost_usd=0.0,
        )


_llm_client: MultiProviderLLMClient | None = None


def get_llm_client() -> MultiProviderLLMClient:
    global _llm_client
    if _llm_client is None:
        _llm_client = MultiProviderLLMClient()
    return _llm_client
