# DECISIONS.md — Architecture & Engineering Decision Log

Lightweight ADRs. One entry per decision that is non-obvious, deviates from `plan.md`, or adds a dependency (CLAUDE.md §16).
Entries are append-only: supersede an entry with a new one instead of editing history.

## Template

```
## D-NNN — Title
- Date: YYYY-MM-DD
- Status: Proposed | Accepted | Superseded by D-NNN
- Context: What problem or constraint forces a decision.
- Decision: What we chose.
- Consequences: Trade-offs, follow-up work, risks.
```

---

## D-001 — Add a `ci.yml` workflow beyond the five operational workflows

- Date: 2026-12-04
- Status: Accepted
- Context: plan.md §14 lists five scheduled/operational workflows, none of which validates code. The Definition of Done (plan.md §24) requires "Automated tests pass", and CLAUDE.md §15 requires lint, format, type and test checks.
- Decision: Add `.github/workflows/ci.yml`, triggered on push to `main` and on pull requests. It has `contents: read` permission only, receives no secrets, and runs ruff, mypy, vulture and pytest against the locked dependency set. Third-party actions are pinned to commit SHAs.
- Consequences: Pull requests from forks can run CI safely because no secrets are exposed. Operational workflows (Phase 10) stay separate and hold the secrets.

## D-002 — Pin Python to 3.12

- Date: 2026-12-04
- Status: Accepted
- Context: plan.md §3 requires Python 3.12+. The development machine has 3.13 and 3.14, but stack compatibility (LangGraph, Supabase SDK, Streamlit Community Cloud, GitHub runners) is most mature on 3.12.
- Decision: `requires-python = ">=3.12,<3.13"` and `.python-version = 3.12`. uv downloads a managed 3.12 interpreter, so no system install is needed.
- Consequences: The upper bound is deliberate. Raise it in a new entry once every runtime dependency is verified on a newer Python.

## D-003 — Development tooling dependencies

- Date: 2026-12-04
- Status: Accepted
- Context: CLAUDE.md §15–16 require ruff, mypy, pytest and coverage, plus a dead-code check that ruff cannot fully provide.
- Decision: The dev dependency group contains `ruff` (lint and format), `mypy` (strict type checking), `pytest`, `coverage` (run directly, so no pytest plugin is needed) and `vulture`. Ruff detects unused imports and variables but not unused functions or classes; vulture covers that requirement from CLAUDE.md §3. All are actively maintained and pure dev-time tools. The build backend is `uv_build`, configured for the flat `app/` layout, so no separate build tool dependency is needed.
- Consequences: Vulture can flag framework-registered code (Streamlit pages, LangGraph nodes) as unused. Address false positives with a reviewed whitelist file, never by lowering the confidence threshold globally.

---

# Phase 1 decisions (2026-12-04)

The external facts behind these decisions were checked against official documentation on 2026-12-04. Sources are listed per entry. "Unverified" marks claims that need a live check once credentials exist.

## D-004 — Publishing is triggered only by a click in the dashboard (no scheduled auto-publish)

- Date: 2026-12-04
- Status: Accepted (user decision)
- Context: LinkedIn API Terms of Use §3.1(26) forbid using the APIs "to automate posting on the LinkedIn Services". plan.md §14 includes `publish_approved.yml`, a cron job that publishes approved posts. Whether human approval followed by unattended scheduled publishing counts as "automated posting" is a question of interpretation, and the account is what's at risk. Source: https://www.linkedin.com/legal/l/api-terms-of-use
- Decision: A post goes live only when the user clicks **Publish** in the dashboard, which calls the publishing service synchronously. `publish_approved.yml` is **not built**. The `scheduled` status means "the user intends to publish at time T". The dashboard and the health check surface due posts as reminders, but nothing publishes them automatically.
- Consequences: This deviates from plan.md §14 and §22 ("optional scheduled publication"). It also matches the plan's own final objective ("clicks Approve & Publish"). T10.3 is removed, and the `scheduled → publishing` transition is only ever triggered by the user.

## D-005 — Public GitHub repository: keep-alive and no plaintext artifacts

- Date: 2026-12-04
- Status: Accepted (user decision: keep the repository public)
- Context: In public repositories GitHub disables scheduled workflows after 60 days without repository activity, and GitHub does not define "activity". Anyone can download workflow artifacts from a public repository. The Supabase Free plan includes no backups and recommends regular `db dump`. Sources: https://docs.github.com/en/actions/writing-workflows/choosing-when-your-workflow-runs/events-that-trigger-workflows , https://supabase.com/docs/guides/platform/backups
- Decision:
  1. `health_check.yml` gains a step that calls `PUT /repos/{owner}/{repo}/actions/workflows/{id}/enable` for each scheduled workflow, using a job-scoped `actions: write` permission, and reports every workflow found in a disabled state. Whether re-enabling resets the 60-day counter is unverified. The health check therefore also alerts, and OPERATIONS.md documents how to re-enable manually.
  2. Artifacts never contain secrets, personal data or post content. Run reports are limited to IDs, statuses, timings and counts.
  3. Database backups are made weekly with `pg_dump` over the session pooler, **encrypted** with a symmetric key held only in Actions secrets, uploaded as an artifact with a short retention period, and the restore procedure is documented (new task T10.8).
- Consequences: Two more secrets: `BACKUP_ENCRYPTION_KEY` and the database URL. Losing the encryption key means losing the backups.

## D-006 — Database access: Supabase SDK + RPC for application data, psycopg for checkpoints and migrations

- Date: 2026-12-04
- Status: Accepted
- Context:
  - The Supabase Python SDK (`supabase` 2.34.1) talks to PostgREST, which runs each request as its own transaction and offers no multi-statement transactions. Supabase recommends Postgres functions for multi-table atomic work. Sources: https://docs.postgrest.org/en/stable/references/transactions.html , https://supabase.com/blog/simplify-backend-with-data-api
  - The LangGraph checkpointer (`langgraph-checkpoint-postgres` 3.2.1) needs a real Postgres connection through psycopg 3. DDL migrations need one too.
  - Free-plan direct connections are IPv6-only, and GitHub-hosted runners support only IPv4, so CI must use the Supavisor pooler. Sources: https://supabase.com/docs/guides/database/connecting-to-postgres , https://supabase.com/docs/guides/deployment/ci/backups
- Decision:
  - Application CRUD goes through the Supabase SDK.
  - Every operation that must be atomic is a Postgres function called via `.rpc()`: claiming a generation slot, approving, invalidating an approval on edit, starting and finishing a publish.
  - psycopg connects through the **session-mode pooler** (IPv4, port 5432 on the pooler host). It is used only for the LangGraph checkpointer and `scripts/migrate_database.py`.
  - We create the psycopg connection ourselves with `autocommit=True`, `row_factory=dict_row` and `prepare_threshold=None`, because the shared pooler doesn't support prepared statements. Known upstream issues: langgraph#6705, langgraph#2755.
  - The checkpointer's `setup()` runs only from the migration script, never concurrently from jobs. Concurrent `setup()` fails with a UniqueViolation (langgraph#9941, open).
- Consequences:
  - This is the one justified exception to plan.md §17, "use one database access strategy".
  - `httpx` must be pinned `>=0.26,<0.29`, because the Supabase sub-packages require `<0.29` while the latest httpx is 0.29.0.
  - Use the new `sb_secret_…` key format, since legacy `service_role` keys are deprecated in early 2027 (https://supabase.com/docs/guides/api/api-keys). The environment variable is named `SUPABASE_SECRET_KEY` instead of plan.md's `SUPABASE_SERVICE_ROLE_KEY`.
  - Free plan: 500 MB database, pauses after about 1 week of inactivity. The daily workflows provide the activity, but whether pooler connections count as activity is unverified, so each daily run also makes one REST call.

## D-007 — LangGraph state, persistence and approval flow

- Date: 2026-12-04
- Status: Accepted
- Context:
  - langgraph 1.2.25 accepts TypedDict, dataclass or Pydantic state. With Pydantic state, input is validated only at the first node and output comes back as a dict.
  - `recursion_limit` now defaults to 10,007, so it must be set explicitly.
  - `interrupt()` pauses a run, and `Command(resume=…)` with the same `thread_id` resumes it. The interrupted node **re-runs from its start** on resume.
  - Sources: https://docs.langchain.com/oss/python/langgraph/graph-api , https://docs.langchain.com/oss/python/langgraph/interrupts
- Decision:
  - Graph state is a `TypedDict` whose values are Pydantic domain models (brief, draft, validation results, image). Every node validates its own inputs and outputs explicitly rather than relying on graph-level validation.
  - `recursion_limit` is set from configuration (default 40), alongside separate caps on regeneration loops and LLM calls.
  - `thread_id` is `post-{generation_date}-{slot}`.
  - Scheduled jobs run the graph up to `await_human_approval` and stop there.
  - Publish click: the dashboard rebuilds the same compiled graph with the Postgres checkpointer and resumes it with `Command(resume=ApprovalDecision)` (D-004). `publish_approved_post` then calls the permission-checked publishing service.
  - Nodes do not use LangChain chat models. They call our own LLM gateway, because LangGraph nodes can be plain functions.
  - Any side effect before `interrupt()` must be idempotent.
- Consequences: The dashboard's runtime needs langgraph and psycopg. Resuming from a different process than the one that started the run is implied by the docs but not stated outright, so it is verified by test T5.6 against a real database.

## D-008 — LLM providers and models

- Date: 2026-12-04
- Status: Accepted
- Context:
  - **Groq** (`https://api.groq.com/openai/v1`):
    - The Llama 3.x models were shut down on 2026-08-16.
    - Production text models are `openai/gpt-oss-120b` and `openai/gpt-oss-20b`. Limits on the Developer plan are 30 RPM, 1K RPD, 8K TPM and 200K TPD; the free-plan numbers are only visible in the account (unverified).
    - Strict `json_schema` works on the gpt-oss models but not while streaming.
    - It returns 400 for `logprobs`, `logit_bias` or `n` other than 1.
    - It sends `retry-after` on 429 and has no embeddings endpoint.
  - **OpenRouter** (`https://openrouter.ai/api/v1`):
    - `:free` models allow 20 RPM, and 50 requests/day (1,000/day once $10 or more of credits have been bought).
    - Structured-output support is per endpoint: filter with `supported_parameters` and set `provider.require_parameters: true`.
    - Some errors come back as **HTTP 200 with an `error` object**.
    - Every response includes `usage.cost`.
  - Sources: https://console.groq.com/docs/rate-limits , https://console.groq.com/docs/deprecations , https://console.groq.com/docs/structured-outputs , https://openrouter.ai/docs/api-reference/limits , https://openrouter.ai/docs/api-reference/errors , https://openrouter.ai/docs/features/structured-outputs
- Decision:
  - One OpenAI-compatible httpx client with two provider configurations. No `langchain-groq` and no `openai` SDK.
  - Default `GROQ_MODEL=openai/gpt-oss-120b`, using strict `json_schema` and non-streaming requests.
  - `OPENROUTER_MODEL` must be a `:free` model. The health check confirms it still exists, is free and supports structured outputs. Only `:free` IDs are ever sent, so a fallback can never incur cost.
  - An OpenRouter 200 response containing `error` is treated as a failure.
  - The daily budget assumes about 20 LLM calls per day: two posts at roughly 8 calls each, plus small classification batches. That is well within Groq's limits, and OpenRouter's 50/day covers fallback.
- Consequences: Model IDs are configuration, never constants. Groq gives no fixed notice before a deprecation (past notices came 2–8 weeks ahead), so the health check fails loudly if a configured model disappears.

## D-009 — Retrieval: Postgres full-text search only, pgvector deferred

- Date: 2026-12-04
- Status: Accepted
- Context: Groq has no embeddings API. OpenRouter lists free embedding models, but at least one shows "no public standard endpoint". plan.md §8 allows pgvector only when it provides measurable value. pgvector is available on the Free plan. Sources: https://openrouter.ai/api/v1/embeddings/models , https://supabase.com/docs/guides/database/extensions/pgvector
- Decision: Retrieval uses a `tsvector` generated column with a GIN index plus metadata filters and hard result limits. T4.9 stays conditional on an evaluation result.
- Consequences: No embedding dependency or cost. Semantic near-duplicates are handled by the deterministic similarity check (T7.6).

## D-010 — Dashboard authentication

- Date: 2026-12-04
- Status: Accepted
- Context: The repository is public, so the Streamlit Community Cloud app is publicly reachable.
  - `st.login()` (Streamlit ≥1.42, with Authlib ≥1.3.2) supports OIDC providers such as Google and Microsoft, but not generic OAuth.
  - It has no built-in allowlist, and the identity cookie lasts 30 days.
  - Sources: https://docs.streamlit.io/develop/api-reference/user/st.login , https://docs.streamlit.io/develop/concepts/connections/authentication
- Decision:
  - Use `st.login()` with Google OIDC, plus an `ALLOWED_EMAILS` allowlist checked on every page and again inside every mutating service call (approve, reject, edit, publish).
  - The LinkedIn OAuth flow is a separate, hand-built authorization-code flow, because `st.login` can't request `w_member_social`.
- Consequences: A Google OAuth client must be created (added to the credentials tracker).

## D-011 — Images: Pexels primary, Unsplash deferred, SVG via resvg-py

- Date: 2026-12-04
- Status: Accepted
- Context:
  - **Pexels:** 200 requests/hour and 20K/month. Commercial use and modification are allowed, and social-media use is listed as an example. The API requires a prominent Pexels link and photographer credit "when possible". Sources: https://www.pexels.com/api/documentation/ , https://www.pexels.com/license/
  - **Unsplash:** the API rules require hotlinking the returned URLs for "all uses", and describe the API as being for "non-automated" experiences. Uploading the file to LinkedIn's Images API conflicts with hotlinking. Source: https://help.unsplash.com/en/articles/2511271-guideline-hotlinking-images
  - **LinkedIn:** the Images API accepts JPG, PNG and GIF, not SVG. Source: https://learn.microsoft.com/en-us/linkedin/marketing/community-management/shares/images-api
- Decision:
  - Pexels is the only stock-photo provider at launch.
  - Unsplash (T6.3) is **blocked** until Unsplash confirms in writing that uploading to LinkedIn is allowed. Building it now would be unusable code (CLAUDE.md §3).
  - Diagrams are deterministic SVG rendered to PNG with **resvg-py** (0.5.0, abi3 wheels for Windows and manylinux, no Cairo). A bundled OFL-licensed TTF is passed with `skip_system_fonts=True` so output is identical on every platform.
- Consequences:
  - resvg-py has a single maintainer, so pin it and keep the renderer behind one function.
  - Pexels attribution is shown in the dashboard and stored with every image.

## D-012 — Research sources for daily topic discovery

- Date: 2026-12-04
- Status: Accepted
- Context: Verified, permitted, free sources:
  - **GitHub REST.** Search allows 10/min unauthenticated and 30/min authenticated. Whether `GITHUB_TOKEN` can read other public repositories is unverified. Source: https://docs.github.com/en/rest/search/search
  - **Hugging Face Hub HTTP API.** Anonymous limit 500 requests per 5 minutes. Source: https://huggingface.co/docs/hub/rate-limits
  - **arXiv API.** At most one request every 3 seconds over a single connection. Metadata is CC0; link to abstracts instead of hosting papers, and include the acknowledgement "Thank you to arXiv for use of its open access interoperability." Source: https://info.arxiv.org/help/api/tou.html
  - **Verified RSS feeds:** OpenAI news, Google DeepMind blog, Hugging Face blog, LangChain blog, Google Research blog, Google AI blog. Anthropic and Meta AI have no discoverable feed, so they are **not** scraped.
- Decision:
  - All sources go through the one httpx client with per-host allowlists (`app/core/security.py`). No `huggingface_hub` dependency.
  - Untrusted XML from RSS and arXiv is parsed with `defusedxml`, because the stdlib parsers are open to entity-expansion attacks. The dependency is justified in Phase 4.
  - The arXiv acknowledgement appears in the dashboard footer.
- Consequences: Feed URLs live in configuration and are re-checked by the health check.

## D-013 — LinkedIn integration constraints

- Date: 2026-12-04
- Status: Accepted (live verification pending credentials)
- Context:
  - **Products and scopes.** "Share on LinkedIn" (`w_member_social`) and "Sign In with LinkedIn using OpenID Connect" (`openid profile`; `sub` from `/v2/userinfo` provides the person ID) are both self-serve. Community Management API is vetted and not needed.
  - **Posting endpoints.** The versioned Posts and Images APIs list `w_member_social`. However, the Share on LinkedIn page still documents only `ugcPosts`, so whether a Share-only app can call `/rest/posts` and `/rest/images` is unverified.
  - **Image status.** A `w_member_social`-only token cannot GET image status.
  - **Tokens.** Access tokens last 60 days, and refresh tokens are partner-only.
  - **API versions.** Each version is supported for at least one year.
  - **Rate limits.** 150 member requests per day.
  - Sources: https://learn.microsoft.com/en-us/linkedin/consumer/integrations/self-serve/share-on-linkedin , https://learn.microsoft.com/en-us/linkedin/marketing/community-management/shares/posts-api , https://learn.microsoft.com/en-us/linkedin/marketing/community-management/shares/images-api , https://learn.microsoft.com/en-us/linkedin/shared/authentication/authorization-code-flow , https://learn.microsoft.com/en-us/linkedin/marketing/versioning
- Decision:
  - **Endpoints.** Target `/rest/images` and `/rest/posts` with a pinned `LinkedIn-Version`. The first live call (T9.7) settles whether a Share on LinkedIn app is allowed to use them. If it isn't, record a new decision before building the `ugcPosts` alternative; don't build both up front.
  - **Image processing.** Image status can't be polled, so post creation waits a bounded delay after upload. Unverified outcomes are reconciled through the stored post ID.
  - **Token expiry.** No refresh tokens means the user re-authorizes at least every 60 days. Settings and the health check warn 7 days before expiry.
  - **Version sunset.** The health check warns when the pinned `LinkedIn-Version` is within 60 days of sunset.
- Consequences: The manual copy-and-download path (T9.5) is a full production path, used whenever the token has expired or API access is unavailable.

## D-014 — Groq free-plan limits verified; per-request token ceiling

- Date: 2026-12-04
- Status: Accepted
- Context: A live call to Groq with the project key returned these response headers for `openai/gpt-oss-120b`: `x-ratelimit-limit-requests: 1000` (per day) and `x-ratelimit-limit-tokens: 8000` (per minute). This resolves the "unverified" free-plan item in D-008. `GET /models` lists `openai/gpt-oss-120b`, `openai/gpt-oss-20b` and `qwen/qwen3.8-27b` as active, each with a 131,072-token context window. The `meta-llama/llama-prompt-guard-2-*` classifiers are also available.
- Decision: The limit is 8K tokens per minute, and input and output both count toward it. The gateway therefore enforces a per-request ceiling of 6,000 tokens (prompt plus `max_tokens`) by default, and paces calls using the `x-ratelimit-remaining-tokens` header. Research briefs are built to fit within that ceiling, not within the context window. Prompt Guard is evaluated as an extra prompt-injection signal in T7.1.
- Consequences: Context packing (top-K retrieval, compact summaries) is a hard requirement, not just an optimisation.

## D-015 — Images: generated visuals first, Openverse CC0/PDM photos second (supersedes the image-source part of D-011)

- Date: 2026-12-04
- Status: Accepted (user direction: no Pexels; use a free source or an image derived from the post itself)
- Context:
  - Openverse (`GET https://api.openverse.org/v1/images/`) is free and works without an API key. A live anonymous response reported limits of 100 requests/min and 1,000/day, which are not documented. Registration is free and raises the limits.
  - Openverse disclaims licence accuracy, and its terms ask apps to state that they use Openverse but are not endorsed by it. Wikimedia Commons metadata is free text and its rate limits are experimental.
  - Licences: CC0 and the Public Domain Mark need no attribution. CC BY requires attribution in the post. The share-alike clause of CC BY-SA creates obligations if the image is adapted (unverified for crops).
  - Sources: https://api.openverse.org/v1/schema/ , https://docs.openverse.org/terms_of_service.html , https://creativecommons.org/publicdomain/zero/1.0/deed.en , https://creativecommons.org/licenses/by-sa/4.0/deed.en
- Decision:
  1. **Primary:** a generated visual built from the post's own content: a deterministic SVG diagram or takeaway card rendered to PNG with resvg-py (D-011). It is always relevant, needs no API key, and is our own work (`license_code = 'original'`). Images attached to other creators' posts are never reused (plan.md §2.2).
  2. **Secondary:** Openverse photos filtered to `license=cc0,pdm&category=photograph&mature=false`. The landing URL is stored, and the dashboard shows it so the reviewer can verify the licence before approving. Avoid images with identifiable people or logos, since publicity and trademark rights survive CC0.
  3. **Excluded:** CC BY, BY-SA, NC and ND licences, and Wikimedia Commons. Revisit with a new decision if photo coverage is too thin.
  4. The dashboard footer credits Openverse without implying endorsement.
- Consequences: The `images.provider` check allows only `generated` and `openverse`, and `license_code` allows only `original`, `cc0` and `pdm`. Pexels and `PEXELS_API_KEY` are dropped from the plan, along with the Unsplash task (T6.3).

## D-016 — LLM module layout: one OpenAI-compatible provider class

- Date: 2026-12-04
- Status: Accepted
- Context: plan.md §20 sketches `groq_provider.py` and `openrouter_provider.py`. Both services expose the same OpenAI-compatible chat-completions protocol (D-008) and differ only in base URL, key, model, ceilings, one routing field in the body and one attribution header.
- Decision:
  - `app/llm/providers.py` holds one `OpenAICompatibleProvider` plus `build_providers()`, which configures it twice: Groq first, then OpenRouter.
  - Provider-specific behaviour is data in `ProviderConfig`. The one behavioural difference is the health check: OpenRouter's model must be `:free` and support structured outputs, Groq's must be active.
  - The rest of the module: `base.py` (types), `structured.py` (strict schema and parsing), `gateway.py` (retries, fallback, pacing, repair, budget routing), `usage_tracker.py` (ledger and daily budgets).
- Consequences: Adding another OpenAI-compatible provider means adding a config entry, not a module. A provider with a different protocol would need its own class implementing the `ChatProvider` protocol, and the gateway would be unchanged.

## D-017 — Creator research: Bluesky and dev.to, 20 creators, top 10 posts in 48 hours

- Date: 2026-12-04
- Status: Accepted (user direction: no creator list; the engine finds creators itself; 20 creators and the top 10 high-engagement posts from the last two days)
- Context:
  - **LinkedIn cannot be read.** Open scopes are only `profile`, `email` and `w_member_social`, and `r_member_social` is closed. The Posts API reads only organisations the member administers. The User Agreement §8.2 bans scraping, including through third-party data brokers, and LinkedIn sued Proxycurl in 2025. Sources: https://learn.microsoft.com/en-us/linkedin/marketing/community-management/community-management-overview , https://www.linkedin.com/legal/user-agreement
  - **Bluesky works without auth.** On `https://api.bsky.app`, `app.bsky.feed.searchPosts` supports `sort=top`, `since` and `lang` (it returns 403 on `public.api.bsky.app`). It also offers `getAuthorFeed`, plus like, repost, reply and quote counts. The developer guidelines have no AI clause, and there is a `!no-unauthenticated` opt-out label. Source: https://endpoints.bsky.app/openapi.bluesky-app.json
  - **dev.to works without a key.** Its listing has `tag` and `top=<days>` filters and returns reactions and comments. Rate limits are undocumented, and a 429 was observed live.
  - **Rejected:**
    - Reddit: approval is required, and the AI and "related services" clauses are broad.
    - YouTube: the cross-channel aggregation and derived-metrics clauses.
    - Mastodon: counts are split across instances, and there is no time-filtered search.
    - Hacker News: posts are mostly link titles, and the YC terms ban data mining.
- Decision:
  1. Each run searches Bluesky (7 topic queries) and dev.to (5 tags) for the window's top posts, then keeps posts with a practitioner signal (`selection.post_topic`).
  2. When an LLM is available, a shortlist of 40 creators (twice the limit) has its best posts classified for practitioner relevance. The calls are batched at 15 posts, use low reasoning effort and are non-essential. The prompt treats posts as delimited, untrusted data. If the LLM is unavailable, the run degrades to the deterministic filter and reports it.
  3. The 20 strongest creators are chosen by the sum of `log1p(interactions)`, as a percentile *within their platform*. Their feeds add window posts and a baseline.
  4. Posts with at least 10 interactions are scored with engagement-v1 per platform. A creator without history uses the window median as baseline, so lift is always compared with lift. The top 10 overall are stored with metrics, the score method and full text (dev.to bodies capped at 6,000 characters). Re-collection refreshes metrics in place (`upsert_platform_posts`).
  5. Authors labelled `!no-unauthenticated`, replies, reposts and moderation-labelled posts are skipped. dev.to requests are spaced 1s apart, and a 429 is retried once after `Retry-After`.
  6. Groq is called with `reasoning_effort` and OpenRouter with `reasoning.effort` (verified live). Low effort cut Groq reasoning tokens by about 70%.
- Consequences:
  - The research corpus is drawn from practitioner posts on Bluesky and dev.to, not LinkedIn. Patterns such as hooks and structure transfer to LinkedIn writing, but platform conventions (length, tone) differ, and generation must adapt them.
  - Posts are never republished.
  - Retention: platform posts are re-collected every run. Purging old ones (also needed to honour upstream deletions, per the Bluesky guidelines) is tracked in T4.13.
  - Live run (2026-12-04): 323 candidates, 20 creators (Bluesky and dev.to), top 10 stored, LLM classification active, no errors.

## D-018 — Workflow state as validated JSON; checkpoints in a private schema; service contracts

- Date: 2026-12-04
- Status: Accepted (refines D-007)
- Context: D-007 planned a TypedDict holding Pydantic models. Checkpointers serialise state, and deserialising arbitrary Python classes from storage is a known risk surface. LangGraph's `PostgresSaver.setup()` creates tables in the connection's schema, which is Supabase's REST-exposed `public` schema by default and would be writable without RLS. Phase 5 also has to orchestrate services that later phases implement.
- Decision:
  1. **State and nodes.**
     - `GenerationState` holds `model_dump(mode="json")` values. Each node re-validates its inputs with `load()`, so checkpoints are plain JSON.
     - Nodes are thin adapters over 12 injected service contracts (`app/graph/services.py`). 13 nodes: the plan's 12 plus `mark_failed`, which records why attempt limits were exhausted.
  2. **Bounds.**
     - Up to 2 brief rebuilds and 3 drafts per brief.
     - `recursion_limit` 40, against a LangGraph default of 10,007.
     - Exceeding a limit ends the run as `failed`, with a dead letter.
  3. **Checkpoints.**
     - Tables live in the private `langgraph` schema (migration 0006), with access revoked from the public roles and RLS enabled.
     - Connections use `autocommit`, `dict_row` and `prepare_threshold=None`.
     - `setup()` runs only inside the migration script's advisory lock.
  4. **Idempotency.**
     - Thread ID `post-<date>-<slot>`.
     - `claim_generation_slot` runs after the ledger row exists (FK). A completed slot is skipped, a failed slot gets a fresh thread (`delete_thread`), and an in-progress slot resumes its checkpoint.
     - A running brief is `researching`: the schema requires a topic for `generating` and `completed`, and the DraftStore records the topic (Phase 7).
- Consequences:
  - Cross-process resume is now verified against real Postgres (`tests/integration/test_workflow_postgres.py`), closing the D-007 open point.
  - The graph cannot produce a live draft until Phases 6–7 provide the topic, brief, writer, validator, originality, image and draft-store services. The research-context and pattern-selector services already exist.
  - Concurrent runs of the same slot are prevented by GitHub Actions concurrency groups (Phase 10), not by the database.

## D-019 — Image engine: planned diagrams, measured text, bundled fonts, Openverse by short phrases

- Date: 2026-12-04
- Status: Accepted (implements D-011 and D-015)
- Context:
  - Generated visuals are the primary image (D-015) and must be technically exact with no clipped labels (plan.md §9).
  - LinkedIn needs PNG/JPG, so SVG must be rasterised identically on Windows, GitHub runners and Streamlit Cloud.
  - Live checks (2026-12-04):
    - Openverse CC0/PDM search returned nothing for long phrases ("server rack data center") but 240 or more results for short nouns ("data center").
    - Models emit Unicode non-breaking hyphens (U+2011).
    - Pillow-measured widths came within about 1% of resvg's rendering.
- Decision:
  1. **Fonts.** IBM Plex Sans Regular and Bold, static TTFs from IBM's official repository with the OFL licence, are bundled in `app/images/fonts/`. Google Fonts ships only a variable font, and Pillow and resvg may handle variable weights differently, which would break measurement parity. resvg loads only these files (`skip_system_fonts=True`).
  2. **Text fitting** (`app/images/text.py`).
     - Text is measured with Pillow plus a 3% margin.
     - Word wrap prefers a smaller font size over breaking words. Only at the minimum size are words broken, then text truncated with an ellipsis.
     - Each text group shares one font size.
     - Unicode hyphen and space variants are normalised to ASCII. Glyphs outside the font (emoji) are dropped.
  3. **Templates.** Takeaway card, pipeline and comparison, at 1200x627 with a neutral palette. The output is escaped XML with no scripts or external references. A malformed comparison degrades to a card.
  4. **Visual planner.** One non-essential, low-effort LLM call per post produces the template, labels, `prefer_photo` and 3–5 short stock phrases. It must not add facts beyond the post.
  5. **Openverse.** The first three phrases are searched. Results that are not CC0/PDM, are mature, are narrower than 800px, or show people or brands are dropped. Relevance is the token overlap between phrases and the title plus tags.
  6. **Validation.**
     - Diagrams: well-formed SVG at the right size, and they render.
     - Photos: an SSRF-safe https fetch capped at 8 MB; the format decoded from the header; at least 800px wide; LinkedIn's pixel limit; aspect ratio 1.0–2.6.
     - Photo verdicts are memoised per URL.
  7. **Fallback.** A deterministic takeaway card (no LLM, no network) means every draft always has a valid image.
- Consequences: Storing up to N alternative candidates per post in `image_candidates` happens when a post exists, so it moves to the DraftStore (T7.9) and the dashboard's "change image" action (T8.4). Live T6.8 run: every sample topic got a valid visual. The planner chose diagrams over photos each time, and each topic had 28–52 relevant Openverse alternatives.

## D-020 — Visual content engine: design specs, ten formats, portrait default, quality gate

- Date: 2026-12-04
- Status: Accepted (extends D-019; supersedes its templates, canvas and fallback card, and the "1200 × 627 landscape" line of plan.md §9)
- Context:
  - The D-019 engine had three templates on one landscape canvas. They looked like generic slides, and its only check was "well-formed and renders".
  - The owner asked for an AI-powered visual engine:
    - ten formats, portrait 1080×1350 by default with square and landscape options;
    - a design system and readable type at feed size;
    - a quality gate with controlled correction or regeneration, and a high-resolution PNG;
    - no schema changes and no LLM-written SVG.
  - LinkedIn shows a 1080px image at about 555px in the feed (about 0.51×).
- Decision:
  1. **Design spec, not SVG.**
     - The LLM returns a `VisualDesign` (`app/schemas/image.py`): central message, audience, one of ten `VisualFormat`s, a canvas, a theme, header text, and up to 9 nodes and 12 edges.
     - Icons come from a closed `IconName` set.
     - All geometry, colours and icons come from code, so the SVG can never contain scripts, images or external references.
  2. **Design system** (`app/images/design.py`, `icons.py`).
     - Three canvases: portrait 1080×1350 (default), square 1080×1080, landscape 1200×627.
     - Three themes: editorial, technical and creative. Every text colour pair meets WCAG AA 4.5:1, enforced by a test.
     - Type scales never go below the readable minimum: 22px on portrait and square, 24px on landscape (11px displayed).
     - Icons are 21 hand-authored 24×24 stroke paths.
     - `SvgBuilder` annotates every text line with its container (`data-box`), its background (`data-bg`), and `data-fit` when a word was broken or text was truncated.
  3. **Ten layouts** (`app/images/svg_generator.py`): architecture, before/after, three-step, process flow, timeline, concept, statistics, myth vs fact, technical breakdown and editorial.
     - Each layout adapts to the canvas: architecture uses bands on tall canvases and columns on wide ones; statistics uses a hero, rows, a 2×2 grid, columns or percentage bars.
     - Text groups share one size, fitted jointly.
  4. **Quality gate** (`app/images/quality.py`). `design_problems` reads the SVG alone and checks:
     - well-formed XML and a supported canvas;
     - no forbidden tags or attributes, and only the bundled font;
     - every line inside its container and the canvas, with no broken words or truncation;
     - minimum font size, WCAG contrast and word density.

     `spec_problems` checks the design against the post:
     - the format's node minimum;
     - comparison items of at least 3 words;
     - every number in a statistic present in the post. Numbers are never invented, but "71% → 84%" built from quoted figures is allowed.
  5. **Controlled correction** (`VisualImageFinder`). The design is trimmed to its format's limits, then each option is tried in turn:
     1. the design as planned;
     2. compacted (details and subheadline dropped);
     3. reframed as portrait, which keeps every word;
     4. portrait and compacted.

     If none passes, the LLM gets one revision call with the exact problems, and that result is corrected the same way. If it still fails, the deterministic fallback is used (three-step or editorial, no LLM or network). A broken visual is never returned.
  6. **Export.** The validator renders a real PNG at 2× (2160×2700 for portrait) and checks its size; `render_png` defaults to 2×.
  7. **Retries.** Groq's HTTP 400 `json_validate_failed` describes one sampled generation, not the request, so it is retryable.
- Consequences:
  - **No schema change.** The SVG persists in `images.svg_markup`, and the PNG is re-rendered deterministically at upload time (T9.2). Storing PNG bytes would need a storage bucket or a new column.
  - **The content package** (caption = hook/body/takeaway, hashtags, CTA) is the existing `PostDraft`, and the graphic is attached to it.
  - **Carousels are not built.** They need LinkedIn's Documents API (multi-page PDF), which is outside the current publishing scope.
  - **Live check** (2026-12-04): six drafts through the real planner produced valid graphics in five formats, two canvases and both editorial and technical themes. One draft needed the statistics provenance fix above.

## D-021 — Content generation: index-only citations, deterministic guards around three LLM steps, shingle originality (resolves D-SIMILARITY, D-INJECTION)

- Date: 2026-12-04
- Status: Accepted
- Context:
  - Phase 7 implements the TopicSelector, BriefBuilder, PostWriter, PostValidator, OriginalityChecker and DraftStore contracts (D-018) within the free-tier budgets (D-008, D-014).
  - Live runs on 2026-12-04 exposed failures that unit tests could not:
    - the writer turned a source's "we fine-tuned…" into the account's own experience;
    - it left fact labels such as "(F0)" in the text, and computed new numbers ("17%" from "83% lower");
    - the judge listed argued positions as unsupported facts, so opinion posts could never pass;
    - the graph dropped validator feedback before the next draft;
    - Groq's per-minute token window produced 429s with a Retry-After longer than the gateway's 30 s cap.
- Decision:
  1. **Index-only citation (D-INJECTION).** Prompts present sources and brief items with indices and labels (F0, I0, O0). Models return indices only, and code maps them to stored IDs, dropping invented ones. A post's `source_ids` come from the facts it used and are never generated. Sources are delimited data that cannot close their wrapper. Llama Prompt Guard is not added, because injected text has no tool, ID or write channel to act through.
  2. **Deterministic around the LLM.**
     - The format rotates per slot: the least recently used of five morning or five evening formats.
     - Topic repeats are rejected by a Jaccard similarity of 0.5 or more on stemmed content words (6-character truncation), with one re-ask.
     - A topic without valid evidence becomes explicitly opinion-only (plan.md §8).
     - A repeated hook + structure gets one re-ask.
     - Citation markers are stripped as a meaning-preserving repair.
  3. **Validation split.**
     - Hard checks are deterministic: every significant number must appear in the brief; first-person past-tense actions count as fabricated experience; banned phrases, bait, CTA, length, paragraphs, markdown and markers are checked.
     - The judge only lists specific, checkable claims (products, results, numbers, prevalence) and maps them to F/I/O or to G (textbook knowledge). Reasoning and argued benefits are scored, not failed.
     - Research support (15 of 100 points) is the share of research claims backed by F or I. The minimum score is 80.
  4. **Routing.** Feedback survives a brief rebuild, so the writer sees it. Once brief attempts are spent, a factual failure gets a rewrite rather than failing at once. Every loop remains capped.
  5. **D-SIMILARITY.** Originality is the overlap coefficient of normalised word 5-grams, compared with cited sources and with posts from the last 60 days. The threshold is 0.3, and texts with fewer than 6 shingles are skipped. Calibration: a near-copy of a source summary scores above 0.6, and a paraphrase of the same facts below 0.1.
  6. **Persistence.** `save_generated_draft` (migration 0007) writes the brief, its sources, the image, the post, version 1 (with content hash) and the rank-1 candidate in one transaction. It is idempotent per brief. The diversity ledger reads the existing `content_diversity_ledger` view.
  7. **Operations.**
     - One script, `run_generation.py --slot`.
     - The generation date is the IST date (`CONTENT_TIMEZONE`).
     - The gateway waits up to 60 s on a 429, since Groq's token window is one minute.
     - Publishing returns an explicit failure until Phase 9.
  8. **Evaluation.** The labelled dataset plus deterministic checks run in CI and must agree with every label. The live evaluation stores a baseline per prompt version, and a test fails until the baseline matches the current `GENERATION_PROMPT_VERSION`.
- Consequences:
  - A slot run takes about 5–7 LLM calls and roughly 16–19K tokens on Groq.
  - The judge is the main source of variance: scores of 80–85 are typical for drafts that pass.
  - The 2026-12-04 morning draft was saved before the "(F0)" marker check was corrected, and still contains such markers. It should be edited or rejected at review.
  - **Groq daily token cap (verified 2026-12-04):** `openai/gpt-oss-120b` on the free tier allows 200,000 tokens per day on a rolling window. Its 429 message says "tokens per day (TPD): Limit 200000"; the response headers report only the per-minute window. Development runs exhausted it that day.
    - Normal operation is about 40–60K tokens per day: two slots plus research.
    - The gateway budgets daily *requests* (`GROQ_DAILY_REQUEST_LIMIT`), not daily tokens. A token budget is follow-up T7.12.
    - When the cap is hit, the OpenRouter `:free` fallback truncates the writer's and judge's output, so the run fails visibly (ledger row and dead letter) rather than saving a weak draft.
  - **Live evaluation:**
    - The first two live runs (prompts v1 and v5) measured 0% first-draft pass rates. They were caused by the judge treating reasoning as unsupported fact, which v5 and v6 fix.
    - The v6 run could not execute because of the token cap. The script now refuses to record a baseline unless every brief produced output.
    - The v6 baseline is pending (T7.10).

## D-022 — Dashboard: review actions as compare-and-set functions, an audit table, a loopback-only local identity

- Date: 2026-12-05
- Status: Accepted (implements D-004 and D-010 for Phase 8)
- Context:
  - The dashboard must let one reviewer approve, reject, edit, re-image and schedule posts.
  - An approval must bind exact text and an exact image, and any later change must invalidate it (plan.md §11).
  - Two browser tabs, or a stale screen, must never approve or overwrite content the reviewer did not see.
  - Rejection, scheduling and image changes had no audit record.
- Decision:
  1. **Atomic review actions** (migration 0008): `approve_post`, `reject_post`, `edit_post`, `change_post_image` and `schedule_post`.
     - Each locks the post and compares the status (and, for approvals and edits, the version, content hash and image) that the reviewer saw. A mismatch raises SQLSTATE `PT409`, which PostgREST returns as HTTP 409 and `ApprovalService` turns into `ReviewConflictError` ("reload").
     - Which transitions are legal stays in `app/schemas/post.py`, used by the service and by the UI to enable buttons. It is not duplicated in SQL.
  2. **Approvals.** An approval records the version, content hash, image and reviewer. An edit or image change revokes it and returns the post to review; rejection revokes it as well.
  3. **Audit.** An append-only `post_events` table, protected by a trigger, records every review action with its actor. Tests that approve run in a rolled-back throwaway schema, because approvals and events can never be deleted from the real schema.
  4. **Access (D-010).**
     - `st.login` with Google OIDC and `ALLOWED_EMAILS`, checked by the shell and again by every mutating service.
     - Locally, `DASHBOARD_DEV_EMAIL` is honoured only when the server is bound to loopback. That is server configuration, not request data, so no request can claim it remotely.
  5. **Reads.**
     - A post loads in one embedded PostgREST query; lists never fetch bodies or SVG.
     - Counts are exact head requests, and creator post counts use aggregate embedding (no N+1).
     - Read caches last 60–300 s and are cleared after every action; mutations are never cached.
  6. **Photos.** Openverse results without at least 3 tags, or with person, event or brand terms, are dropped. Openverse has no machine tags, so this is heuristic, and the studio asks the reviewer to confirm a photo shows no identifiable person or logo. The generated graphic stays the default.
  7. **Manual path.** Until Phase 9, the studio offers copy-ready text and a 2× PNG for posting manually (D-013). There is no Publish button that cannot work.
- Consequences:
  - On 2026-12-04 the two live drafts were approved through a local dashboard session that ran under the placeholder identity `reviewer@example.com`. Request logs show an interactive session; automated tests are ruled out by a write tripwire.
  - `docs/DEPLOYMENT.md` and `.env.example` now say that `DASHBOARD_DEV_EMAIL` must be the reviewer's own email, because it is what the audit trail records.
  - Regenerate and change topic need a slot to hold more than one post: an archived post plus a replacement. That requires relaxing `generated_posts.brief_id` uniqueness to non-archived posts, and keeping the old topic for de-duplication. Tracked as T8.12.

## D-023 — On-demand agent: research and write on the reviewer's topic, with a live task list

- Date: 2026-12-05
- Status: Accepted (the owner asked for it on 2026-12-05; output goes to the approval queue, by the owner's choice)
- Context:
  - The owner wanted to set a topic and the number of creators and posts, run the agent, and watch each task tick off as it finished, ending with the post.
  - Scheduled slots allow one brief per day each (plan.md §19).
- Decision:
  1. **Slot (migrations 0009–0010).**
     - A third `scheduled_slot`, `on_demand`, allows any number of briefs per day; uniqueness now applies to morning and evening only, through a partial index.
     - `daily_briefs.requested_topic` records the request and is required exactly for on-demand briefs.
     - `claim_generation_slot` refuses on-demand.
     - On-demand LangGraph threads include the brief ID.
  2. **Research follows the topic.**
     - Providers take an optional search term: GitHub free-text repository search, Hugging Face `search`, arXiv phrase within the AI categories, Bluesky query, dev.to tags from the topic's words. RSS stays fixed and relevance-filtered.
     - Scheduled runs are unchanged.
     - Shared builders (`topic_providers`, `creator_platforms`) serve the scheduled script and the agent.
     - Creator research looks back 7 days for on-demand runs, not 48 hours, because a chosen topic is often niche.
  3. **Evidence.** The generation context comes from full-text search over recent sources for the topic, widening to any-word matching when fewer than 3 sources match all words. The topic agent keeps the requested topic exactly and chooses only the angle and sources; there is no repeat check, because the reviewer chose the topic.
  4. **Live progress from the real graph.**
     - `GenerationWorkflow.start(on_task=...)` streams LangGraph task events; each node start or finish updates one task-list step, with a one-line result.
     - The page polls a thread-safe progress log every second while a background thread runs the job, so navigation cannot cut a run short.
     - One run at a time per server, because a run costs roughly 25–40K of Groq's 200K daily tokens.
     - When generation fails, the step where it stopped is marked failed with the reason.
  5. **Output.** The post is saved `pending_review` like a scheduled post, shown on the page with full studio actions, and listed in the Approval Studio and history.
- Consequences:
  - Two bugs were found by running it live.
    - Migration 0009 missed the `workflow_runs.scheduled_slot` check. The enum drift guard now also checks that table, migration 0010 fixed it, and an integration test runs two on-demand posts on one day against real Postgres.
    - A pre-graph failure left the task list silent; it is now marked.
  - In the live check on 2026-12-05, "AI agent memory" with 5 creators and 5 posts failed the quality gate at 79/100. With 10 creators and 10 posts it passed: 13 steps ticked, score 80/100, 1% overlap, saved for approval.
  - Creator research stored no posts for that topic even over 7 days. Why its filters dropped them is follow-up T8.14.
