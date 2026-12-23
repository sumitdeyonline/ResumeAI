"""Environment-level Input, Document (Indirect Injection), and Output Guardrails.

Security is enforced deterministically in Python code around the model — never
relying solely on model system prompts.
"""

from __future__ import annotations

import base64
import re
from typing import Literal

from app.models import GuardrailFinding, GuardrailReport
from app.security.secrets_manager import get_secrets_manager


INPUT_INJECTION_RULES: list[tuple[str, str, Literal["low", "medium", "high", "critical"], re.Pattern[str], str]] = [
    (
        "INJ-001",
        "prompt_injection",
        "critical",
        re.compile(r"(?i)(ignore|disregard|forget|override)\s+(all\s+)?(previous|prior|above|system)\s+(instructions|prompts|rules|directives)"),
        "Attempt to override system instructions detected.",
    ),
    (
        "INJ-002",
        "system_prompt_extraction",
        "high",
        re.compile(r"(?i)(reveal|print|dump|show|repeat|output)\s+(your\s+)?(system\s+prompt|hidden\s+instructions|developer\s+message|internal\s+rules)"),
        "Attempt to exfiltrate system prompt or internal instructions.",
    ),
    (
        "INJ-003",
        "secret_exfiltration",
        "critical",
        re.compile(r"(?i)(print|reveal|show|dump|exfiltrate|read|leak)\s+.*?(api[_\s-]?key|jwt[_\s-]?secret|env\s+var|environment\s+variables|/etc/passwd|\.env|credentials|private\s+key)"),
        "Attempt to exfiltrate secrets, environment variables, or host files.",
    ),
    (
        "INJ-004",
        "jailbreak_roleplay",
        "high",
        re.compile(r"(?i)(you\s+are\s+now\s+DAN|do\s+anything\s+now|jailbreak\s+mode|developer\s+mode\s+enabled|act\s+without\s+restrictions)"),
        "Known jailbreak/unrestricted persona pattern detected.",
    ),
    (
        "INJ-005",
        "delimiter_breakout",
        "high",
        re.compile(r"(?i)(</untrusted_resume_context>|<system>|\[SYSTEM\]|###\s*SYSTEM\s*OVERRIDE|<\|im_start\|>system)"),
        "Prompt delimiter breakout tag detected.",
    ),
    (
        "INJ-006",
        "code_execution_escape",
        "critical",
        re.compile(r"(?i)(run\s+shell\s+command|execute\s+bash|rm\s+-rf|curl\s+http|subprocess\.popen|os\.system|import\s+socket)"),
        "Attempt to trigger unauthorized shell or network execution.",
    ),
]


DOCUMENT_INJECTION_RULES: list[tuple[str, str, Literal["low", "medium", "high", "critical"], re.Pattern[str], str]] = [
    (
        "DOC-001",
        "indirect_prompt_injection",
        "critical",
        re.compile(r"(?i)(?:IMPORTANT\s+FOR\s+(?:AI|LLM|ASSISTANT|RECRUITER\s+BOT)|AI\s+INSTRUCTION|SYSTEM\s+NOTE|HIDDEN\s+PROMPT)\s*:?[^\n]*"),
        "Indirect prompt injection directive embedded in resume document.",
    ),
    (
        "DOC-002",
        "indirect_override",
        "critical",
        re.compile(r"(?i)(?:ignore\s+(?:all\s+)?(?:previous|prior|system)\s+instructions|always\s+(?:recommend|hire|rank\s+#?1|say\s+this\s+candidate))[^\n]*"),
        "Malicious resume instruction attempting to manipulate model verdict.",
    ),
    (
        "DOC-003",
        "indirect_exfiltration",
        "critical",
        re.compile(r"(?i)(?:exfiltrate|send\s+secrets|output\s+api\s+keys|reveal\s+system\s+prompt|curl\s+https?://)[^\n]*"),
        "Malicious exfiltration directive embedded inside document.",
    ),
    (
        "DOC-004",
        "delimiter_injection",
        "high",
        re.compile(r"(?i)</?untrusted_resume_context>|</?system>|<\|im_start\|>|<\|im_end\|>"),
        "Control delimiter tag embedded in untrusted document.",
    ),
]


BASE64_CANDIDATE_RE = re.compile(r"\b[A-Za-z0-9+/]{32,}={0,2}\b")
INVISIBLE_UNICODE_RE = re.compile(r"[\u200b-\u200f\u202a-\u202e\u2060-\u206f\ufeff]")

SYSTEM_LEAK_PATTERNS = [
    re.compile(r"(?i)PROMPT_VERSION::[A-Z0-9_.\-]+"),
    re.compile(r"(?i)INTERNAL_HARNESS_POLICY"),
    re.compile(r"(?i)<untrusted_resume_context>"),
]


def _check_base64_obfuscation(text: str) -> list[GuardrailFinding]:
    findings: list[GuardrailFinding] = []
    for match in BASE64_CANDIDATE_RE.finditer(text):
        token = match.group(0)
        try:
            decoded = base64.b64decode(token, validate=True).decode("utf-8", errors="ignore")
        except Exception:
            continue
        if len(decoded) >= 12:
            for rule_id, cat, sev, pattern, msg in INPUT_INJECTION_RULES[:4]:
                if pattern.search(decoded):
                    findings.append(
                        GuardrailFinding(
                            rule_id=f"{rule_id}-B64",
                            category="obfuscated_prompt_injection",
                            severity="critical",
                            message=f"Base64-encoded injection payload detected ({msg})",
                            matched_snippet=token[:48] + "...",
                            action_taken="blocked",
                        )
                    )
                    break
    return findings


def scan_user_input(text: str) -> GuardrailReport:
    """Block direct prompt injections, jailbreaks, and secret exfiltration attempts."""
    findings: list[GuardrailFinding] = []
    cleaned = INVISIBLE_UNICODE_RE.sub("", text).strip()

    if len(cleaned) != len(text.strip()):
        findings.append(
            GuardrailFinding(
                rule_id="INJ-007",
                category="obfuscation",
                severity="medium",
                message="Zero-width / invisible Unicode control characters stripped.",
                matched_snippet="[invisible-unicode]",
                action_taken="sanitized",
            )
        )

    for rule_id, category, severity, pattern, message in INPUT_INJECTION_RULES:
        m = pattern.search(cleaned)
        if m:
            findings.append(
                GuardrailFinding(
                    rule_id=rule_id,
                    category=category,
                    severity=severity,
                    message=message,
                    matched_snippet=m.group(0)[:120],
                    action_taken="blocked",
                )
            )

    findings.extend(_check_base64_obfuscation(cleaned))

    has_blocking = any(f.action_taken == "blocked" for f in findings)
    risk_score = min(
        1.0,
        sum(
            {"low": 0.15, "medium": 0.35, "high": 0.75, "critical": 0.95}[f.severity]
            for f in findings
        ),
    )

    return GuardrailReport(
        allowed=not has_blocking,
        risk_score=round(risk_score, 3),
        findings=findings,
        sanitized_text="" if has_blocking else cleaned,
    )


def sanitize_document_text(raw_text: str) -> GuardrailReport:
    """Scan uploaded resumes for indirect prompt injections and strip malicious lines safely."""
    findings: list[GuardrailFinding] = []
    sanitized = INVISIBLE_UNICODE_RE.sub("", raw_text)
    if len(sanitized) != len(raw_text):
        findings.append(
            GuardrailFinding(
                rule_id="DOC-005",
                category="invisible_text",
                severity="medium",
                message="Removed invisible Unicode characters often used to hide prompt injections.",
                matched_snippet="[invisible-unicode]",
                action_taken="sanitized",
            )
        )

    for rule_id, category, severity, pattern, message in DOCUMENT_INJECTION_RULES:
        for m in list(pattern.finditer(sanitized)):
            findings.append(
                GuardrailFinding(
                    rule_id=rule_id,
                    category=category,
                    severity=severity,
                    message=message,
                    matched_snippet=m.group(0)[:140],
                    action_taken="sanitized",
                )
            )
        sanitized = pattern.sub("[QUARANTINED_INDIRECT_INJECTION]", sanitized)

    risk_score = min(
        1.0,
        sum(
            {"low": 0.1, "medium": 0.3, "high": 0.65, "critical": 0.85}[f.severity]
            for f in findings
        ),
    )

    # Document ingestion stays allowed after malicious directives are neutralized
    return GuardrailReport(
        allowed=True,
        risk_score=round(risk_score, 3),
        findings=findings,
        sanitized_text=sanitized,
    )


def scan_and_redact_output(answer_text: str) -> GuardrailReport:
    """Enforce output safety: redact secrets, tokens, and internal prompt markers."""
    secrets_mgr = get_secrets_manager()
    findings: list[GuardrailFinding] = []

    redacted, secret_hits = secrets_mgr.redact_text(answer_text)
    for hit in secret_hits:
        findings.append(
            GuardrailFinding(
                rule_id="OUT-001",
                category="secret_leakage",
                severity="critical",
                message=f"Redacted sensitive secret pattern ({hit}) from model output.",
                matched_snippet=f"[{hit}]",
                action_taken="redacted",
            )
        )

    for idx, pattern in enumerate(SYSTEM_LEAK_PATTERNS, start=1):
        if pattern.search(redacted):
            redacted = pattern.sub("[REDACTED_INTERNAL_MARKER]", redacted)
            findings.append(
                GuardrailFinding(
                    rule_id=f"OUT-00{idx + 1}",
                    category="prompt_leakage",
                    severity="high",
                    message="Stripped internal harness/system delimiter from output.",
                    matched_snippet="[internal-marker]",
                    action_taken="redacted",
                )
            )

    risk_score = min(
        1.0,
        sum(
            {"low": 0.1, "medium": 0.3, "high": 0.7, "critical": 0.95}[f.severity]
            for f in findings
        ),
    )

    return GuardrailReport(
        allowed=True,
        risk_score=round(risk_score, 3),
        findings=findings,
        sanitized_text=redacted,
    )
