# TASKS.md — Production Task Tracker

Product specification: `plan.md` · Engineering rules: `CLAUDE.md` · Decisions log: `DECISIONS.md` (created in T0.6)

This file is the single source of truth for implementation progress. Update it at the end of every task (CLAUDE.md, "Development Continuity and Task Discipline").

## How to use this file

**Status markers**

| Marker | Meaning |
|---|---|
| `[ ]` | TODO |
| `[~]` | IN PROGRESS |
| `[x]` | COMPLETE: implementation exists, required tests pass, edge cases handled, docs updated |
| `[/]` | PARTIALLY COMPLETE: add a note saying what is missing |
| `[!]` | BLOCKED: add a note saying what it is blocked on (usually a credential or approval) |

**Rules**

- Work top to bottom inside a phase. Don't start a phase until the previous phase gate passes (plan §23: "Do not proceed until the foundation works").
- Every task lists its dependencies (`deps`) and a **Done when** condition. A task is not complete until that condition is verified.
- Don't create files that a task doesn't need. The paths below are targets, not a scaffold to generate up front (CLAUDE.md §3, §22).
- When a task is finished, append a one-line note: date, tests run, result.

**Phase gate (run before closing every phase)**

```bash
uv run ruff check .
uv run ruff format --check .
uv run mypy app/
uv run pytest -q
```

Plus a dead-code review (unused imports, functions, classes, dependencies, unreachable branches) and a phase report as described in CLAUDE.md §21 step 7.

---

## Current state (2026-12-04)

- Phase 0 is complete and pushed to https://github.com/Frogdmonk/LinkedIn-automation with CI green. `.env.example` is deferred to T2.1 by design.
- Phase 1 is complete: decisions D-004 to D-013 and `docs/ARCHITECTURE.md`.
- **Phase 2 complete** (gate passed). The schema is live on Supabase, with repositories for research, creators and usage.
- **Phase 3 complete** (gate passed). The LLM gateway works, with Groq as primary and OpenRouter as fallback, both verified live.
- **Phase 4 complete** (gate passed). Research, creator research (D-017), retention and content patterns are all live.
- **Phase 5 complete** (gate passed). The LangGraph workflow, checkpoints, slot claiming and the ledger work and are tested.
- **Phase 6 complete** (gate passed). The image engine works, upgraded to the D-020 visual content engine: ten formats, portrait default, quality gate with correction, Openverse photos and a deterministic fallback.
- **Phase 7 gate partially passed** (D-021). The morning and evening live runs produced two validated drafts on distinct topics, with sources and image candidates, now awaiting approval. The deterministic evaluation passes. The live evaluation baseline (T7.10) is pending, because Groq's daily token cap was exhausted on 2026-12-04.
- **Phase 8 gate partially passed** (D-022). All seven pages and the approval service work and are tested. Remaining: the reviewer's manual checklist (T8.11), regenerate and change topic (T8.12), and the Google OAuth client for deployment.
- Next: Phase 9, LinkedIn publishing.
- Credentials: Supabase, Groq and OpenRouter are all configured and verified live.

---

## Phase 0 — Repository bootstrap

- [x] **T0.1 — Initialise git and normalise filenames** · deps: none
  - `git init`. Rename `Plan.md` → `plan.md` and `claude.md` → `CLAUDE.md`. Both documents refer to each other by these names, and Linux CI runners are case-sensitive.
  - Done when: the repository is initialised and every cross-reference resolves.
  - 2026-12-04: `git init -b main`; both files renamed.
- [x] **T0.2 — `.gitignore` and `.env.example`** · deps: T0.1
  - Ignore `.env*` (except `.env.example`), `__pycache__`, `.venv`, `.mypy_cache`, `.ruff_cache`, `.pytest_cache`, coverage output, local artefacts and `.streamlit/secrets.toml`.
  - `.env.example` lists only variables that code actually reads. Add each variable when the code that uses it lands (CLAUDE.md §3: no unused environment variables).
  - Done when: `git status` shows no secrets or caches.
  - 2026-12-04: `.gitignore` done. `tests/test_repository_hygiene.py` checks via `git check-ignore` that secret files are ignored and `.env.example` is not. `.env.example` was added with T2.1 and lists only variables that `app/core/config.py` reads.
- [x] **T0.3 — `pyproject.toml` and `uv.lock`** · deps: T0.1
  - Python `>=3.12`. Add runtime dependencies phase by phase, not all at once. Keep dev dependencies (`pytest`, `pytest-asyncio` if needed, `respx`, `coverage`, `ruff`, `mypy`) in a separate group.
  - Verify that LangGraph, LangChain-core, the Groq integration, Pydantic v2, the Supabase SDK and Streamlit are mutually compatible before pinning (plan §3).
  - Done when: `uv sync` succeeds from a clean checkout and `uv.lock` is committed.
  - 2026-12-04: Python pinned to 3.12 (D-002), `uv_build` backend with a flat `app/` layout, dev group: ruff 0.17.6, mypy 2.4.1, pytest 9.2.0, coverage 7.18.0, vulture 2.16 (D-003). `uv sync` and `uv lock --check` pass. There are no runtime dependencies yet; the compatibility check moves to the phases that add them (T2.1, T3.x, T5.x, T8.x). `pytest-asyncio` and `respx` are added when the first async or HTTP test needs them. The lockfile is committed with the first commit.
- [x] **T0.4 — Tooling configuration** · deps: T0.3
  - Ruff rules (including `F401`/`F841` unused code and `ERA` commented-out code), mypy in strict mode for `app/`, pytest markers `unit`, `integration`, `evaluation` and `live` (live tests are skipped unless explicitly enabled), and a coverage configuration.
  - Done when: the phase-gate commands run (green on an empty package).
  - 2026-12-04: Ruff also enforces no `print` (T20), no blind `except` (BLE), timezone-aware datetimes (DTZ) and bandit security rules (S). Pytest runs with `--strict-markers` and `-m "not live"`. Gate result: ruff check ✓, ruff format ✓, mypy ✓ (1 file), vulture ✓, pytest 5 passed.
- [x] **T0.5 — CI workflow for lint, types and tests** · deps: T0.4
  - `.github/workflows/ci.yml` runs on push and pull request with `permissions: contents: read` and **no secrets**. Plan §14 lists only five operational workflows, but this one is needed to verify the Definition of Done item "Automated tests pass". Record the justification in DECISIONS.md.
  - Done when: CI is green on the first push.
  - 2026-12-04: Workflow written. Actions pinned to commit SHAs (checkout v7.0.1, setup-uv v10.4.2), `persist-credentials: false`, a concurrency group, and a 10-minute timeout. The YAML parses. First push to `Frogdmonk/LinkedIn-automation` CI green, run 47270672625. History was later rewritten to remove co-author trailers; the bootstrap commit is now 0ed398d.
- [x] **T0.6 — Create `DECISIONS.md`** · deps: T0.1
  - Use an ADR-lite format: ID, date, context, decision, consequences. Phase 1 fills it.
  - Done when: the file exists with its template and the T0.5 entry.
  - 2026-12-04: Template plus D-001 (CI workflow), D-002 (Python 3.12) and D-003 (dev tooling).

**Phase 0 gate:** clean checkout → `uv sync` → phase gate is green locally and in CI.

---

## Phase 1 — Research and architecture (no application code)

Verify every external capability against official documentation. Don't invent API capabilities (plan §23, phase 1). Record limits with the date they were checked.

- [x] **T1.1 — Verify LangGraph** · deps: T0.6
  - Typed state, conditional edges, `interrupt` for human approval, `PostgresSaver` checkpointer (package, connection requirements, setup call), recursion and step limits.
  - 2026-12-04: see D-006 and D-007. langgraph 1.2.25, langgraph-checkpoint-postgres 3.2.1. The default `recursion_limit` is now 10,007, so we set it explicitly. Concurrent `setup()` has a known bug, and the pooler needs `prepare_threshold=None`.
- [x] **T1.2 — Verify Groq and OpenRouter**
  - Models endpoint, structured-output and JSON-mode support for each model, rate-limit headers, `Retry-After` behaviour, free-tier quotas, and which OpenRouter free models are currently available. Check whether either provider offers an embeddings endpoint (this determines T4.9).
  - 2026-12-04: see D-008 and D-009. The Groq Llama models are gone, so the default is `openai/gpt-oss-120b`. **Unverified:** Groq free-plan limits, visible only in the account. OpenRouter `:free` allows 50 requests/day, and its 200-with-error responses must be treated as failures.
- [x] **T1.3 — Verify Supabase**
  - Free-tier limits (database size, inactivity pause), direct Postgres connection string versus REST API, RPC functions for transactional writes, RLS, and pgvector availability.
  - 2026-12-04: see D-006. 500 MB database, pauses after ~7 idle days, no backups on Free. Direct connections are IPv6-only, so the session pooler is required. Use `sb_secret_` keys.
- [x] **T1.4 — Verify GitHub Actions**
  - Cron behaviour (UTC, delays, default branch only, schedules auto-disabled after 60 days without activity on public repos), concurrency groups, `timeout-minutes`, least-privilege `permissions`, and free minutes for private repos.
  - 2026-12-04: see D-005. The repository stays public (user decision), so a keep-alive step and encrypted backups are needed. "Activity" is not defined by GitHub.
- [x] **T1.5 — Verify Pexels and Unsplash**
  - Rate limits, attribution rules, Unsplash hotlinking requirement and `download_location` tracking, and permitted use on LinkedIn.
  - 2026-12-04: see D-011. Pexels is fine for LinkedIn. Unsplash's hotlinking rule conflicts with uploading to LinkedIn, so it is deferred.
- [x] **T1.6 — Verify LinkedIn Posts and Images APIs**
  - Which developer product is needed to post as a member (scope such as `w_member_social`), the OAuth flow, access-token lifetime, whether refresh tokens are available to this app tier, required versioning headers, the Images API upload flow (initialise → upload → image URN), accepted image formats (affects T6.5), and the post creation response containing the post ID.
  - Done when: the result is recorded as "available to us" or "requires approval we don't have".
  - 2026-12-04: see D-004 and D-013. **Available to us:** Share on LinkedIn and OIDC are self-serve. **Not available:** refresh tokens, so re-authorise every 60 days. **Unverified until the first live call:** whether a Share on LinkedIn app can use `/rest/posts`. ToU §3.1(26) led to the click-to-publish decision.
- [x] **T1.7 — Verify permitted research sources**
  - GitHub REST API (repository search and releases), Hugging Face Hub API, arXiv API, and RSS feeds from official AI labs and documentation. Record rate limits and terms of use. This defines what daily topic discovery can legally use without LinkedIn scraping.
  - 2026-12-04: see D-012. Six RSS feeds verified. Anthropic and Meta AI have no feed, so they are not scraped.
- [x] **T1.8 — Record the architecture decisions in `DECISIONS.md`** · deps: T1.1–T1.7
  - 2026-12-04: recorded D-004 to D-013, covering publishing, the public repository, database access, the graph, models, retrieval, dashboard auth, images and SVG rendering, research sources and LinkedIn. Deliberately deferred:
    - D-SIMILARITY: thresholds need evaluation data (T7.6).
    - D-LAYOUT: recorded only if a deviation happens.
    - D-INJECTION: the strategy is in ARCHITECTURE.md §7; prompt-level details come in T7.1.
- [x] **T1.9 — Write `docs/ARCHITECTURE.md`** · deps: T1.8
  - Layers, data flow, graph diagram, persistence, failure modes and free-tier budgets.
  - Done when: the document describes the design, every documented restriction is listed, and no unverified capability is claimed.
  - 2026-12-04: written, with implemented components marked ✅.

**Phase 1 gate:** every T1.x verification is recorded with its source link and the date it was checked. Any capability that isn't available (likely LinkedIn API access) is flagged in [External dependencies](#external-dependencies--credentials).

---

## Phase 2 — Foundation

- [x] **T2.1 — Core configuration** (`app/core/config.py`) · deps: T0.3
  - pydantic-settings, `SecretStr` for every key, a startup validation command that reports which features are configured without printing values, and settings grouped by feature so that missing optional credentials disable a feature instead of crashing the app.
  - Tests: missing required variable, missing optional variable (feature disabled), secrets absent from `repr`.
  - 2026-12-04 (follow-up): also rejects placeholder brackets or a bad `%` in the DB password, and a `SUPABASE_URL` / `SUPABASE_DB_URL` project mismatch (both mistakes happened during setup). 20 config tests.
  - 2026-12-04: pydantic-settings 2.16.4. Every credential is a `SecretStr` and optional, and missing credentials disable their feature. Format checks catch a publishable key used as the secret key, a non-postgres DB URL, a non-https Supabase URL and a non-`:free` OpenRouter model. `load_settings()` raises `ConfigurationError` with field names and reasons only; the input value and the pydantic cause are dropped so secrets can't leak. `scripts/check_config.py` reports feature status. 11 tests, 100% coverage. Live check: Groq key valid (D-014).
- [x] **T2.2 — Structured JSON logging** (`app/core/logging.py`) · deps: T2.1
  - JSON formatter, correlation and execution IDs via `contextvars`, and a redaction filter for tokens and keys.
  - Tests: output is valid JSON, secrets are redacted, the correlation ID propagates.
  - 2026-12-04: one JSON object per line with a UTC timestamp, plus `extra=` fields. `execution_context(workflow, execution_id)` binds the run ID and workflow through `contextvars`, and nested contexts reset correctly; passing an existing ID resumes a run. Redaction runs on the rendered line: exact configured secrets plus Groq, OpenRouter, Supabase-secret, JWT, Bearer and DSN-password patterns, including inside tracebacks. 13 tests, 100% coverage.
- [/] **T2.3 — Exceptions and constants** (`app/core/exceptions.py`, `app/core/constants.py`) · deps: none
  - A typed exception hierarchy (configuration, provider, rate-limit, validation, budget-exhausted, publishing-uncertain) plus user-safe error messages.
  - Constants include the scoring weights from plan §5 (`0.40/0.30/0.30`), §8 (research score) and §10 (100-point rubric).
  - 2026-12-04: `AppError` with a safe `user_message`, plus `UnsafeURLError` and `InvalidStatusTransitionError`. Further subclasses and `constants.py` are added together with the code that uses them (CLAUDE.md §3: no unused classes or constants).
- [/] **T2.4 — Security utilities** (`app/core/security.py`) · deps: T2.3
  - URL validation: scheme allowlist, host allowlist per integration, rejection of private, loopback and link-local IPs after DNS resolution, redirect re-validation, and response size limits. Also text-input sanitisation helpers.
  - Tests: SSRF cases (`127.0.0.1`, `169.254.169.254`, `[::1]`, DNS rebinding to a private address, a redirect to an internal address).
  - 2026-12-04: the shared httpx client (`app/core/http.py`: explicit timeouts, no implicit redirects) was built in Phase 3. Redirect re-validation and response size limits arrive with the safe fetch helper in T4.2, which is the first code to fetch user-supplied or third-party URLs.
  - 2026-12-04: `validate_outbound_url` is done, with 100% coverage. It covers loopback, private ranges, link-local and metadata addresses, CGNAT, multicast, IPv6, IPv4-mapped addresses, mixed DNS answers, numeric-host obfuscation and allowlist boundaries. **Remaining:** redirect re-validation and response size limits belong in the shared httpx fetch helper, which needs the httpx dependency pinned `<0.29` (D-006).
- [/] **T2.5 — Pydantic schemas** (`app/schemas/*.py`) · deps: T2.3
  - Creator, research source, research post (every engagement field nullable), content pattern, daily brief, generated post (matching the plan §5 JSON example), image and attribution, approval, publishing log, LLM usage, and workflow run.
  - Enums: `PostStatus` (the nine statuses), `ScheduledSlot`, `ProvenanceStatus`, `AccessMethod`, `SourceType`, `ContentFormat` (the ten formats).
  - Tests: valid and invalid payloads, null metrics stay null, hashtag count between 3 and 5.
  - 2026-12-04: done for research sources and posts (nullable metrics that need an observation time, validated URLs), creators (canonical profile URL, at least one category), the LLM usage ledger, and `PostStatus`. A drift-guard test checks 11 enums against the SQL CHECK lists. **Deferred to their phases** so no schema exists without a consumer: brief and generated post (T7.x), image (T6.x), approval (T8.10), publishing (T9.x), workflow run (T5.5).
- [x] **T2.6 — Post status state machine** · deps: T2.5 (only the enum was needed, so done ahead of the rest of T2.5)
  - A pure function for allowed transitions. Publishing requires `approved` or `scheduled` with a valid approval. Editing an approved post moves it back to `pending_review`.
  - Tests: every allowed and forbidden transition.
  - 2026-12-04: done in `app/schemas/post.py`. All 81 status pairs are tested. `published` is reachable only from `publishing`, and an uncertain outcome stays in `publishing` until reconciled. Approval-hash validity is checked by the approval service (T8.10).
- [x] **T2.7 — Hashing utilities** · deps: none
  - Content hash, normalised-text hash (Unicode NFKC, case and whitespace folding, URL stripping) and canonical URL normalisation (tracking parameters removed).
  - Tests: deterministic output and the normalisation edge cases.
  - 2026-12-04: done in `app/core/hashing.py`, 100% coverage.
- [x] **T2.8 — SQL migrations** (`app/database/migrations/`) · deps: T1.8, T2.5
  - All tables from plan §12 (`creators`, `research_sources`, `research_posts`, `content_patterns`, `daily_briefs`, `generated_posts`, `images`, `approvals`, `publishing_logs`, `llm_usage`), plus the tables the spec requires elsewhere but doesn't list:
    - `post_versions`: approval invalidation needs versioned text (plan §11).
    - `image_candidates`: several alternatives per post for the dashboard (plan §9).
    - `workflow_runs`: the execution ledger (plan §19).
    - `dead_letters`: unrecoverable jobs (plan §19).
    - `content_diversity_ledger`, or a view over `generated_posts`: topic, hook and structure repetition (plan §10).
    - `creator_categories`: a creator can belong to several categories.
  - Constraints:
    - Unique `(generation_date, scheduled_slot)` on briefs and posts. This stops the evening run from creating a second morning post.
    - Unique `content_hash` and `canonical_url` on research posts.
    - Unique `external_post_id` on publishing logs and a unique idempotency key per publish attempt.
    - Check constraints on statuses and score ranges.
    - Foreign keys everywhere.
  - Indexes for every dashboard query, plus a full-text-search GIN index on research content.
  - RLS enabled. Service role used server-side only.
  - Postgres RPC functions for the transactional operations chosen in D-DB.
  - The checkpointer schema is set up as LangGraph documents it.
  - Done when: the migrations apply cleanly to a fresh Supabase project and re-running them is a no-op.
  - 2026-12-04: `0001_initial_schema.sql` is applied to Supabase. It has 16 tables plus the `content_diversity_ledger` view, with RLS on every table and no policies. It enforces: dedup on four keys; nullable metrics that require an observation time; a unique `(date, slot)` brief; an append-only approvals trigger; one success per post and a unique idempotency key on publishing logs; provider and licence checks on images. `tests/integration/test_schema.py` checks every constraint against the live database inside a rolled-back schema. RPC functions are added with their services (T7.9, T8.10, T9.4). The checkpointer's `setup()` comes in Phase 5.
- [x] **T2.9 — Migration runner** (`scripts/migrate_database.py`) · deps: T2.8
  - Ordered, tracked in a `schema_migrations` table, run explicitly (never at app startup), with a dry-run mode.
  - 2026-12-04: `app/database/migrator.py`. Each migration runs in its own transaction and is recorded with a SHA-256 checksum. The runner rejects an applied migration that has been modified or is missing, and a new migration numbered behind an applied one. A Postgres advisory lock serialises runs, and a failed migration reports its SQLSTATE plus the server message (never connection text). Unit tests, and integration tests run in a rolled-back schema.
- [x] **T2.10 — Database client and repositories** (`app/database/client.py`, `app/database/repositories/`) · deps: T2.8
  - One client factory that is injected, never created inside agents (CLAUDE.md §6). Focused repositories (creators, research, posts and approvals, images, publishing, usage, runs) with pagination, bulk upsert and explicit column lists.
  - Tests: an integration test against a disposable database or local Supabase (marker `integration`), plus unit tests with the client mocked at the boundary.
  - 2026-12-04: `create_supabase_client()` (supabase 2.34.1 with httpx 0.28.1, `sb_secret_` key verified live), plus `ResearchRepository`, `CreatorRepository` and `UsageRepository`. A shared `execute()` turns PostgREST and httpx failures into `RepositoryError` or `DatabaseUnavailableError` and drops error `details`, which can echo row values. Post dedup uses Python sets within a batch plus the `insert_research_posts` RPC (`ON CONFLICT DO NOTHING` across all four unique keys, migration 0002). FTS search excludes sample rows by default. All queries are paginated and capped at 100 rows. Live integration tests clean up after themselves (verified: 0 rows left). Repositories for posts, approvals, publishing and runs come with their RPC-backed services (T5.5, T7.9, T8.10, T9.4).
  - Earlier: `connect_postgres()` is done. It uses the pooler-safe `prepare_threshold=None`, and connection failures raise `DatabaseUnavailableError` carrying only the class and SQLSTATE. The security requirement below is tested. **Remaining:** the Supabase SDK client (`supabase` with `httpx<0.29`) and the repositories.
  - **Security requirement (incident 2026-12-04):** psycopg connection errors can echo fragments of the password, for example in an `invalid percent-encoded token` message, and the log redactor only catches the full DSN. The client must catch `psycopg.Error` at the connection boundary and log or raise only the error class and SQLSTATE, never `str(exc)`. Add a test that feeds in a malformed DSN.
- [x] **T2.11 — `docs/DATABASE.md`** · deps: T2.8
  - Entity-relationship overview, constraints, indexes, RLS, retention policy and how to apply migrations.
  - 2026-12-04: written. The retention policy itself is defined in Phase 4.

**Phase 2 gate:** phase gate green, migrations applied to a real Supabase project, repository integration tests pass.

✅ **Phase 2 gate passed 2026-12-04:** 269 tests, 100% coverage, migrations 0001 and 0002 live, repository integration tests green against Supabase. Deliberate deferrals are noted under T2.3, T2.4 and T2.5.

---

## Phase 3 — LLM gateway

- [x] **T3.1 — Provider protocol** (`app/llm/base.py`) · deps: T2.5
  - Request and response models: messages, schema, `max_tokens`, timeout, task name; then text or parsed object, token counts, latency, provider and model.
- [x] **T3.2 — Groq provider** (in `app/llm/providers.py`, D-016) · deps: T3.1, T1.2
- [x] **T3.3 — OpenRouter provider** (in `app/llm/providers.py`, D-016) · deps: T3.1, T1.2
  - Each provider uses one shared, pooled HTTP client, maps errors to the typed exceptions, parses rate-limit headers, and handles models with and without native structured output (D-MODELS).
- [x] **T3.4 — Gateway** (`app/llm/gateway.py`) · deps: T3.2, T3.3
  - Primary and fallback selection from configuration.
  - On HTTP 429: honour `Retry-After`, then exponential backoff with jitter.
  - Bounded retries, never infinite.
  - Fallback only if the fallback budget allows.
  - Structured-output validation → bounded retry → controlled repair → recorded failure.
  - Per-task token limits.
  - Daily request and token budget enforcement; `BudgetExhausted` stops non-essential tasks only (plan §15).
- [x] **T3.5 — Usage tracker** (`app/llm/usage_tracker.py`) · deps: T3.4, T2.10
  - Write every call to `llm_usage` (provider, model, task, tokens, duration, status, estimated cost) and expose budget queries.
- [x] **T3.6 — Model availability and health check** · deps: T3.4
  - Validate configured model IDs against each provider's models endpoint before production runs. Used by `health_check.yml`.
- [x] **T3.7 — Test provider and gateway tests** · deps: T3.4
  - A deterministic fake provider used only in tests.
  - Tests: 429 with `Retry-After`, timeout, malformed JSON, schema violation then repair, primary failure → fallback, exhausted fallback budget, exhausted daily budget, no infinite loop.
  - One `live`-marked smoke test per provider, skipped in CI.

**Phase 3 gate:** gateway tests green. Live smoke tests run manually once per provider with the result recorded here, or marked `[!]` if credentials are pending.

✅ **Phase 3 gate passed 2026-12-04.** Notes:
- **Implementation:** one `OpenAICompatibleProvider` configured for Groq and OpenRouter (D-016).
  - Errors map to typed exceptions: 429 with `retry-after`; 5xx, timeouts and transport errors are retryable; 4xx is not; OpenRouter's 200-with-error body is handled.
  - Groq's remaining-token headers are parsed for pacing.
  - A reasoning-token allowance (1,024) is added to `max_tokens`.
- **Gateway:**
  - Order is Groq, then OpenRouter, skipping a provider whose daily budget or per-request token ceiling (Groq 6K, OpenRouter 32K) rules it out.
  - Retries: at most 3 attempts per provider, with exponential backoff and full jitter; `retry-after` is honoured up to 30s, beyond that it falls back.
  - Structured output goes through a strict JSON schema with inlined `$ref`s, every object closed and every field required (optional fields nullable). There is one repair attempt with validator feedback, and truncated output is treated as invalid.
  - If every provider is out of budget it raises `BudgetExhaustedError`; if the request is too large for all of them, `RequestTooLargeError`; otherwise `LLMUnavailableError`.
- **Budgets:** `UsageTracker` keeps daily budgets from 00:00 UTC (Groq 900, OpenRouter 45). Optional tasks stop at a 20% reserve. If the budget can't be determined because the database is down, it fails safe. A failed ledger write is logged and the call is still counted locally.
- **Health check:** `scripts/run_health_check.py` checks the database and each model: Groq's must be active; OpenRouter's must be `:free`, priced at 0 and support structured outputs. All healthy.
- **Tests:**
  - 319 unit tests (347 including integration), 100% coverage.
  - Live (`uv run pytest -m live tests/live`): 5 of 5 passed. Groq `openai/gpt-oss-120b` and OpenRouter `nvidia/nemotron-3.5-super-vl:free` both returned strict schema-valid output, including `minItems`, `maxItems` and nullable fields. Usage was persisted to Supabase and cleaned up.
- **Logging:** httpx and httpcore request logs are quietened to WARNING, because URLs can carry tokens.

---

## Phase 4 — Research engine

- [x] **T4.1 — Ingestion interface** (`app/research/ingestion.py`) · deps: T2.5, T2.10
  - One provider protocol: `fetch() -> Iterable[RawRecord]` with provenance. Every record carries source URL, collection method, timestamp, owner, permission status, freshness, metrics and retrieval status (plan §2.2).
  - 2026-12-04: `FetchContext` (http, now, since, limit, injectable resolver) plus the `ResearchProvider` protocol. Creator platforms have a parallel `CreatorPlatform` protocol (`app/research/creators/base.py`).
- [/] **T4.2 — Ingestion providers** · deps: T4.1, T1.7
  - CSV import, JSON import, manual URL submission (stores the URL as *discovered, not authorised*, with no fetching of LinkedIn content), user-pasted text, GitHub repositories and releases, Hugging Face models and datasets, arXiv papers, and allowlisted RSS feeds.
  - Each provider: SSRF-safe fetch, timeouts, rate limiting, and a retrieval fingerprint to skip unchanged sources.
  - 2026-12-04: Live and working: GitHub, Hugging Face, arXiv and RSS (6 feeds) through `safe_get` (SSRF checks on every redirect, size cap, `defusedxml` for untrusted XML). Creator posts come from Bluesky and dev.to (D-017). **Remaining:** CSV/JSON import, manual URL submission and user-pasted text, built with the dashboard import UI in T8.5, their first consumer. 2026-12-05: CSV/JSON import done (T8.5). **Remaining:** manual URL submission and user-pasted text.
- [x] **T4.3 — Validation and normalisation** (`app/research/normalization.py`) · deps: T4.1, T2.7
  - 2026-12-04: Done through the Pydantic schemas (validated URLs, aware datetimes, null metrics stay null, metrics need an observation time) and `canonicalize_url`. No separate module was needed (CLAUDE.md §22).
- [x] **T4.4 — Deduplication** (`app/research/deduplication.py`) · deps: T2.7
  - Source ID → canonical URL → content hash → normalised-text hash, backed by database unique constraints.
  - Tests: every dedup path, plus a 20,000-record batch processed with bounded memory.
  - 2026-12-04: In-batch dedup with sets (`dedupe_rows`) plus the `insert_research_posts` RPC (ON CONFLICT DO NOTHING across all 4 unique keys). Platform posts use `upsert_platform_posts`, which refreshes metrics on the platform ID. No separate module was needed.
- [x] **T4.5 — Creator import and relevance scoring** (`app/agents/creator_discovery.py`) · deps: T4.1
  - Weighted score over the plan §5 criteria (follower count is never the sole factor), category targets (20/20/15/15/10/10/10), and a coverage report.
  - The LLM is used only for qualitative criteria. When underlying posts are unavailable, record "not evaluated" rather than a guess.
  - Note: the 100-creator, 20,000-post target is reachable only through user-provided or exported data. Report actual coverage honestly.
  - 2026-12-04: Scope changed by user decision (D-017): 20 creators discovered automatically on Bluesky and dev.to (`app/research/creators/`). There is a practitioner pre-filter plus an LLM relevance check of a 40-creator shortlist. Strength is the sum of log engagement as a percentile within each platform. Creators are stored with platform, handle, categories and `public_api` provenance.
- [x] **T4.6 — Engagement intelligence** (`app/agents/engagement_intelligence.py`) · deps: T4.4
  - Pure Python. `E = 0.40R + 0.30C + 0.30S`, normalised within each creator and observation window. Also velocity and audience-relative engagement (only when audience data is reliable). Every metric stores its method and evidence. Null in, null out.
  - Engagement ranking is kept separate from quality ranking.
  - Tests: reproducible scores, null handling, single-post creators, comparisons across audience sizes.
  - 2026-12-04: `app/research/engagement.py` (engagement-v1, pure). Formula 0.40R + 0.30C + 0.30S over percentile ranks of creator lift. Creators without history use the window median as baseline (regression-tested). Velocity breaks ties. Top-k uses a heap. Scored per platform, with a 10-interaction floor for top posts.
- [x] **T4.7 — Topic and content classification** · deps: T3.4, T4.4
  - Keyword and rule pass first, LLM only for ambiguous records. Cache validated classifications by content hash. Process in batches with bounded concurrency.
  - 2026-12-04: Deterministic topic lexicon with word-boundary matching (`ranking.classify_topic` and `topic_hits`). The LLM handles the judgement call (`LLMRelevanceClassifier`: batched, low reasoning effort, non-essential, falls back gracefully).
- [x] **T4.8 — Research ranking and retrieval** (`app/research/ranking.py`) · deps: T4.6
  - `ResearchScore` from plan §8 with normalised components and source-type reliability tiers. Full-text-search plus metadata retrieval with hard limits, and heap-based top-K selection.
  - 2026-12-04: `app/research/ranking.py`: the plan.md §8 formula with every component computed by code (topic, reliability prior with community signal, 3-day half-life recency, depth, practicality). arXiv preprints get reliability 0.6. Each run caps any provider at 40%. Full-text-search retrieval is in `ResearchRepository.search_posts`.
- [x] **T4.9 — (Conditional) pgvector retrieval** · deps: T4.8, T1.2, T7.10
  - Only if the evaluation shows a measurable gain over full-text search. Embedding cache keyed by content hash. Otherwise close this task as "not needed" with the evidence in DECISIONS.md.
  - 2026-12-04: Not needed: Postgres full-text search covers retrieval (D-009). Revisit only if the T7.10 evaluation shows a gap.
- [x] **T4.10 — Content intelligence agent** (`app/agents/content_intelligence.py`) · deps: T4.6, T3.4
  - Hook, structure, format and CTA analysis across many posts. A pattern requires a minimum number of observations; never infer a rule from one post. Writes `content_patterns` with evidence count, confidence, supporting IDs and last-observed date.
  - 2026-12-04: the LLM labels each retained top post with a closed taxonomy: hook style, structure, up to 4 devices and CTA style (`app/schemas/content.py`). Labels describe how a post is written, never what it says, so no creator wording enters the pattern store. They are cached per post in `research_posts.content_features` (migration 0005) and validated, with automatic reclassification if the taxonomy changes. Patterns are aggregated by code (`app/research/patterns.py`): at least 2 supporting posts, confidence = share of engagement mass, most common topic, plus hook+structure combinations, all with our own descriptions. `PatternRepository.replace_patterns` keeps the table equal to the current evidence. `run_research.py --part patterns`. Live: 10 posts classified, 11 patterns.
- [x] **T4.11 — Research service and CLI** (`app/services/research_service.py`, `scripts/run_research.py`) · deps: T4.2–T4.10
  - 2026-12-04: `run_topic_discovery` and `run_creator_research` (provider and platform failures isolated). `scripts/run_research.py --part all|topics|creators`. Clean live run: topics 127 fetched, 93 relevant, 60 stored; creators 323 candidates, 20 selected, top 10 stored, LLM classification on, 0 errors.
- [x] **T4.12 — Development fixtures** (`tests/fixtures/`) · deps: T4.2
  - Sample creators and posts, clearly labelled as sample data. Never loaded into production tables by default.
  - 2026-12-04: Fixtures live inline in the tests (RSS/Atom/arXiv XML, API JSON). Production tables are never seeded. Live integration tests mark their rows `is_sample` and delete them.

**Phase 4 gate:** importing fixture CSV and JSON gives deterministic dedup and scores; GitHub, Hugging Face and arXiv ingestion works live (or is mocked plus run manually once); the research CLI runs end to end.

- [x] **T4.13 — Retention for platform posts** · deps: T4.11
  - Purge `public_api` posts older than a configurable age (default 30 days) and creators absent from recent runs. This keeps the database under the 500 MB cap and honours upstream deletions (Bluesky developer guidelines). It runs with research.
  - 2026-12-04: `apply_retention`, run after creator research: deletes posts whose metrics have not been refreshed, and auto-discovered creators not re-selected, within `research_retention_days` (30). Verified live.

✅ **Phase 4 gate passed 2026-12-04.** Ingestion is live and the CLI runs end to end (topics, creators, retention, patterns). 470 tests, 100% coverage. The plan's fixture CSV/JSON import is replaced by live sources (D-017); optional CSV/JSON import moves to T8.5.

---

## Phase 5 — LangGraph workflow

- [x] **T5.1 — Typed state** (`app/graph/state.py`) · deps: T2.5
  - Explicit models for run, slot, brief, draft, validation results, image, retry counters and errors. No loose dictionaries.
  - 2026-12-04: `app/graph/state.py`: TypedDict of validated-JSON values (D-018), with `dump()` and `load()`. Domain models are in `app/schemas/generation.py`, with guard rails: a factual topic needs sources, 3–5 hashtags, image provider and licence rules, an approval needs its record, and "published" needs an external ID.
- [x] **T5.2 — Nodes** (`app/graph/nodes.py`) · deps: T5.1, Phases 3, 4, 6 and 7 components
  - The twelve nodes from plan §7. Each one is a thin adapter calling a service and is unit-tested in isolation with a fake gateway.
  - 2026-12-04: `app/graph/nodes.py`: 13 thin nodes over 12 injected contracts (`app/graph/services.py`). Implemented now: `RepositoryContextLoader` (top 12 sources from 7 days, 14 days of topic history, the other slot's topic) and `RepositoryPatternSelector` (never suggests personal experience; no statistics patterns for opinion briefs). The rest arrive in Phases 6, 7 and 9.
- [x] **T5.3 — Routing** (`app/graph/routing.py`) · deps: T5.2
  - Factuality fail → back to `prepare_research_brief`. Originality fail → regenerate with a new angle. Image fail → Unsplash → SVG fallback. All pass → `save_draft`. Every loop has a counter and cap.
  - 2026-12-04: `app/graph/routing.py`: factual issues rebuild the brief, quality or originality issues regenerate the draft, and caps route to `mark_failed`. Approval goes to publish; rejection ends the run.
- [x] **T5.4 — Workflow assembly** (`app/graph/workflow.py`) · deps: T5.3, T2.8
  - Postgres checkpointer (no in-memory state in production), step limit, maximum LLM calls per run, maximum duration, and `interrupt` before publication.
  - 2026-12-04: `app/graph/workflow.py`: `start()` (new / continue after crash / no-op if paused or done), `resume()`, `reset()` and `outcome()`. `app/graph/checkpoint.py`: PostgresSaver in the private `langgraph` schema with RLS (migration 0006), set up from the migration script under its lock.
- [x] **T5.5 — Execution ledger integration** · deps: T5.4, T2.10
  - Write `workflow_runs` rows (ID, workflow, stage, timestamps, provider, tokens, failure reason, final status) and dead-letter unrecoverable runs.
  - 2026-12-04: `claim_generation_slot` RPC plus `GenerationRepository` and `WorkflowRunRepository` (ledger with token totals from `llm_usage`, bounded failure text, dead letters). `run_generation_slot` runs the ledger first, then the claim, then the workflow, recording the outcome on the brief and in the ledger.
- [x] **T5.6 — Graph tests** · deps: T5.4
  - Success path, factuality retry, originality retry, image fallback, retry cap reached → failed and recorded, crash mid-run → resume from checkpoint, approval interrupt holds.
  - 2026-12-04: 15 workflow tests with the in-memory saver (success, approve/reject, every retry route and cap, image fallback, crash resume, duplicate start, step limit, publish failure), 13 runner and context tests, and live Postgres tests: cross-process resume, RLS on checkpoint tables, the slot-claim lifecycle and the ledger. The live tests caught two real bugs, both fixed: the claim must follow the ledger row (FK), and a running brief must be `researching`. 507 tests, 100% coverage.

**Phase 5 gate:** all graph tests green. A full run against a test database with the fake gateway produces a `pending_review` draft and a complete ledger row.

✅ **Phase 5 gate passed 2026-12-04** (D-018): all graph tests green; a full run with fake services pauses for approval with a ledger row; cross-process resume verified on real Postgres. The first live draft needs the Phase 6–7 services.

---

## Phase 6 — Image engine

- [x] **T6.1 — Image provider protocol** (`app/images/base.py`) · deps: T2.5
  - 2026-12-04: Contracts live in the workflow (`ImageFinder`, `ImageValidator`, `FallbackImageMaker` in `app/graph/services.py`) plus the narrow `Planner`, `PhotoSearch` and `Validator` protocols in `app/images/finder.py`. No separate base module was needed.
- [x] **T6.2 — Openverse provider** (`app/images/openverse.py`) · deps: T6.1, D-015
  - Anonymous `GET /v1/images/` with `license=cc0,pdm&category=photograph&mature=false`. Store the creator, licence and `foreign_landing_url`, and respect 429 responses. Footer credit: "uses Openverse, not endorsed by it". (Replaces Pexels: user decision 2026-12-04.)
  - 2026-12-04: `app/images/openverse.py`: anonymous search (100/min, 1,000/day per live headers) filtered to CC0/PDM photographs, non-mature, at least 800px wide, no people or brands; relevance scored by token overlap. Live: 28–52 candidates per topic.
- [x] ~~**T6.3 — Unsplash provider**~~: REMOVED 2026-12-04 by D-015. Original text: (`app/images/unsplash.py`) · deps: T6.1, T1.5
  - Hotlinked URLs, `download_location` tracking triggered on selection, attribution with UTM parameters as required.
  - BLOCKED (D-011): Unsplash's hotlinking rule conflicts with uploading the file to LinkedIn. Build this only after Unsplash confirms in writing that uploading is allowed.
- [x] **T6.4 — Visual concept and query generation** · deps: T3.4
  - Topic → central visual concept → 3–5 search phrases. One cheap LLM call, cached per brief.
  - 2026-12-04: `app/agents/visual_planner.py` plus `app/prompts/image_prompts.py`: one non-essential, low-effort call that returns template, labels, `prefer_photo` and 3–5 short phrases. The post is passed as delimited data. Live: about 600 input and 300 output tokens.
- [x] **T6.5 — SVG diagram generator** (`app/images/svg_generator.py`) · deps: T1.8 (D-SVG-RASTER)
  - Deterministic templates: agent workflow, RAG pipeline, vector search, LLM request lifecycle, multi-agent orchestration, deployment architecture. 1200 × 627 px, text measurement to prevent clipping, mobile-legible type, and a PNG export for LinkedIn.
  - Tests: snapshot tests per template, plus a long-label overflow test.
  - 2026-12-04: `app/images/svg_generator.py`, `text.py` and `render.py`: card, pipeline and comparison at 1200x627 with bundled IBM Plex fonts (OFL, D-019) and measured text fitting (no clipping; smaller sizes preferred to broken words). resvg renders the PNG. Renders were inspected visually; that inspection found and fixed broken words, comparison row overflow and lost hashtags and hyphens. Superseded by T6.9 (D-020).
- [x] **T6.6 — Image validator** (`app/images/image_validator.py`) · deps: T2.4
  - HTTP status, MIME type, dimensions, file size, aspect ratio and attribution present, using a SSRF-safe fetch limited to provider CDN hosts.
  - Tests: broken URL, wrong MIME type, too small, missing attribution.
  - 2026-12-04: `app/images/image_validator.py`: diagrams must be well-formed, the right size and renderable. Photos get an SSRF-safe fetch capped at 8 MB, header-decoded format, minimum width, LinkedIn pixel limit and aspect ratio. Verdicts are memoised per URL.
- [/] **T6.7 — Relevance scoring and candidate storage** · deps: T6.2–T6.6
  - Score candidates against the visual concept using provider tags and descriptions. Reject candidates below the threshold. Store the top N in `image_candidates`. Never download the same asset twice.
  - 2026-12-04: relevance scoring and ranking are done, and validated assets are never fetched twice in a run. **Remaining:** storing the top N alternatives in `image_candidates`, which needs a post ID, moves to the DraftStore (T7.9) and the dashboard's "change image" action (T8.4). 2026-12-04 (T7.9): the chosen image is stored as the rank-1 candidate. **Remaining:** alternatives are searched on demand by the "change image" action (T8.4).
- [x] **T6.8 — Topic test set** · deps: T6.7
  - Evaluate image selection for RAG, agents, LLM inference and MCP topics (plan §9 examples). Record the results.
  - 2026-12-04: Live run on RAG, agents, inference and MCP: all four got valid diagrams, and each had relevant Openverse alternatives. The deterministic fallback card is valid.

- [x] **T6.9 — Visual content engine upgrade** (D-020) · deps: T6.4–T6.6
  - Owner request (2026-12-04):
    - ten visual formats; portrait 1080×1350 by default, plus square and landscape;
    - a design system with themes, typography and icons;
    - a quality gate with controlled correction or regeneration;
    - a high-resolution PNG;
    - no schema change and no LLM-written SVG.
  - 2026-12-04: `VisualDesign` spec; `design.py` (canvases, themes, `SvgBuilder`); `icons.py`; ten layouts in `svg_generator.py`; `quality.py` (`design_problems`, `spec_problems`, corrections); `VisualImageFinder` correction ladder plus one LLM revision; `DeterministicVisualFallback`; PNG export at 2×.
  - Tests: every format × canvas, overlong content always flagged, every gate rule, the correction ladder, revision budget, icons, theme contrast, and the export size.
  - Live: six drafts gave valid graphics (713 tests, 100% coverage).
  - Not done (documented in D-020): carousels, which need the LinkedIn Documents API; PNG storage, where the SVG is stored and the PNG re-rendered at upload.

**Phase 6 gate:** every sample topic gets a generated visual (primary, D-015), plus Openverse candidates where available, and no broken URL is stored as valid.

✅ **Phase 6 gate passed 2026-12-04** (D-019). Live topic set verified, 552 tests, 100% coverage.

---

## Phase 7 — Content generation

- [x] **T7.1 — Prompt templates** (`app/prompts/*.py`) · deps: T3.4, T1.8 (D-INJECTION)
  - Versioned templates. Untrusted research is wrapped in delimiters. The banned-phrase list from plan §10 and the no-fabrication rules go in the system prompt.
  - 2026-12-04: `app/prompts/generation_prompts.py` (`GENERATION_PROMPT_VERSION`), with topic, brief, writer and judge prompts:
    - sources are delimited, indexed data;
    - models cite sources and facts by index only;
    - the banned phrases and engagement-bait list are shared with the validator;
    - the no-fabrication rule covers third-person reporting and no derived numbers.
    - Live runs drove five revisions (D-021). Prompt Guard was not added: index-only citation plus schema validation leave injected text no channel to act through.
- [x] **T7.2 — Topic selection** · deps: T4.8
  - Morning slot is educational, technical or research-driven; evening slot is opinion, lessons or startup perspective. Selection enforces a different topic and angle from the same day's other slot and avoids recent repeats via the diversity ledger. Topics with insufficient evidence are rejected or converted to an explicitly opinion-based post (plan §8).
  - 2026-12-04: `TopicAgent` (`app/agents/content_generation.py`):
    - the format comes from the slot's deterministic rotation;
    - one LLM call; a Jaccard topic-overlap check against today's other slot and recent topics, with one re-ask and then `TopicSelectionError`;
    - no valid evidence makes the post explicitly opinion-only.
    - Live: the evening run chose a topic distinct from the morning's.
- [x] **T7.3 — Research brief** · deps: T7.2
  - Retrieve the top-K relevant records only. Produce a structured summary that separates facts (with source IDs), inferences and opinions. Cache and reuse it.
  - 2026-12-04: `BriefAgent`: one call; facts keep only sources the topic cited; opinion-only topics need no call. The brief is cached in the run's checkpoint and stored in `daily_briefs.research_summary` with its sources in `brief_sources`.
- [x] **T7.4 — Post generation** (`app/agents/content_generation.py`) · deps: T7.1, T7.3
  - Structured output matching the plan §5 schema, a content format from the rotation of ten, 3–5 hashtags, and a CTA that is a genuine question rather than engagement bait.
  - 2026-12-04: `WriterAgent`:
    - structured `DraftProposal` with closed hook and structure enums;
    - `source_ids` derived from the cited facts;
    - hashtags normalised (3–5);
    - one re-ask if the hook + structure repeats a recent post.
- [x] **T7.5 — Factuality validation** · deps: T7.4
  - Every factual claim maps to a `source_id`. Unsupported statistics, benchmarks, launches or personal experiences fail validation.
  - 2026-12-04: `app/services/post_validation.py`:
    - deterministic: every significant number must be in the brief (derived numbers fail); first-person past-tense actions are flagged as fabricated experience; opinion-only posts state no numbers.
    - `PostJudge` maps each specific, checkable claim to a brief fact, inference or opinion (F/I/O), or to G for textbook knowledge; unsupported claims fail.
- [x] **T7.6 — Originality check** · deps: T7.4, T1.8 (D-SIMILARITY)
  - Deterministic similarity against the retrieved sources and recent generated posts. Thresholds come from configuration.
  - Tests: a near-copy is caught, a legitimate paraphrase of a concept passes.
  - 2026-12-04: `app/services/originality.py`: overlap coefficient of word 5-grams against cited sources and posts from the last 60 days; threshold 0.3 (D-021, D-SIMILARITY). Tests: a near-copy scores above 0.6, a paraphrase of the same facts below 0.1.
- [x] **T7.7 — Quality scoring** · deps: T7.5, T7.6
  - The 100-point rubric from plan §10, minimum 80. Rule-based checks (banned phrases, hashtag count, length, readability) plus an LLM judge for subjective criteria. Hard failures override the score.
  - 2026-12-04:
    - the judge scores seven rubric criteria; research support (15) is computed from the claim mapping;
    - minimum 80 (`QUALITY_MIN_SCORE`);
    - hard rule failures override the score: banned phrases, bait, a non-question CTA, length, paragraphs, markdown, citation markers, emojis.
- [x] **T7.8 — Diversity ledger** · deps: T2.8
  - Track topic, hook type, structure and format over a configurable window.
  - 2026-12-04: `app/services/diversity.py` reads the existing `content_diversity_ledger` view: per-slot format rotation, recent hook + structure combinations, topic overlap. Window: `CONTENT_DIVERSITY_DAYS` (14).
- [x] **T7.9 — Content service and slot idempotency** (`app/services/content_service.py`) · deps: T5.4
  - Claim the `(date, slot)` row first through an RPC. A rerun resumes or exits cleanly. The evening run never backfills a missed morning post (plan §19).
  - 2026-12-04: `app/services/content_service.py` wires the services. `run_slot` claims the slot (existing runner), and the generation date is the IST date.
    - Migration 0007 `save_generated_draft`: one transaction, idempotent re-save.
    - Publishing returns an explicit failure until Phase 9 (`UnavailablePublisher`), never a simulated success.
    - The integration test runs a full slot against real Postgres with a scripted LLM, re-saves idempotently and skips a duplicate run.
- [/] **T7.10 — Evaluation dataset and regression suite** (`tests/evaluation/`) · deps: T7.7
  - A representative set of briefs. Metrics: grounding, originality, topic relevance, writing quality, citation correctness, duplicate-topic detection, image relevance and structured-output validity. A baseline report is stored; a prompt change triggers a comparison.
  - 2026-12-04, PARTIALLY COMPLETE:
    - `tests/evaluation/dataset.json` holds 4 briefs, 3 source texts, 10 labelled drafts and 5 topic pairs.
    - `app/services/evaluation.py` measures grounding, writing quality, originality, citation correctness, duplicate topics, structured-output validity and image relevance.
    - The deterministic checks agree with every label (CI).
    - `scripts/run_evaluation.py` runs the live writer, judge and planner with one rewrite, stores `baseline.json`, and fails on regressions beyond tolerance.
    - A test ties the baseline to `GENERATION_PROMPT_VERSION`.
    - **Blocked:** the v6 live baseline needs Groq's rolling daily token window to recover (D-021). Until it is recorded, the two baseline tests are reported as skipped in every run.
- [ ] **T7.12 — Daily token budget** · deps: T3.5
  - Groq's free tier caps `gpt-oss-120b` at 200K tokens per day (D-021), but the gateway budgets only requests.
  - Add `GROQ_DAILY_TOKEN_LIMIT` to the usage tracker, using the `llm_usage` totals it already reads. Optional calls are refused before the cap, keeping a reserve for the two daily slots.
- [x] **T7.11 — Run scripts** (`scripts/run_morning.py`, `scripts/run_evening.py`) · deps: T7.9
  - Exit codes: `0` success or already done, non-zero on failure. The run ID is written to the logs.
  - 2026-12-04: one script, `scripts/run_generation.py --slot morning|evening`, instead of two copies.
    - Exit 0 when awaiting approval or skipped; 1 on failure or an interrupted run.
    - The run ID is logged and stored in `workflow_runs`.

**Phase 7 gate:** morning and evening runs against a real database (live LLM, or recorded if credentials are pending) produce two validated drafts with distinct angles, attached sources and image candidates. The evaluation suite meets its thresholds.

---

## Phase 8 — Streamlit dashboard

- [x] **T8.1 — App shell and authentication** (`app/dashboard/main.py`) · deps: T1.8 (D-AUTH)
  - Login is required. Only an authorised user can approve or publish. A neutral theme following plan §21 (no gradients, restrained icons).
  - 2026-12-05: `app/dashboard/main.py` and `runtime.py`:
    - `st.login` (Google OIDC) plus `ALLOWED_EMAILS`, checked on every run.
    - A loopback-only `DASHBOARD_DEV_EMAIL` for local work.
    - Neutral theme and minimal toolbar in `.streamlit/config.toml`.
    - Setup in `docs/DEPLOYMENT.md`. **External:** a Google OAuth client is needed before deploying.
- [x] **T8.2 — Shared components** (`app/dashboard/components/`)
  - Status badge (nine statuses, each visually distinct), measured-versus-unavailable value display, sample-data label, empty states, sanitised error display.
  - 2026-12-05: `app/dashboard/components.py`:
    - nine distinct status badges (colour plus icon);
    - `measured()`, which shows "Unavailable" and never a zero;
    - sanitised errors, empty states, the escaped LinkedIn-style preview, and image rendering with attribution.
- [x] **T8.3 — Overview page**
  - Today's posts, pending approvals, published posts, failed runs, research corpus size, creator coverage and API usage. All live queries.
  - 2026-12-05: today's posts, live status counts, corpus size, creators, LLM usage against budgets, and recent failed runs (reasons truncated in a table). Reads are cached for 60 s and cleared after any action.
- [/] **T8.4 — Content Approval Studio (primary page)**
  - Morning and evening cards, a LinkedIn-style preview, the image shown prominently with attribution, why the topic was chosen, the source list with links, quality score breakdown and factuality status.
  - Actions: edit (creates a new version and invalidates any approval), regenerate, change topic, change image (from candidates or a new search), approve (records user, timestamp, version, image and text hash), reject, save draft, schedule, publish, copy post, download image.
  - Every action calls a service; none mutates the database from the UI directly.
  - 2026-12-05, PARTIALLY COMPLETE:
    - Each post card shows topic, rationale, LinkedIn-style preview, image with attribution, linked sources, brief facts, quality breakdown, advisory checks on the current text, and readiness.
    - Actions: approve, reject with reason, edit (new version; approval revoked), change image (earlier candidates or a validated Openverse search), schedule a reminder, copy text, and download a 2× PNG.
    - **Not built:** regenerate and change topic need a slot to hold an archived post plus its replacement (T8.12). Publish arrives with Phase 9; until then the manual path (copy and download) is the documented route (D-013).
- [x] **T8.5 — Creator Intelligence page**
  - Paginated list, categories, scores, coverage, post counts, last research timestamp, and CSV/JSON import through the research service.
  - 2026-12-05: paginated creators with categories, relevance, post counts (one aggregate query), access status and last research time.
    - CSV/JSON import of user-provided research posts (`app/services/import_service.py`): row-level validation and a preview before import. The import is allowlist-checked and deduplicated by the database.
- [x] **T8.6 — Top Research page**
  - Paginated, with measured and unavailable values clearly distinguished.
  - 2026-12-05: paginated by engagement score. Every missing metric shows as Unavailable, and fixtures are labelled Sample data.
- [x] **T8.7 — Trend Intelligence page**
  - Emerging topics, frequency, repositories, sources.
  - 2026-12-05: topic frequency this week against last (exact head counts, emerging first), plus trending repositories, new models and datasets, papers, and releases.
- [x] **T8.8 — Content History page**
  - Filters for date, category and status, with server-side pagination.
  - 2026-12-05: date range, category (content format) and status filters, applied in the database, with server-side pagination and a total count.
- [x] **T8.9 — Settings page**
  - Provider, image provider, LinkedIn and database status, schedule and usage. Secrets are masked; key values are never shown.
  - 2026-12-05: provider, image, LinkedIn and database status (credentials shown only as Configured or Missing; tested to show no key text), schedule, thresholds and budgets.
- [x] **T8.10 — Approval service** (`app/services/approval_service.py`) · deps: T2.6
  - Approve, reject and invalidate on edit. Approval history is append-only.
  - Tests: an edit after approval requires reapproval, and a stale approval is rejected.
  - 2026-12-05: `app/services/approval_service.py`, migration 0008 (compare-and-set functions and the append-only `post_events`), and `ReviewRepository`.
    - Integration tests on real Postgres, in a rolled-back schema: an edit after approval requires reapproval; a stale screen cannot approve or overwrite; events are append-only.
- [/] **T8.11 — Dashboard verification**
  - Run locally against a real database. Exercise every control. Check caching (read-only queries only; never cache mutations or credentials). Confirm there are no unnecessary reruns.
  - 2026-12-05, PARTIALLY COMPLETE:
    - 23 AppTest tests drive every page and control against fake services: each button calls the right service, errors are sanitised and empty states show.
    - A real-browser run on real data checked rendering (zero console errors from the root URL) and a live photo search.
    - A write tripwire shows the tests never touch the database.
    - **Remaining:** the reviewer runs the manual checklist below for mutating controls on real posts. Automation did not approve or reject real posts.
    - Checklist: approve → badge Approved; edit → version 2, approval revoked; schedule a reminder; change image; reject with a reason; import a CSV; confirm Settings shows no key text.

- [ ] **T8.12 — Regenerate and change topic** · deps: T7.9, T8.4
  - Archive the current post and re-run its slot, optionally excluding the old topic.
  - Needs: `generated_posts.brief_id` and `thread_id` unique among non-archived posts only; `save_generated_draft` ignoring archived posts; the archived topic kept for de-duplication (the slot claim clears the brief's topic); and the run triggered from the dashboard or by `workflow_dispatch` (Phase 10).

- [x] **T8.13 — On-demand agent with a live task list** (D-023) · deps: T7.9, T8.4
  - Owner request (2026-12-05): set a topic and the number of creators and posts, watch the agent's tasks tick off, and get the post at the end, saved to the approval queue.
  - 2026-12-05:
    - Migrations 0009-0010 add the on-demand slot and `requested_topic`.
    - Providers search the topic, and the evidence comes from full-text search on it.
    - The topic agent keeps the chosen topic.
    - Task events are streamed from LangGraph, and the job runs in a background thread with a once-a-second task list.
    - The **Run agent** page shows the post card when the run finishes.
  - Tests:
    - 26 agent unit tests and 12 page tests.
    - An integration test on real Postgres runs two on-demand posts on one day.
    - The enum drift guard now covers `workflow_runs`.
  - Live check: the first run failed the quality gate at 79/100 (correctly refused). The second run passed with 13 of 13 steps ticked and the post saved.
- [ ] **T8.14 — Creator research on niche topics stores no posts** · deps: T4.5, T8.13
  - "AI agent memory" found 10 creators but stored 0 top posts, even with a 7-day window.
  - Report the scored and filtered counts per filter (interactions threshold, relevance classifier), and decide whether on-demand runs need lower thresholds.

**Phase 8 gate:** every control is wired to a backend operation and verified manually with a checklist. No hardcoded statistics anywhere.

---

## Phase 9 — LinkedIn publishing

- [ ] **T9.1 — OAuth** (`app/publishing/linkedin_auth.py`) · deps: T1.6
  - Authorisation-code flow with `state` (CSRF protection), encrypted or secret-stored tokens, expiry checks, refresh where supported, and a re-authorisation prompt in Settings.
- [ ] **T9.2 — Media upload** (`app/publishing/linkedin_media.py`) · deps: T9.1, T6.6
  - Initialise the upload → upload bytes → poll until the image URN is available.
- [ ] **T9.3 — Post creation** (`app/publishing/linkedin_publisher.py`) · deps: T9.2
  - Posts API with versioned headers. Validate the response and store the returned post ID.
- [ ] **T9.4 — Publishing service** (`app/publishing/publishing_service.py`) · deps: T9.3, T8.10
  - Preconditions: approved, approval hash matches the current text and image, not already published.
  - Sequence: idempotency key → status `publishing` → call the API → `published` only once a post ID is confirmed.
  - If the outcome is uncertain (for example a timeout), reconcile with LinkedIn before any retry. Never blindly re-post (CLAUDE.md §23).
  - Every attempt is logged in `publishing_logs`.
- [ ] **T9.5 — Manual publishing fallback** · deps: T8.4
  - When API access is unavailable: the post stays `approved`, with Copy Post, Download Image (PNG with attribution guidance) and clear manual instructions. No browser automation.
- [ ] **T9.6 — Publishing tests** (all mocked)
  - Approval required, an edit invalidates approval, duplicate publish blocked, invalid or expired OAuth, API 4xx and 5xx, timeout with an uncertain outcome followed by reconciliation, post ID stored, failed post recoverable.
- [ ] **T9.7 — One live test post** · deps: T9.6, LinkedIn credentials
  - Manual, run by the user only, on their own account, with explicit go-ahead. Record the result here. Mark `[!]` if API access isn't granted; T9.5 then serves as the production path.

**Phase 9 gate:** the mocked publishing suite is green, and the live path is either verified once or explicitly marked as awaiting authorisation.

---

## Phase 10 — GitHub Actions

Shared requirements for every workflow: `uv sync --frozen`, environment validation step, `concurrency` group, `timeout-minutes`, least-privilege `permissions`, upload of non-sensitive run reports, correct exit codes, `workflow_dispatch`.

- [ ] **T10.1 — `morning_generation.yml`**: cron `30 2 * * *` (08:00 IST) · deps: T7.11
- [ ] **T10.2 — `evening_generation.yml`**: cron `30 12 * * *` (18:00 IST) · deps: T7.11
  - Both generation workflows share one concurrency group so they never overlap, and both are idempotent through the slot claim.
- [x] ~~**T10.3 — `publish_approved.yml`**~~: REMOVED 2026-12-04 by user decision D-004 (LinkedIn ToU §3.1(26)). Publishing happens only on a dashboard click. Posts that are `scheduled` and due appear as reminders in the dashboard and the health check.
- [ ] **T10.4 — `manual_research.yml`** · deps: T4.11
  - Dispatch inputs: source type, limits.
- [ ] **T10.5 — `health_check.yml`** · deps: T3.6
  - Database reachable, model IDs available, image providers reachable, LinkedIn token expiry warning, and a check that today's morning and evening runs exist. The daily schedule also keeps the free Supabase project from pausing. Because the repository is public (D-005), it also re-enables the scheduled workflows through the Actions API (job-scoped `actions: write`) and alerts if any were disabled. It also warns 7 days before the LinkedIn token expires and 60 days before the pinned `LinkedIn-Version` sunsets (D-013), and lists `scheduled` posts that are due.
- [ ] **T10.6 — Secrets hygiene**
  - Secrets configured only in repository settings. None exposed to `pull_request` workflows from forks. No `pull_request_target` with a checkout of untrusted code.
- [ ] **T10.7 — Verification via `workflow_dispatch`**
  - Run each workflow manually.
  - Verify: the UTC conversion; persistence in Supabase; a second dispatch of the same slot creates no duplicate; a deliberately failed morning run doesn't cause the evening run to create two posts.
- [ ] **T10.8 — `db_backup.yml` (encrypted weekly backup)** · deps: T2.8 (added by D-005)
  - Weekly `pg_dump` over the session pooler, encrypted with `BACKUP_ENCRYPTION_KEY` before upload, uploaded as an artifact with short retention. The repository is public, so a plaintext artifact would be downloadable by anyone. Document and test the restore procedure in OPERATIONS.md.

**Phase 10 gate:** every workflow has a successful dispatched run with links recorded here, and the idempotency checks pass.

---

## Phase 11 — Deployment and documentation

- [ ] **T11.1 — Deploy to Streamlit Community Cloud**
  - Secrets go in the Streamlit secrets manager; no local filesystem persistence. Verify that GitHub Actions keeps generating drafts while the dashboard is asleep.
- [ ] **T11.2 — `docs/API_SETUP.md`**
  - Step-by-step account and key setup for Groq, OpenRouter, Supabase, Pexels, Unsplash and the LinkedIn developer app.
- [ ] **T11.3 — `docs/DEPLOYMENT.md`**
  - GitHub setup, Actions secrets, migration steps, Streamlit deployment, first-run checklist.
- [ ] **T11.4 — `docs/SECURITY.md`**
  - Threat model (SSRF, prompt injection, secret leakage, unauthorised publishing), the controls in place, RLS, OAuth handling.
- [ ] **T11.5 — `docs/OPERATIONS.md`**
  - Runbook: failed run, budget exhausted, provider down, Supabase paused, expired LinkedIn token, uncertain publish outcome, dead letters, retention.
- [ ] **T11.6 — `docs/AGENTS.md`**
  - For each agent: responsibility, typed input and output, tools, permissions, failure conditions, retry limits, success metric (CLAUDE.md §9).
- [ ] **T11.7 — `README.md`**
  - What it is, quick start, architecture link, honest feature status (live, mocked, or awaiting credentials).
- [ ] **T11.8 — Documentation accuracy pass**
  - Every documented feature exists; nothing is duplicated across files (CLAUDE.md §20).

---

## Phase 12 — Production acceptance

- [ ] **T12.1 — Definition of Done audit**
  - Walk through every checkbox in plan §24 and link the test or evidence for each (see the traceability table below).
- [ ] **T12.2 — Final dead-code and dependency audit**
  - Ruff, unused-dependency check, `uv` security advisories.
- [ ] **T12.3 — Security review**
  - Secrets scan of the git history, SSRF and prompt-injection tests green, RLS verified, logs checked for leaks.
- [ ] **T12.4 — Seven-day burn-in**
  - Seven consecutive days of scheduled morning and evening runs. Track missed or delayed runs, budget use against free-tier limits, quality scores and rejection reasons. Fix the issues found before declaring the project complete.

---

## Definition of Done traceability (plan §24)

| DoD area | Verified by |
|---|---|
| Agent system: workflow, typed state, recovery, approval interrupt, failures recorded, LLM fallback | T5.4, T5.6, T5.5, T3.7 |
| Research: imports, provenance, dedup, reproducible scores, no fabricated metrics, coverage visible | T4.2, T4.4, T4.6, T4.5, T8.5 |
| Content: morning and evening generation, distinct angles, references, validated output, originality, persistent history | T7.2–T7.9, T7.10, T8.8 |
| Images: candidate per draft, replacement, attribution, broken images rejected, SVG fallback | T6.6–T6.8, T6.5, T8.4 |
| Dashboard: loads, edit, change image, sources, approve, reject, copy, publish state | T8.1–T8.11, T9.5 |
| Publishing: OAuth, media upload, image post, no duplicates, recoverable failures, approval required | T9.1–T9.7 |
| Infrastructure: workflows, schedules, idempotency, persistence, secrets, tests pass, deployment docs | T10.1–T10.7, T0.5, T11.3 |

---

## External dependencies / credentials

Integrations without credentials are implemented against their real interface, mocked in tests and marked as awaiting credentials. They are never presented as live (plan §25).

| Item | Needed by | Status |
|---|---|---|
| GitHub repository (public or private; affects Actions minutes and the 60-day schedule rule) | T0.5, Phase 10 | Done: `Frogdmonk/LinkedIn-automation`, default branch `main` |
| Supabase project + `SUPABASE_URL`, `SUPABASE_SECRET_KEY` (`sb_secret_…`), session-pooler `SUPABASE_DB_URL` (D-006) | T2.8+ | Partial: `SUPABASE_URL` is set; still need `SUPABASE_SECRET_KEY` and `SUPABASE_DB_URL` |
| `GROQ_API_KEY`, `GROQ_MODEL` | T3.2 | Done: in local `.env` and verified live (D-014). Rotate it, because it was pasted in chat, then add it as an Actions secret in Phase 10 |
| `OPENROUTER_API_KEY`, `OPENROUTER_MODEL` | T3.3 | Done: `nvidia/nemotron-3.5-super-vl:free`, verified live 2026-12-04 (strict json_schema output, $0). Free tier allows 50 requests/day. The model uses roughly 300 hidden reasoning tokens per call, so set `max_tokens` generously |
| Openverse: no key needed (optional free registration raises limits) | T6.2 | Not needed |
| LinkedIn developer app with the self-serve products "Share on LinkedIn" and "Sign In with LinkedIn using OpenID Connect", plus `LINKEDIN_CLIENT_ID`, `LINKEDIN_CLIENT_SECRET` (D-013) | Phase 9 | Pending: no partner approval needed; tokens last 60 days |
| Google OAuth client for dashboard login, plus `ALLOWED_EMAILS` (D-010) | T8.1 | Pending |
| `BACKUP_ENCRYPTION_KEY` (D-005) | T10.8 | Pending |
| Research data | T4.5, T4.6 | Not needed: the engine discovers 20 creators itself on Bluesky and dev.to (user decision, D-017). Optional CSV/JSON import comes with T8.5 |

## Known risks

1. **LinkedIn API constraints.** Posting needs only self-serve products, but tokens expire every 60 days with no refresh, and whether a "Share on LinkedIn" app can use `/rest/posts` is unverified until the first live call. The manual copy-and-download path (T9.5) must therefore be production quality, not an afterthought.
2. **The corpus target depends on data the user supplies.** No compliant method downloads 200 posts each from 100 creators automatically. Coverage must be reported as measured, never estimated.
3. **Free-tier limits change.** Groq and OpenRouter quotas and free model availability can change without notice. Mitigated by the model check in T3.6, budgets in T3.4 and the health check in T10.5.
4. **GitHub schedules are best-effort.** Runs can be delayed or skipped, and schedules are disabled after 60 days of inactivity on public repositories. Mitigated by idempotent slot claims, the health-check alert and the OPERATIONS.md runbook.
5. **Supabase free-tier limits.** The project pauses after inactivity and the database has a size cap. Mitigated by daily workflow activity and the retention policy in DATABASE.md.
6. **The plan's database rules pull in different directions.** "One database access strategy" conflicts with the checkpointer and migration needs. Resolved in D-DB (T1.8).
