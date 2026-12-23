# ResumeAI — Autonomous Resume RAG Application Agent Harness

A production-grade Resume RAG Application Agent built with **React (TypeScript + Vite + Tailwind CSS)** and **FastAPI (Python 3.12)** that answers profile questions grounded strictly in your resume while implementing the complete three-layer AI engineering stack, environment-level security, isolated sandboxing, Auth0 OIDC authentication, and OpenTelemetry + Langfuse observability.

> For full system architecture diagrams (Mermaid), data models, REST API reference, and a file-by-file functional & technical breakdown of every Python module, see **[ARCHITECTURE.md](ARCHITECTURE.md)**.

## Architecture: Layered Engineering Disciplines

1. **Prompt Engineering** (`backend/app/harness/prompt_engine.py`)
   - Versioned prompt template registry (`rag_profile_answer`, `context_compaction`, `verification_retry`) enforcing strict inline `[chunk_id]` citations and untrusted-data boundaries.
2. **Context Engineering** (`backend/app/harness/context_engine.py`)
   - Parses **PDF, DOCX, TXT, and Markdown** resumes into typed sections and granular hybrid-indexed chunks (Dense Embeddings + BM25 + Intent Section Routing).
   - **Progressive Disclosure & Context Isolation**:
     - *Tier 0*: Compact candidate manifest & section catalog (~120 tokens).
     - *Tier 1*: Strictly budgeted top-K hybrid retrieval wrapped in `<untrusted_resume_context chunk_id="...">` isolation tags.
     - *Tier 2*: Automatic on-demand context expansion triggered only when Work Verification detects weak grounding.
   - **Context Compaction & Summarization**: Automatically condenses older multi-turn history into rolling factual memory once past token/turn thresholds, tracking exact tokens saved.
3. **Harness Engineering** (`backend/app/harness/agent_harness.py`, `verifier.py`, `acceptance.py`)
   - 7-stage checkpointed state machine with SQLite state persistence after every step (`input_guardrail` → `context_compaction` → `progressive_retrieval` → `sandbox_analytics` → `llm_synthesis` → `work_verification` → `output_guardrail`).
   - **Independent Work Verification**: Checks every claim, citation ID, and numeric/date literal against retrieved resume chunks + sandbox analytics, triggering Tier-2 self-correction if below threshold.
   - **Failure Recovery**: Supports simulated mid-run crashes (`simulate_crash_at_step`) and one-click resume from the last committed SQLite checkpoint (`POST /api/chat/runs/{run_id}/resume`).

## Execution Environment, AI Safety & Observability

- **Execution Environment & Sandboxing** (`backend/app/sandbox/sandbox_executor.py`, `Dockerfile.sandbox`, `docker-compose.yml`):
  - AST policy allowlist (blocks `os`, `subprocess`, `socket`, `open`, `eval`, `exec`, dunder traversal), secret-free child environment, ephemeral temp workdir, socket disabling, timeout limits, plus hardened non-root read-only Docker container manifests (`--cap-drop=ALL`, `--network=none`, `no-new-privileges`).
- **AI Safety & Security** (`backend/app/security/`):
  - **Authentication & Authorization**: Signed HS256 JWT tokens, PBKDF2-SHA256 passwords, RBAC (`owner` vs. `reviewer`), sliding-window rate limiter.
  - **Input, Document & Output Guardrails**: Blocks direct prompt injections & obfuscated Base64 payloads, quarantines hidden **indirect prompt injections** inside uploaded resumes before indexing, and redacts secret patterns / internal delimiters from outputs.
  - **Secret Management & Audit Logs**: Vault-backed secret redaction and append-only SHA-256 hash-chained audit logs with cryptographic chain verification.
- **Observability** (`backend/app/observability/`):
  - Real `opentelemetry-sdk` tracing with a local SQLite span mirror + optional OTLP HTTP export (`OTEL_EXPORTER_OTLP_ENDPOINT`) + optional **Langfuse** trace/generation/score export (`LANGFUSE_PUBLIC_KEY`, `LANGFUSE_SECRET_KEY`).
  - Real-time React Dashboard tracking **total token consumption, compacted tokens saved, latency per step, error counts, evaluation scores, and total cost per task**.

## Quick Start (Local Development)

### 1. Configure Environment (Optional)

Copy `.env.example` to `.env` if you want to connect OpenAI, Google Gemini, Ollama, OTLP, or Langfuse. **Works immediately with zero API keys** using the built-in local offline RAG synthesizer & semantic embedder!

```powershell
Copy-Item .env.example .env
```

### 2. Start the Backend (FastAPI)

```powershell
cd backend
uv sync --python 3.12 --extra dev
uv run uvicorn app.main:app --reload --port 8000
```

### 3. Start the Frontend (React + Vite)

```powershell
cd frontend
npm install
npm run dev
```

Open **http://localhost:5173** and sign in with the built-in demo RBAC accounts:
- **Owner** (`owner` / `resumeai-owner-pass`): Full access (upload resumes, create/revoke external share links, run sandbox, chat, audit, acceptance suite)
- **Reviewer** (`reviewer` / `resumeai-reviewer-pass`): Read-only profile Q&A, traces, and guardrails

### 4. Configure Auth0 Authentication (OIDC / RS256 JWKS)

ResumeAI supports **Auth0 Universal Login** (`@auth0/auth0-react` with PKCE) and backend **RS256 JWKS JWT verification** (`PyJWT[crypto]`):

1. In the **Auth0 Dashboard**:
   - Create a **Single Page Application (SPA)** and set:
     - **Allowed Callback URLs**: `http://localhost:5173`
     - **Allowed Logout URLs**: `http://localhost:5173`
     - **Allowed Web Origins**: `http://localhost:5173`
   - Create an **API** (e.g. Identifier / Audience: `https://api.resumeai.local`, Signing Algorithm: `RS256`).
2. Add your Auth0 values to `C:\Work\Sumit\ResumeAI\.env`:
   ```env
   AUTH_MODE=hybrid              # or "auth0" to disable local password login completely
   AUTH0_DOMAIN=your-tenant.us.auth0.com
   AUTH0_CLIENT_ID=your_spa_client_id
   AUTH0_AUDIENCE=https://api.resumeai.local
   AUTH0_ROLES_CLAIM=https://resumeai.app/roles
   AUTH0_OWNER_EMAILS=you@example.com
   ```
3. Restart the backend (`uvicorn`). The React login page automatically loads `/api/auth/config` and activates **Continue with Auth0 (OIDC / SSO)**.
   - Users matching `AUTH0_OWNER_EMAILS`, Auth0 role `owner`/`admin` in `AUTH0_ROLES_CLAIM`, or API permission `owner:resumeai` receive full **Owner** privileges; other Auth0 users receive least-privilege **Reviewer** access.
   - External recruiter share links (`/?share=shr_...`) remain zero-login and scoped strictly to their assigned resume.

### 5. Share With External Users (Zero-Login Recruiter Search Portal)

1. Sign in as **Owner** and open **Resume & Context Studio**.
2. Under **External Recruiter Share Links**, enter a label (e.g., `"Acme Corp Hiring Manager"`), expiry days, max queries, and per-IP rate limit, then click **Create Link**.
3. Click **Copy URL** (e.g., `http://localhost:5173/?share=shr_...`) or **Open Portal** to preview.
4. External visitors can search the candidate's resume immediately **without signing in**—protected by per-IP rate limiting, query quotas, input/output guardrails, independent work verification, and SHA-256 audit logging—and you can **Revoke** any link with one click.

## Docker Deployment

```powershell
docker compose build
docker compose up -d
```

Open **http://localhost:3000**.

## Running Tests

```powershell
cd backend
uv run pytest -v
```
