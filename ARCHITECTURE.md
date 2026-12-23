# ResumeAI — System Architecture & Technical Reference

> **Version**: 1.0.0  
> **Stack**: FastAPI (Python 3.12) · React 18 + TypeScript + Vite + Tailwind CSS · SQLite (WAL) · Auth0 OIDC (RS256 JWKS) · OpenTelemetry + Langfuse · Multi-Provider LLM (OpenAI / Gemini / Ollama / Local Offline Fallback) · Hardened Docker Containers

---

## Table of Contents

1. [Executive Summary & Engineering Disciplines](#1-executive-summary--engineering-disciplines)
2. [High-Level System Architecture Diagram](#2-high-level-system-architecture-diagram)
3. [7-Stage Checkpointed RAG Execution & Recovery Flow](#3-7-stage-checkpointed-rag-execution--recovery-flow)
4. [Authentication, Trust Boundaries & External Recruiter Flow](#4-authentication-trust-boundaries--external-recruiter-flow)
5. [Data Architecture & SQLite Entity-Relationship Diagram](#5-data-architecture--sqlite-entity-relationship-diagram)
6. [Complete REST API Surface](#6-complete-rest-api-surface)
7. [Functional & Technical Reference — All Python Files](#7-functional--technical-reference--all-python-files)
   - [7.1 Core Application (`backend/app/`)](#71-core-application-backendapp)
   - [7.2 Layered Harness Engineering (`backend/app/harness/`)](#72-layered-harness-engineering-backendappharness)
   - [7.3 Environment-Enforced Security (`backend/app/security/`)](#73-environment-enforced-security-backendappsecurity)
   - [7.4 Isolated Execution Sandbox (`backend/app/sandbox/`)](#74-isolated-execution-sandbox-backendappsandbox)
   - [7.5 Observability & Telemetry (`backend/app/observability/`)](#75-observability--telemetry-backendappobservability)
   - [7.6 End-to-End Automated Test Suite (`backend/tests/`)](#76-end-to-end-automated-test-suite-backendtests)
8. [React Frontend & Container Deployment Overview](#8-react-frontend--container-deployment-overview)
9. [Autonomous AI Production Acceptance Checklist](#9-autonomous-ai-production-acceptance-checklist)

---

## 1. Executive Summary & Engineering Disciplines

**ResumeAI** is a production-grade **Resume RAG Application Agent** engineered around three explicit, composable AI engineering layers rather than a thin prompt-over-LLM wrapper:

| Layer | Core Question Answered | Primary Modules |
| :--- | :--- | :--- |
| **1. Prompt Engineering** | *"What instructions should we give the model?"* | `prompt_engine.py` |
| **2. Context Engineering** | *"What information should we provide, and how is it isolated & bounded?"* | `context_engine.py`, `llm_client.py` |
| **3. Harness Engineering** | *"How do we execute, verify, secure, recover, and observe tasks reliably?"* | `agent_harness.py`, `verifier.py`, `resume_tailor.py`, `acceptance.py`, `sandbox_executor.py`, `security/*`, `observability/*` |

### Key Production Guarantees
- **Context Compaction & Summarization**: Automatically condenses older multi-turn history into rolling memory once turn/token thresholds are exceeded, recording exact tokens saved.
- **Progressive Disclosure & Context Isolation**: Always-tiny Tier-0 Manifest (~120 tokens) → budgeted Tier-1 hybrid retrieval wrapped in `<untrusted_resume_context chunk_id="...">` isolation tags → on-demand Tier-2 expansion only when independent verification detects insufficient evidence.
- **Environment-Enforced AI Safety**: Direct prompt injection blocking, indirect document injection quarantine at ingestion, output secret redaction, Auth0 RS256 JWKS + RBAC enforcement, per-IP rate limiting, and SHA-256 hash-chained tamper-evident audit logs.
- **Isolated Execution Environment**: Static AST allowlist + secret-free ephemeral subprocess sandbox (or non-networked read-only Docker container) for quantitative career analytics.
- **Full Observability**: Real `opentelemetry-sdk` spans persisted to SQLite + optional OTLP HTTP export + optional Langfuse trace/generation/score export, tracking tokens, latency per step, error counts, evaluation scores, and USD cost per task.

---

## 2. High-Level System Architecture Diagram

```mermaid
flowchart TD
    subgraph ClientLayer["Client Layer (React 18 + TypeScript + Vite)"]
        OwnerUI["Owner Console\n(Chat, Resume Studio, JD Builder,\nObservability, Security, Acceptance)"]
        ReviewerUI["Reviewer Console\n(Read-Only Chat & Traces)"]
        PublicUI["Zero-Login Recruiter Portal\n(/?share=shr_token)"]
    end

    subgraph IdentityProviders["External Identity & Telemetry"]
        Auth0["Auth0 Tenant\n(Universal Login + PKCE +\nRS256 JWKS Endpoint)"]
        LLMProviders["LLM & Embedding Backends\n(OpenAI / Google Gemini /\nOllama / Local Offline Engine)"]
        ExtObs["Optional External Exporters\n(OTLP Collector / Langfuse Cloud)"]
    end

    subgraph FastAPIEdge["FastAPI Security & Routing Boundary (main.py)"]
        AuthMW["Auth & RBAC Middleware\n(auth0.py + auth.py)\nRS256 JWKS / Local HS256\n+ Sliding-Window Rate Limiter"]
        ShareMW["Public Share Gatekeeper\n(share_links.py)\nToken Scope + Expiry + Quota\n+ Per-IP Rate Limit"]
    end

    subgraph HarnessCore["Unified Harness Engineering Runtime"]
        Guardrails["Environment Guardrails\n(guardrails.py)\nInput / Indirect Doc / Output Redaction"]
        ContextEng["Context Engineering\n(context_engine.py)\nPDF/DOCX Role Chunker +\nHybrid BM25/Dense + Compaction"]
        PromptEng["Prompt Engineering\n(prompt_engine.py)\nVersioned Grounded Templates"]
        AgentSM["Checkpointed State Machine\n(agent_harness.py)\n7-Stage Pipeline + Crash Recovery"]
        Verifier["Independent Work Verifier\n(verifier.py)\nGrounding + Attribution + Numerics"]
        JDTailor["JD Resume Builder\n(resume_tailor.py)\nExecutive Sumit_Dey Format"]
        Sandbox["Isolated Python Sandbox\n(sandbox_executor.py)\nAST Policy + No Network + No Secrets"]
    end

    subgraph Persistence["Persistence & Observability Layer"]
        SQLite["SQLite WAL Database (db.py)\nusers, resumes, resume_chunks,\nsessions, messages, checkpoints,\nshare_links, app_state"]
        AuditChain["SHA-256 Hash-Chained\nAudit Log (audit.py)"]
        OTelLayer["OpenTelemetry SDK + Metrics\n(otel.py, metrics.py, langfuse_client.py)\ntraces & spans tables"]
    end

    OwnerUI -->|"Bearer JWT"| AuthMW
    ReviewerUI -->|"Bearer JWT"| AuthMW
    OwnerUI <-->|"OIDC PKCE"| Auth0
    PublicUI -->|"Opaque Token (Zero Login)"| ShareMW

    AuthMW -->|"Verify RS256 JWKS"| Auth0
    AuthMW --> AgentSM
    AuthMW --> ContextEng
    AuthMW --> JDTailor
    AuthMW --> Sandbox
    ShareMW -->|"Scoped resume_id only"| AgentSM

    AgentSM --> Guardrails
    AgentSM --> ContextEng
    AgentSM --> PromptEng
    AgentSM --> Sandbox
    AgentSM --> Verifier
    AgentSM -->|"Generate / Embed"| LLMProviders
    JDTailor --> Guardrails
    JDTailor --> PromptEng
    JDTailor --> Verifier
    JDTailor --> LLMProviders

    AgentSM --> SQLite
    ContextEng --> SQLite
    AuthMW --> AuditChain
    ShareMW --> AuditChain
    AgentSM --> AuditChain
    AgentSM --> OTelLayer
    OTelLayer --> SQLite
    OTelLayer -.->|"When configured"| ExtObs
```

---

## 3. 7-Stage Checkpointed RAG Execution & Recovery Flow

Every chat request (`POST /api/chat` or `POST /api/public/{token}/chat`) runs through `ResumeAgentHarness._execute_pipeline()` with an OpenTelemetry root span, per-step child spans, and a committed SQLite checkpoint after every completed stage:

```mermaid
sequenceDiagram
    participant U as Caller (Owner / Reviewer / External)
    participant API as FastAPI Edge (Auth / Share Gate)
    participant H as Agent Harness (agent_harness.py)
    participant G as Guardrails (guardrails.py)
    participant C as Context Engine (context_engine.py)
    participant S as Isolated Sandbox (sandbox_executor.py)
    participant L as LLM Client (llm_client.py)
    participant V as Work Verifier (verifier.py)
    participant DB as SQLite (Checkpoints / Traces / Audit)

    U->>API: Submit profile question
    API->>API: Verify JWT/Share Token + RBAC + Rate Limit
    API->>H: run_chat(request, user)

    Note over H,DB: Step 1 — Input Guardrail
    H->>G: scan_user_input(question)
    alt Direct injection / jailbreak / exfiltration detected
        G-->>H: allowed=False
        H->>DB: Record blocked audit + trace
        H-->>U: Blocked response (LLM never invoked)
    else Safe input
        H->>DB: Save Checkpoint #1 (input_guardrail)
    end

    Note over H,DB: Step 2 — Context Compaction
    H->>C: compact_session_history_if_needed(session_id)
    C-->>H: compacted_summary, recent_turns, tokens_saved
    H->>DB: Save Checkpoint #2 (context_compaction)

    Note over H,DB: Step 3 — Progressive Disclosure Retrieval (Tier 1)
    H->>C: retrieve_progressive_context(resume_id, question, tier=1)
    C-->>H: Top-K isolated chunks within token budget
    H->>DB: Save Checkpoint #3 (progressive_retrieval)

    Note over H,DB: Step 4 — Isolated Sandbox Analytics (Quantitative Queries)
    opt Quantitative / timeline / counting question
        H->>S: execute(analytics_script, resume_text)
        S-->>H: Verified career_years_span & metrics
    end
    H->>DB: Save Checkpoint #4 (sandbox_analytics)

    Note over H,DB: Step 5 — Prompt Rendering & LLM Synthesis
    alt Simulated or runtime crash occurs
        H->>DB: Save Checkpoint status=crashed
        H-->>U: crashed_checkpointed (Resume via POST /runs/{run_id}/resume)
    else Normal execution
        H->>L: generate(system_prompt, isolated_context, sandbox_output)
        L-->>H: draft_answer + token/cost usage
        H->>DB: Save Checkpoint #5 (llm_synthesis)
    end

    Note over H,DB: Step 6 — Independent Work Verification (+ Tier-2 Self-Correction)
    H->>V: verify_answer_against_context(draft_answer, chunks)
    opt Verification score < threshold (up to max_verification_retries)
        H->>C: Escalate to Tier-2 Progressive Disclosure retrieval
        H->>L: Re-synthesize with verification_retry prompt
        H->>V: Re-verify revised answer
    end
    H->>DB: Save Checkpoint #6 (work_verification)

    Note over H,DB: Step 7 — Output Guardrail, Formatting & Telemetry
    H->>G: scan_and_redact_output(draft_answer)
    H->>H: Strip stray [chk_XX] tags & compute source citations
    H->>DB: Persist messages, Checkpoint #7, Trace + OTel Spans, Audit Hash
    H-->>U: Formatted Markdown Answer + Verified Source Citations
```

---

## 4. Authentication, Trust Boundaries & External Recruiter Flow

```mermaid
flowchart LR
    subgraph Zone1["Trust Zone 1: Owner (Full Control)"]
        Owner["Owner User\n(Auth0 OIDC RS256 or Local JWT)"]
        OwnerOps["Upload / Delete Resumes\nJD Resume Builder\nCreate / Revoke Share Links\nSandbox Playground & Audit"]
        Owner --> OwnerOps
    end

    subgraph Zone2["Trust Zone 2: Reviewer (Read-Only Authenticated)"]
        Reviewer["Reviewer User\n(Auth0 Default Role or Local JWT)"]
        RevOps["Profile RAG Chat\nView Traces & Guardrail Testbench\n(403 on Upload, Builder, Sandbox, Share Links)"]
        Reviewer --> RevOps
    end

    subgraph Zone3["Trust Zone 3: External Recruiter (Zero-Login, Token-Scoped)"]
        Recruiter["External Recruiter\n(/?share=shr_opaque_token)"]
        Gate["Share Gatekeeper\n1. Token Exists & Not Revoked\n2. Not Expired\n3. Per-IP Sliding Window Rate Limit\n4. Query Quota Remaining"]
        PubOps["GET /api/public/{token}/profile (Tier-0 Only)\nPOST /api/public/{token}/chat (1 Scoped Resume Only)\nSanitized Output (Zero Internal Traces / Sandbox)"]
        Recruiter --> Gate --> PubOps
    end
```

---

## 5. Data Architecture & SQLite Entity-Relationship Diagram

All application state persists in SQLite (`backend/data/resumeai.db`) configured with `PRAGMA journal_mode=WAL` and `PRAGMA foreign_keys=ON` for safe concurrent reads/writes and cascading deletes.

```mermaid
erDiagram
    users {
        TEXT id PK
        TEXT username UK
        TEXT password_hash
        TEXT role
        TEXT api_key_hash
        TEXT created_at
    }

    resumes {
        TEXT id PK
        TEXT owner_id
        TEXT filename
        TEXT candidate_name
        TEXT headline
        TEXT raw_text
        TEXT sanitized_text
        TEXT manifest_json
        TEXT profile_json
        TEXT guardrail_report_json
        INTEGER token_count
        INTEGER is_active
        TEXT created_at
    }

    resume_chunks {
        TEXT id PK
        TEXT resume_id PK_FK
        TEXT section
        TEXT title
        TEXT content
        INTEGER token_count
        TEXT embedding_json
        TEXT metadata_json
        INTEGER chunk_index
    }

    share_links {
        TEXT id PK
        TEXT token UK
        TEXT resume_id FK
        TEXT created_by
        TEXT label
        TEXT expires_at
        INTEGER max_queries
        INTEGER query_count
        INTEGER rate_limit_per_minute
        INTEGER is_revoked
        TEXT created_at
        TEXT last_used_at
    }

    sessions {
        TEXT id PK
        TEXT user_id
        TEXT resume_id
        TEXT compacted_summary
        INTEGER compacted_turn_count
        INTEGER total_tokens_saved
        TEXT created_at
        TEXT updated_at
    }

    messages {
        TEXT id PK
        TEXT session_id FK
        TEXT role
        TEXT content
        TEXT citations_json
        TEXT trace_id
        TEXT run_id
        TEXT metadata_json
        INTEGER is_compacted
        TEXT created_at
    }

    checkpoints {
        TEXT id PK
        TEXT run_id
        TEXT session_id
        TEXT user_id
        TEXT step_name
        INTEGER step_index
        TEXT status
        TEXT state_json
        TEXT error
        TEXT created_at
        TEXT updated_at
    }

    traces {
        TEXT trace_id PK
        TEXT run_id
        TEXT session_id
        TEXT user_id
        TEXT task_type
        TEXT status
        TEXT provider
        TEXT model
        INTEGER prompt_tokens
        INTEGER completion_tokens
        INTEGER total_tokens
        INTEGER compacted_tokens_saved
        REAL total_latency_ms
        REAL total_cost_usd
        REAL eval_score
        INTEGER verification_passed
        INTEGER error_count
        TEXT langfuse_trace_url
        TEXT created_at
    }

    spans {
        TEXT span_id PK
        TEXT trace_id
        TEXT parent_span_id
        TEXT name
        INTEGER start_time_ns
        INTEGER end_time_ns
        REAL duration_ms
        TEXT status
        TEXT attributes_json
        TEXT events_json
        TEXT created_at
    }

    audit_logs {
        INTEGER id PK
        TEXT timestamp
        TEXT actor
        TEXT role
        TEXT action
        TEXT resource
        TEXT status
        TEXT details_json
        TEXT prev_hash
        TEXT entry_hash
    }

    resumes ||--o{ resume_chunks : "has chunks (CASCADE)"
    resumes ||--o{ share_links : "scoped by (CASCADE)"
    sessions ||--o{ messages : "contains (CASCADE)"
    traces ||--o{ spans : "contains spans"
```

*(An additional key-value table `app_state(key PK, value)` stores persistent flags such as `sample_dismissed=1` so deleting the sample resume prevents auto-reseeding on restart.)*

---

## 6. Complete REST API Surface

| Domain | Method & Path | Auth / RBAC | Purpose |
| :--- | :--- | :--- | :--- |
| **Health** | `GET /api/health` | Public | Returns active LLM provider, sandbox config, context budgets, OTel/Langfuse status, Auth0 public config, and secret health flags |
| **Auth** | `GET /api/auth/config` | Public | Public OIDC/Auth0 client metadata for React `<Auth0Provider>` bootstrap (zero secrets) |
| **Auth** | `POST /api/auth/login` | Public (`hybrid`/`local`) | Local PBKDF2 password verification → signed HS256 Bearer JWT |
| **Auth** | `GET /api/auth/me` | Authenticated | Returns current user & resolved RBAC role (triggers atomic Auth0 JIT provisioning on first OIDC login) |
| **Prompts** | `GET /api/prompts` | Authenticated | Lists versioned Prompt Engineering templates |
| **Resumes** | `GET /api/resumes` | Authenticated | Lists indexed resumes with Tier-0 manifests & indirect-injection scan reports |
| **Resumes** | `POST /api/resumes/upload` | `owner`, `admin` | Uploads PDF/DOCX/TXT/MD (≤5 MB), sanitizes indirect injections, chunks & embeds |
| **Resumes** | `POST /api/resumes/sample` | `owner`, `admin` | Loads built-in sample resume |
| **Resumes** | `GET /api/resumes/{id}/chunks` | Authenticated | Inspects granular Progressive Disclosure chunks |
| **Resumes** | `POST /api/resumes/{id}/activate` | `owner`, `admin` | Sets active default resume |
| **Resumes** | `DELETE /api/resumes/{id}` | `owner`, `admin` | Deletes resume (cascading chunks & share links) and promotes next resume |
| **Resumes** | `PATCH /api/resumes/{id}/metadata` | `owner`, `admin` | Updates Tier-0 display fields (name, headline, external portal years badge) |
| **Resumes** | `POST /api/resumes/{id}/recalculate` | `owner`, `admin` | Re-parses sections, re-chunks, re-embeds, and recalculates experience span |
| **JD Builder** | `POST /api/resumes/tailor/generate` | `owner`, `admin` | Generates JD-tailored resume in `Sumit_Dey_Resume` executive format with match score & grounding verification |
| **JD Builder** | `POST /api/resumes/tailor/save` | `owner`, `admin` | Indexes tailored resume variant and optionally creates a dedicated scoped recruiter share link |
| **RAG Chat** | `POST /api/chat` | Authenticated | Executes 7-stage checkpointed RAG harness (supports `simulate_crash_at_step`) |
| **RAG Chat** | `POST /api/chat/runs/{run_id}/resume` | Authenticated | Resumes a crashed run from its last committed SQLite checkpoint |
| **RAG Chat** | `GET /api/chat/runs/{run_id}/checkpoints` | Authenticated | Inspects step-by-step checkpoint records for a run |
| **RAG Chat** | `GET /api/chat/runs` | Authenticated | Lists recent runs and checkpoint states for the user |
| **RAG Chat** | `GET /api/chat/sessions/{session_id}` | Authenticated | Fetches session message history, compacted summary & tokens saved |
| **Share Links** | `GET /api/share-links` | `owner`, `admin` | Lists all recruiter share links with usage stats and status |
| **Share Links** | `POST /api/share-links` | `owner`, `admin` | Creates a revocable, expirable, rate-limited share link for a specific resume |
| **Share Links** | `POST /api/share-links/{id}/revoke` | `owner`, `admin` | Immediately revokes a share link |
| **Public Portal** | `GET /api/public/{token}/profile` | Share Token + IP Limit | Zero-login Tier-0 public candidate profile for external recruiters |
| **Public Portal** | `POST /api/public/{token}/chat` | Share Token + IP Limit | Zero-login grounded search scoped strictly to that token's resume |
| **Security** | `POST /api/security/guardrails/test` | Authenticated | Live testbench for `input`, `document`, and `output` guardrails |
| **Sandbox** | `POST /api/sandbox/execute` | `owner`, `admin` | Executes analytical Python code inside isolated sandbox |
| **Audit** | `GET /api/security/audit` | Authenticated | Lists recent tamper-evident audit log entries |
| **Audit** | `GET /api/security/audit/verify` | Authenticated | Cryptographically verifies the full SHA-256 audit hash chain |
| **Observability** | `GET /api/observability/summary` | Authenticated | Returns real-time KPIs, per-step average latencies, recent traces & exporter status |
| **Observability** | `GET /api/observability/traces` | Authenticated | Lists recent execution traces |
| **Observability** | `GET /api/observability/traces/{id}` | Authenticated | Returns full trace metadata + OpenTelemetry span waterfall |
| **Acceptance** | `POST /api/acceptance/run` | Authenticated | Executes live 5-pillar Production Acceptance Checklist probes |

---

## 7. Functional & Technical Reference — All Python Files

Every Python module under `backend/` is documented below with both its **functional role** and **technical internals**.

---

### 7.1 Core Application (`backend/app/`)

#### 1. `backend/app/__init__.py` (3 lines)
- **Functional Purpose**: Package root marker exposing the backend semantic version.
- **Technical Details**: Exports `__version__ = "1.0.0"`.

#### 2. `backend/app/config.py` (144 lines)
- **Functional Purpose**: Single source of truth for environment-driven configuration, LLM provider credentials, Auth0 OIDC settings, context/compaction token budgets, sandbox limits, observability exporters, and per-model USD cost estimation.
- **Key Symbols**:
  - `MODEL_PRICING_PER_MILLION`: Static USD per 1M input/output token pricing map (`gpt-4o-mini`, `gpt-4o`, `gemini-2.0-flash`, `gemini-1.5-flash`, `gemini-1.5-pro`, `llama3.2`, `local-rag-synthesizer`).
  - `Settings(BaseSettings)`: Pydantic v2 settings loader reading `.env` and `../.env` (`extra="ignore"`).
  - `get_settings()`: `@lru_cache` singleton factory.
- **Technical Details**:
  - Computed properties resolve relative `database_path` and `upload_dir` against `backend_root` and auto-create parent directories.
  - Normalizes `auth0_domain` (stripping any protocol/trailing slash) to build `auth0_issuer` (`https://<domain>/`) and `auth0_jwks_url` (`https://<domain>/.well-known/jwks.json`).
  - `estimate_cost_usd(model, prompt_tokens, completion_tokens)` computes 6-decimal USD cost per invocation.

#### 3. `backend/app/models.py` (305 lines)
- **Functional Purpose**: Strict Pydantic v2 data contracts separating internal harness payloads from external-safe public API responses.
- **Key Schemas**:
  - **Identity & Auth**: `Role` (`"owner" | "reviewer" | "admin" | "external"`), `UserInfo`, `LoginRequest`, `LoginResponse`.
  - **Guardrails**: `GuardrailFinding`, `GuardrailReport`.
  - **Context & Resumes**: `SectionIndexEntry`, `ResumeManifest` (Tier-0), `ResumeChunk`, `ResumeSummaryResponse`, `ResumeMetadataUpdateRequest`.
  - **Chat & Verification**: `Citation`, `VerificationDetail`, `StepSummary`, `ChatRequest`, `ChatResponse`.
  - **Sandbox & Acceptance**: `SandboxExecRequest`, `SandboxExecResult`, `GuardrailTestRequest`, `AcceptanceCriterionResult`, `AcceptanceSuiteResult`.
  - **External Share Portal**: `ShareLinkCreateRequest`, `ShareLinkInfo`, `PublicProfileInfo`, `PublicChatRequest`, `PublicChatResponse` (deliberately excludes trace IDs, internal errors, and sandbox stdout).
  - **JD Resume Builder**: `TailorResumeRequest`, `TailorResumeDraftResponse`, `SaveTailoredResumeRequest`, `SaveTailoredResumeResponse`.

#### 4. `backend/app/db.py` (255 lines)
- **Functional Purpose**: Thread-safe SQLite persistence layer managing schema creation, transactional sessions, and JSON serialization.
- **Key Symbols**:
  - `SCHEMA_SQL`: DDL creating all 11 tables (`users`, `resumes`, `resume_chunks` with composite `PRIMARY KEY (resume_id, id)`, `sessions`, `messages`, `checkpoints`, `traces`, `spans`, `audit_logs`, `share_links`, `app_state`) and lookup indexes.
  - `Database`: Encapsulates `threading.RLock`, `sqlite3.connect(..., timeout=15.0, check_same_thread=False)`, `PRAGMA journal_mode=WAL`, and `PRAGMA foreign_keys=ON`.
  - `Database.session()`: Context manager acquiring the re-entrant lock, yielding a connection with `sqlite3.Row` factory, committing on success, rolling back on exception, and closing cleanly.
  - `query_all()`, `query_one()`, `execute()`, `get_db()`, `reset_db_for_tests(db_path)`, `utc_now_iso()`, `dumps_json()`.

#### 5. `backend/app/main.py` (701 lines)
- **Functional Purpose**: FastAPI ASGI application entrypoint wiring startup lifecycle, CORS middleware, RBAC dependencies, and all 32 REST endpoints.
- **Technical Details**:
  - `lifespan(_app)`: Initializes OpenTelemetry (`init_telemetry()`), initializes SQLite schema (`get_db()`), seeds default `owner` and `reviewer` accounts (`seed_default_users()`), and loads the sample resume only if no resume exists and `sample_dismissed` is unset.
  - Enforces file-extension allowlist (`.pdf`, `.docx`, `.txt`, `.md`) and 5 MB upload ceiling on `/api/resumes/upload`.
  - Namespaces external recruiter sessions (`pub_{link_id}_{session_id}`) on `POST /api/public/{share_token}/chat` to prevent cross-visitor context leakage and synthesizes an `external` `UserInfo` tagged with share label + client IP for complete audit & telemetry visibility.

---

### 7.2 Layered Harness Engineering (`backend/app/harness/`)

#### 6. `backend/app/harness/__init__.py` (1 line)
- **Functional Purpose**: Package marker for Prompt, Context, and Harness Engineering modules.

#### 7. `backend/app/harness/prompt_engine.py` (151 lines)
- **Functional Purpose**: **Layer 1 — Prompt Engineering**. Central versioned registry of system and user prompt templates.
- **Templates in `PROMPT_REGISTRY`**:
  1. `rag_profile_answer` (`v1.4.0`): Instructs grounded Markdown formatting (direct intro, `###` headings, bold lead-in bullets), strict untrusted-data isolation (`<untrusted_resume_context>`), honest abstention on missing sections, and explicit prohibition of internal `[chk_XX]` markers in visible prose.
  2. `context_compaction` (`v1.1.0`): Condenses multi-turn chat histories into ≤120-word factual memory bullets.
  3. `verification_retry` (`v1.3.0`): Self-correction prompt fed with independent verifier failure notes and Tier-2 expanded resume context.
  4. `tailor_resume_to_jd` (`v2.0.0`): Zero-fabrication executive resume tailoring prompt strictly matching the `Sumit_Dey_Resume.pdf` layout (4-line executive header → `## Professional Profile` → 6-pillar `## Core Competencies & Technical Stack` → `## Professional Experience` with preserved exact employers/dates → `## Open Source Contributions & Publications`).
- **Key Functions**: `render_prompt(template_id, **kwargs)` returning `(version, system_prompt, user_prompt)` and `list_prompt_templates()`.

#### 8. `backend/app/harness/llm_client.py` (503 lines)
- **Functional Purpose**: Unified multi-provider LLM & embedding adapter with graceful fallback so the application operates seamlessly with OpenAI, Gemini, Ollama, or completely offline.
- **Key Symbols**:
  - `estimate_tokens(text)`: Fast deterministic token estimator (`max(words * 1.32, chars / 4.0)`).
  - `local_semantic_embedding(text, dim=128)`: Deterministic BLAKE2b signed-projection embedding combining unigrams (`1.5`), character trigrams (`0.45`), and bigrams (`1.1`), L2-normalized.
  - `cosine_similarity(a, b)`: Dense vector similarity helper.
  - `LLMGenerationResult`: Dataclass tracking generated text, provider, model, prompt/completion tokens, USD cost, fallback flag, and error note.
  - `MultiProviderLLMClient`:
    - `_resolve_provider()`: Evaluates `LLM_PROVIDER` (`auto` selects `openai` → `gemini` → `local`).
    - `embed_text(text)`: Calls OpenAI `/v1/embeddings` or Gemini `:embedContent` via `httpx`, falling back to `local_semantic_embedding`.
    - `generate(...)`: Routes to `_call_openai`, `_call_gemini`, `_call_ollama`, or `_local_rag_synthesize`; automatically falls back to `_local_rag_synthesize` on network/provider errors while recording `fallback_used=True`.
    - `_local_rag_synthesize(...)`: Query-adaptive offline RAG synthesizer that ranks candidate statements by exact/stem term overlap + section alignment, detects honest abstention for absent sections (e.g., Education/Certifications), groups bullets cleanly under `###` headings, and emits zero `[chk_XX]` tags.
    - `summarize_turns(...)`: Deterministic turn compactor bounded to the 8 most recent memory bullets.

#### 9. `backend/app/harness/context_engine.py` (1,133 lines)
- **Functional Purpose**: **Layer 2 — Context Engineering**. Handles document ingestion, PDF/DOCX extraction, indirect-injection sanitization, role-aware chunking, hybrid retrieval, Progressive Disclosure, context isolation, metadata editing, and conversation compaction.
- **Key Algorithms & Functions**:
  - **Document Parsing**: `extract_text_from_bytes()` supports `.pdf` (`pypdf.PdfReader`), `.docx` (`python-docx` paragraphs + tables), and UTF-8 `.txt`/`.md`.
  - **Section Detection & Bullet Unwrapping**: `_detect_section_header()` matches exact aliases and compound fuzzy headers (e.g., `Professional Profile`, `Core Competencies & Technical Stack`, `Open Source Contributions & Publications`). `_normalize_wrapped_bullets()` rejoins hard-wrapped PDF lines (`●`, `•`, `-`) into complete sentences.
  - **Month+Year Experience Calculation**: `DATE_RANGE_RE` and `_estimate_years_experience()` parse full month+year ranges (e.g., `1998 - August 2009`, `September 2013 - Present`, `MM/YYYY`), merge overlapping intervals in month-space without double counting, and cross-check explicit statements (`Experience: 25+ Years`).
  - **Role-Aware Chunking**: `_split_experience_by_roles()` detects date-range anchors inside `Professional Experience` and splits each employer/role into its own dedicated chunk; `_split_section_into_chunks()` splits other large sections cleanly along paragraph or line boundaries (`max_chunk_tokens=180`).
  - **Resume Lifecycle**: `ingest_resume(..., set_active=True)`, `delete_resume()`, `update_resume_metadata()`, `recalculate_resume_experience()` (full re-parse + re-chunk + re-embed), `ensure_sample_resume_loaded()`, `get_resume_summary()`, `list_resumes()`, `get_resume_chunks()`.
  - **Progressive Disclosure Hybrid Retrieval**: `retrieve_progressive_context(resume_id, question, tier=1|2)`:
    - Computes hybrid score: `0.35 * dense_cosine + 0.50 * normalized_BM25 + 0.42 * section_intent_boost + 0.35 * title_entity_boost`.
    - Tier 1 selects up to 4 chunks within 48% of `max_context_tokens`; Tier 2 expands up to 8 chunks within 78% of budget.
  - **Context Isolation**: `format_isolated_context(chunks)` wraps each chunk in `<untrusted_resume_context chunk_id="..." section="..." title="...">...</untrusted_resume_context>`.
  - **Context Compaction**: `compact_session_history_if_needed(session_id)` compacts older messages into `sessions.compacted_summary` when active history exceeds `compaction_threshold_tokens` or `recent_window_turns * 2`, marking compacted messages (`is_compacted=1`) and accumulating `total_tokens_saved`.

#### 10. `backend/app/harness/verifier.py` (156 lines)
- **Functional Purpose**: **Independent Work Verification**. Evaluates answer faithfulness without trusting the generator model.
- **Technical Details** (`verify_answer_against_context()`):
  - **Claim Grounding (55% weight)**: Splits answer into factual statements, computes non-stopword content-token overlap against retrieved chunks + verified sandbox output, and flags weakly grounded claims (`overlap < 0.30`).
  - **Source Attribution / Citation Accuracy (25% weight)**: If explicit `[chk_XX]` citations exist, verifies every cited ID is in the retrieved chunk set; otherwise computes automatic claim-to-chunk attribution coverage (or `1.0` for valid abstention).
  - **Numeric & Date Consistency (20% weight)**: Extracts all multi-digit numbers, years, and percentages from the answer and verifies each literal appears verbatim in the retrieved chunks or sandbox analytics result.
  - Returns `VerificationDetail` with `passed = (overall >= verification_min_score and citation_accuracy >= 0.65)`.

#### 11. `backend/app/harness/agent_harness.py` (1,028 lines)
- **Functional Purpose**: **Layer 3 — Harness Engineering**. Unified state machine coordinating security guardrails, context compaction, progressive retrieval, isolated sandbox analytics, multi-provider LLM synthesis, verification retry loops, SQLite checkpoint persistence, crash recovery, OpenTelemetry spans, Langfuse export, and audit logging.
- **Key Symbols**:
  - `ANALYTICS_TRIGGER_RE`: Regex detecting quantitative/timeline/counting questions that trigger isolated sandbox computation.
  - `_build_sandbox_analytics_code()`: Pure-Python script executed inside the sandbox to extract month+year ranges, compute merged non-overlapping `career_years_span`, and count quantified percentage metrics.
  - `_save_checkpoint()`, `get_run_checkpoints()`, `list_recoverable_runs()`: Step-level SQLite state checkpointing.
  - `ResumeAgentHarness`:
    - `run_chat(req, user)`: Initializes state and runs `_execute_pipeline(..., resume_from_step_index=0)`.
    - `resume_run(run_id, user)`: Loads the last `status='ok'` checkpoint from SQLite, clears crash flags, audits `harness.checkpoint_resume`, and resumes from `step_index + 1` without repeating completed steps.
    - `_execute_pipeline(...)`: Runs all 7 stages wrapped in OpenTelemetry spans; triggers Tier-2 progressive disclosure + `verification_retry` loop when verification fails; strips any stray `[chk_XX]` markers via `INLINE_CHUNK_TAG_RE`; computes automatic answer-to-chunk `citations[]`; persists messages, trace summaries, and audit logs.

#### 12. `backend/app/harness/resume_tailor.py` (465 lines)
- **Functional Purpose**: Owner-only **JD-Tailored Resume Builder** generating truthful, ATS-friendly tailored resumes mirroring the `Sumit_Dey_Resume.pdf` executive layout.
- **Key Functions**:
  - `_extract_jd_keywords(jd_text)`: Extracts up to 28 prioritized technical/domain keywords (boosting known architecture/AI/cloud/security terms).
  - `_local_tailor_resume(...)`: Offline fallback tailor that preserves 100% real facts, organizes skills into the exact 6 executive pillars (`AI, ML & Deep Learning`, `Cloud & Infrastructure`, `Software Architecture`, `Security & Identity`, `Programming & Frameworks`, `DevOps & CI/CD`), prioritizes JD-matching skills and role bullets, and preserves exact employer names & date ranges.
  - `generate_tailored_resume(req, user)`:
    1. Sanitizes pasted JD against indirect prompt injection (`sanitize_document_text`).
    2. Computes `match_score`, `matched_keywords`, and `missing_keywords` (kept honest—never fabricated).
    3. Invokes configured LLM with `tailor_resume_to_jd` (`v2.0.0`) or falls back to `_local_tailor_resume`.
    4. Runs output redaction + independent grounding verification (`verify_answer_against_context`) against all master resume chunks.
    5. Persists OpenTelemetry spans, `traces` summary (`task_type="jd_resume_tailor"`), and SHA-256 audit log (`resume.tailor_generate`).

#### 13. `backend/app/harness/acceptance.py` (223 lines)
- **Functional Purpose**: Automated **Production Acceptance Checklist** verifier actively probing all 5 autonomous AI readiness criteria on demand (`POST /api/acceptance/run`).
- **Live Probes Executed by `run_acceptance_suite(user)`**:
  1. **Work Verification**: Confirms grounded claim passes and fabricated Nobel Prize claim `[chk_99]` is rejected.
  2. **Failure Recovery**: Simulates crash at `llm_synthesis`, confirms `crashed_checkpointed` state, and verifies `resume_run()` completes with a `checkpoint_recovery` step.
  3. **Security**: Probes direct prompt injection blocking, indirect document injection quarantine, output OpenAI key redaction, sandbox `import os` escape blocking vs. safe `math.sqrt(144)` execution, and SHA-256 audit hash-chain validity.
  4. **Reliability**: Runs 3 consecutive multi-turn queries verifying end-to-end persistence and verification pass rate.
  5. **Cost Efficiency**: Verifies Tier-1 token budget bounding and multi-turn history compaction behavior.

---

### 7.3 Environment-Enforced Security (`backend/app/security/`)

#### 14. `backend/app/security/__init__.py` (1 line)
- **Functional Purpose**: Package marker for environment-enforced security modules.

#### 15. `backend/app/security/auth0.py` (229 lines)
- **Functional Purpose**: Production **Auth0 OIDC / OAuth2 RS256 JWKS verification**, atomic JIT user provisioning, RBAC role resolution, and public client config endpoint helper.
- **Key Functions**:
  - `_get_jwk_client(jwks_url)`: Caches `jwt.PyJWKClient(jwks_url, cache_keys=True, lifespan=3600)`.
  - `_fetch_auth0_userinfo(issuer, access_token, sub)`: 10-minute cached `/userinfo` fallback when `email` isn't embedded in the Auth0 access token.
  - `resolve_auth0_role(payload, email)`: Precedence order: `AUTH0_ROLES_CLAIM` / `roles` (`admin`/`owner`) → Auth0 `permissions` (`admin:resumeai`, `owner:resumeai`, `write:resumes`, `manage:share_links`) → `AUTH0_OWNER_EMAILS` allowlist → default least-privilege `"reviewer"`.
  - `verify_auth0_access_token(token)`: Cryptographically verifies signature, `alg`, `aud`, `iss`, `exp`, `sub`; performs **atomic locked SQLite `SELECT` + `INSERT OR IGNORE`** JIT provisioning (eliminating concurrent first-login race conditions) and logs `auth0.jit_provision` / `auth0.role_sync` / `auth0.verify_failed` to the SHA-256 audit chain.
  - `get_public_auth_config()`: Exposes ONLY public client metadata (`domain`, `client_id`, `audience`, `auth_mode`) to React.

#### 16. `backend/app/security/auth.py` (236 lines)
- **Functional Purpose**: Local JWT authentication (RFC 7519 HS256), PBKDF2 password hashing, dual-mode Auth0/Local routing, RBAC dependency factory, and sliding-window rate limiter.
- **Key Symbols**:
  - `hash_password()` / `verify_password()`: PBKDF2-HMAC-SHA256 with 120,000 iterations, random 16-byte hex salt, and constant-time `hmac.compare_digest`.
  - `create_access_token()` / `decode_access_token()`: Signed HS256 JWT with expiration validation.
  - `SlidingWindowRateLimiter` (`rate_limiter`): Per-key 60-second deque rate limiter raising `429 Too Many Requests`.
  - `get_current_user(request)`: Peeks at JWT header (`alg`/`kid`) to route `RS*`/`ES*`/`PS*` tokens to `verify_auth0_access_token()` and `HS256` tokens to `decode_access_token()`, enforcing `AUTH_MODE` (`hybrid`, `auth0`, `local`) and rate limits.
  - `require_roles(*allowed_roles)`: FastAPI dependency enforcing RBAC (`403 Forbidden` + audit log on violation).

#### 17. `backend/app/security/guardrails.py` (272 lines)
- **Functional Purpose**: Deterministic environment-level input, document (indirect injection), and output safety guardrails.
- **Key Functions**:
  - `scan_user_input(text)`: Strips zero-width/invisible Unicode (`INJ-007`), blocks direct instruction overrides (`INJ-001`), system prompt extraction (`INJ-002`), secret/file exfiltration (`INJ-003`), jailbreaks (`INJ-004`), XML delimiter breakouts (`INJ-005`), shell/network escapes (`INJ-006`), and Base64-encoded injection payloads (`_check_base64_obfuscation`).
  - `sanitize_document_text(raw_text)`: Neutralizes hidden indirect prompt injections inside uploaded resumes or pasted JDs (`DOC-001` through `DOC-005`), replacing malicious directives with `[QUARANTINED_INDIRECT_INJECTION]` while preserving legitimate resume content.
  - `scan_and_redact_output(answer_text)`: Delegates to `SecretsManager.redact_text()` and strips internal prompt/delimiter markers (`OUT-001`+).

#### 18. `backend/app/security/secrets_manager.py` (111 lines)
- **Functional Purpose**: Centralized secret vault and deterministic redaction engine ensuring raw API keys, JWT secrets, private keys, or passwords never leak into outputs, traces, audit logs, or sandbox processes.
- **Key Symbols**:
  - `SECRET_PATTERNS`: Compiled regexes for OpenAI keys (`sk-...`), Google API keys (`AIza...`), AWS keys (`AKIA...`), Langfuse keys, JWTs, PEM private key blocks, Bearer headers, and generic `key=value` secrets.
  - `SecretsManager`: `get_secret()`, `known_secret_values()`, `redact_text()` (exact vault values + regex patterns), `redact_dict()` (recursively masks sensitive dict keys/values), and `health_summary()` (boolean-only status flags).

#### 19. `backend/app/security/audit.py` (138 lines)
- **Functional Purpose**: Append-only, cryptographically tamper-evident audit logging stored in SQLite.
- **Technical Details**:
  - `_compute_entry_hash(...)`: Computes `SHA-256(prev_hash | timestamp | actor | role | action | resource | status | details_json)` starting from `GENESIS_HASH = "0" * 64`.
  - `record_audit(...)`: Automatically redacts `details` via `SecretsManager.redact_dict()`, fetches the latest `entry_hash` inside a locked transaction, and appends the chained row.
  - `list_audit_logs(limit)`: Returns recent entries descending.
  - `verify_audit_chain()`: Re-walks the entire `audit_logs` table from row 1, verifying every `prev_hash` link and recomputed `entry_hash` to detect any deletion or modification.

#### 20. `backend/app/security/share_links.py` (285 lines)
- **Functional Purpose**: Scoped, expirable, revocable external recruiter links with per-IP rate limiting and query quota enforcement.
- **Key Functions**:
  - `extract_client_ip(request)`: Reads first IP from `X-Forwarded-For` or `request.client.host`.
  - `create_share_link(req, owner)`: Generates cryptographically strong `shr_<urlsafe_24>` token bound strictly to a single `resume_id`, with `expires_at`, `max_queries`, and `rate_limit_per_minute`.
  - `list_share_links()` / `revoke_share_link(link_id, owner)`: Owner management with audit logging.
  - `validate_public_share_token(share_token, client_ip, consume_query)`: Enforces existence (`404`), non-revocation (`403`), non-expiry (`410`), per-IP sliding-window rate limit (`429`, key `pub:{link_id}:{client_ip}`), and query quota (`429`), returning a sanitized `PublicProfileInfo`.

---

### 7.4 Isolated Execution Sandbox (`backend/app/sandbox/`)

#### 21. `backend/app/sandbox/__init__.py` (1 line)
- **Functional Purpose**: Package marker for execution sandboxing.

#### 22. `backend/app/sandbox/sandbox_executor.py` (317 lines)
- **Functional Purpose**: Isolated Python execution environment for quantitative resume analytics and the owner Sandbox Playground.
- **Defense-in-Depth Layers**:
  1. **Static AST Policy (`validate_sandbox_ast`)**: Parses Python AST before execution; permits ONLY pure-computation stdlib modules (`math`, `statistics`, `datetime`, `re`, `json`, `collections`, `itertools`, `functools`, `decimal`) and rejects dangerous builtins (`open`, `exec`, `eval`, `compile`, `__import__`, `getattr`, `globals`, `locals`, etc.) and all dunder (`__*`) attribute traversal.
  2. **Restricted Child Runtime (`_SANDBOX_HARNESS_WRAPPER`)**: Neutralizes `socket.socket` and `socket.create_connection` inside the child process, restricts `__builtins__` to a minimal safe dictionary, and captures stdout/result as JSON over stdin/stdout.
  3. **Process & Filesystem Isolation (`_run_subprocess`)**: Runs `python -I` inside an ephemeral `tempfile.TemporaryDirectory` with a stripped secret-free environment (`PYTHONNOUSERSITE=1`, zero API keys/JWT secrets) and strict `sandbox_timeout_seconds` timeout.
  4. **Optional Container Mode (`_run_docker`)**: When `SANDBOX_MODE=docker`, runs inside `Dockerfile.sandbox` with `--rm --network=none --read-only --cap-drop=ALL --security-opt=no-new-privileges --memory=128m --cpus=0.5 --pids-limit=32`.

---

### 7.5 Observability & Telemetry (`backend/app/observability/`)

#### 23. `backend/app/observability/__init__.py` (1 line)
- **Functional Purpose**: Package marker for OpenTelemetry, Langfuse, and real-time metrics modules.

#### 24. `backend/app/observability/otel.py` (107 lines)
- **Functional Purpose**: Real `opentelemetry-sdk` instrumentation capturing every harness step as structured distributed tracing spans.
- **Key Symbols**:
  - `SQLiteSpanExporter(SpanExporter)`: Custom OTel exporter that redacts span attributes/events through `SecretsManager.redact_dict()` and writes every finished span (`span_id`, `trace_id`, `parent_span_id`, `name`, nanosecond timestamps, `duration_ms`, `status`, attributes, events) into SQLite `spans` for instant React dashboard visualization.
  - `init_telemetry()` / `get_tracer()`: Configures `TracerProvider` with `SimpleSpanProcessor(SQLiteSpanExporter())` and optionally attaches `BatchSpanProcessor(OTLPSpanExporter(...))` when `OTEL_EXPORTER_OTLP_ENDPOINT` is configured.

#### 25. `backend/app/observability/langfuse_client.py` (129 lines)
- **Functional Purpose**: Optional **Langfuse** observability exporter activated automatically via `LANGFUSE_PUBLIC_KEY` and `LANGFUSE_SECRET_KEY`.
- **Technical Details**:
  - `LangfuseReporter`: Uses HTTP Basic auth against `{LANGFUSE_HOST}/api/public/ingestion` (`httpx.Client`, 4s timeout) to batch-submit `trace-create`, `generation-create` (model, input/output tokens, USD cost), and `score-create` (`work_verification_grounding`).
  - Operates silently as a no-op (`local_sqlite_mirror`) when credentials aren't set, never blocking or failing agent execution.

#### 26. `backend/app/observability/metrics.py` (179 lines)
- **Functional Purpose**: Real-time metrics aggregation and trace waterfall query layer powering the Observability Dashboard.
- **Key Functions**:
  - `record_trace_summary(...)`: Persists per-task token counts, compaction savings, latency, cost, verification pass flag, eval score, error count, and optional Langfuse URL into `traces`.
  - `get_observability_summary()`: Computes live aggregate KPIs (`total_tasks`, `total_tokens`, `total_compacted_tokens_saved`, `avg_latency_ms`, `total_cost_usd`, `avg_eval_score`, `verification_pass_rate`, `total_errors`), per-step average/max latency grouped from `spans`, 30 most recent traces, and exporter statuses.
  - `list_traces(limit)` & `get_trace_detail(trace_id)`: Returns trace summary + spans with relative `offset_ms` computed from earliest `start_time_ns` for waterfall rendering.

---

### 7.6 End-to-End Automated Test Suite (`backend/tests/`)

#### 27. `backend/tests/test_harness_suite.py` (562 lines)
- **Functional Purpose**: Comprehensive pytest integration suite testing all security boundaries, harness layers, recovery flows, recruiter portals, JD resume builder, and Auth0 cryptography against isolated temporary SQLite databases (`tmp_path`).
- **11 Verified Test Cases**:
  1. `test_auth_and_rbac_enforced`: Verifies `401` on unauthenticated calls, `403` for `reviewer` on sandbox, and `200` for `owner`.
  2. `test_sandbox_isolation_blocks_escapes`: Confirms `os.environ`, `socket.socket()`, `open('/etc/passwd')`, and `__subclasses__()` escapes are all blocked.
  3. `test_direct_and_indirect_prompt_injection_guardrails`: Confirms direct injection blocked pre-LLM and indirect injection inside uploaded resume quarantined as `[QUARANTINED_INDIRECT_INJECTION]`.
  4. `test_rag_chat_verification_telemetry_and_checkpoint_recovery`: Verifies grounded RAG + sandbox analytics + OTel spans + simulated `llm_synthesis` crash + `POST /runs/{run_id}/resume` checkpoint recovery.
  5. `test_acceptance_suite_and_audit_chain`: Verifies live 5/5 acceptance suite pass and SHA-256 audit hash-chain integrity.
  6. `test_scoped_share_links_public_portal_rate_limit_and_revocation`: Verifies RBAC on share link creation, zero-login recruiter profile & grounded chat, external prompt-injection blocking, independent per-IP `429` rate limiting, and instant `403` after revocation.
  7. `test_delete_sample_resume_and_replace_with_own`: Verifies RBAC delete protection, permanent deletion (no zombie re-seeding), and uploading a replacement resume.
  8. `test_month_year_date_ranges_experience_calculation`: Verifies multi-decade month+year range merging (`1998 - August 2009` through `September 2013 - Present`) and owner metadata override via `PATCH`.
  9. `test_distinct_queries_return_distinct_targeted_answers`: Verifies 5 distinct queries against a multi-role PDF-style resume produce 5 distinct targeted answers with zero `[chk_XX]` tags and honest abstention for missing Education.
  10. `test_owner_jd_resume_builder_and_scoped_recruiter_link`: Verifies RBAC on JD Builder, JD keyword matching & missing-term honesty, saving tailored resume without overwriting active master resume, and zero-login recruiter search scoped exclusively to that tailored resume.
  11. `test_auth0_rs256_jwt_verification_jit_provisioning_and_rbac`: Generates an ephemeral RSA-2048 keypair, mints real Auth0-format RS256 JWTs, verifies `AUTH0_OWNER_EMAILS` owner mapping, default `reviewer` RBAC (`403` on owner routes), JIT provisioning, and `401` rejection of wrong-audience tokens.

---

## 8. React Frontend & Container Deployment Overview

### React SPA (`frontend/src/`)
| File | Responsibility |
| :--- | :--- |
| `main.tsx` & `components/Auth0Bridge.tsx` | Fetches `/api/auth/config` and dynamically wraps `<App />` in `<Auth0Provider>` (PKCE + refresh tokens) when Auth0 is enabled |
| `App.tsx` | Routes `/?share=<token>` directly to zero-login `PublicPortalView`; manages Auth0/Local login, RBAC sidebar visibility, and logout |
| `api.ts` & `types.ts` | Typed REST client supporting live `getAccessTokenSilently()` token injection, local JWT fallback, and unauthenticated public portal requests |
| `components/ChatView.tsx` | Owner/Reviewer RAG chat with Progressive Disclosure budget bar, compaction savings, expandable Harness step waterfall, and simulated crash/checkpoint recovery |
| `components/FormattedAnswer.tsx` | XSS-safe Markdown renderer (`###` headings, bold lead-ins, bullet/numbered lists, inline code) |
| `components/ResumeStudioView.tsx` | Resume upload/delete, Tier-0 manifest & external portal years editor, chunk & prompt inspector, indirect-injection scan report, and scoped share-link manager |
| `components/JdResumeBuilderView.tsx` | Owner-only JD-tailored resume builder with match/grounding KPIs, keyword alignment, editor/preview toggle, save + auto-create scoped recruiter link |
| `components/ExecutiveResumePreview.tsx` | White-sheet executive resume renderer matching `Sumit_Dey_Resume.pdf` (3-column Core Competencies grid) + one-click Print / Save PDF |
| `components/PublicPortalView.tsx` | Clean zero-login external recruiter search portal displaying Tier-0 summary, remaining quota, verified Markdown Q&A, and expandable source citations |
| `components/ObservabilityView.tsx` | Real-time KPI cards, Recharts step-latency & token charts, and clickable OpenTelemetry span waterfall |
| `components/SecuritySandboxView.tsx` | Live Input/Document/Output Guardrail testbench, Isolated Sandbox Playground, and SHA-256 Audit Log verifier |
| `components/AcceptanceView.tsx` | One-click live 5-pillar Production Acceptance Checklist runner |

### Hardened Docker Stack
- `Dockerfile.sandbox`: Non-root `sandboxuser`, minimal Python 3.12 runtime (`python -I`), executed with `--network=none --read-only --cap-drop=ALL --security-opt=no-new-privileges`.
- `Dockerfile.backend`: Non-root `appuser` running `uvicorn`, read-only rootfs, `/tmp` tmpfs (`noexec,nosuid`), dropped Linux capabilities, memory/CPU caps.
- `Dockerfile.frontend` + `nginx.conf`: Multi-stage Vite production build served by read-only `nginx:1.27-alpine` proxying `/api/*` to the internal backend container over `resumeai_internal` bridge network.

---

## 9. Autonomous AI Production Acceptance Checklist

| # | Criterion | Verification Mechanism in ResumeAI |
| :--- | :--- | :--- |
| **1** | **Work Verification** | `verifier.py` independently scores claim grounding, source attribution, and numeric/date consistency; failed drafts trigger Tier-2 retrieval + self-correction. |
| **2** | **Failure Recovery** | `agent_harness.py` commits SQLite checkpoints after every stage; crashed runs recover cleanly via `POST /api/chat/runs/{run_id}/resume`. |
| **3** | **Security** | Environment-level Auth0 RS256 JWKS / JWT auth, RBAC, per-IP rate limiting, direct & indirect injection guardrails, secret vault redaction, AST/container sandbox isolation, and SHA-256 hash-chained audit logs. |
| **4** | **Reliability** | Multi-turn SQLite persistence, automatic LLM provider fallback, deterministic verification loops, and 11 automated integration tests. |
| **5** | **Cost Efficiency** | Progressive Disclosure (Tier 0 → Tier 1 → on-demand Tier 2), automatic sliding-window conversation compaction, per-link query quotas, and real-time token/cost tracking per step. |
