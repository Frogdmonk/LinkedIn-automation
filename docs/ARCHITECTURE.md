# Architecture

Status: **design baseline, 2026-12-04.** Components are marked ✅ when implemented. Everything else is planned and tracked in `TASKS.md`. The rationale for each decision lives in `DECISIONS.md` (D-nnn references below).

## 1. What the system does

Twice a day (08:00 and 18:00 IST) a scheduled job:

1. researches current GenAI and Agentic AI developments from permitted sources;
2. picks a topic that differs from recent posts and from the other slot that day;
3. writes one evidence-grounded LinkedIn draft;
4. attaches a visual generated from the post's own content (one of ten designed formats, quality-checked; D-020), or a CC0/public-domain photo from Openverse (D-015);
5. validates the draft;
6. saves it for review.

A human reviews, edits and approves each draft in a Streamlit dashboard. Publishing to LinkedIn happens **only when the user clicks Publish** (D-004). Nothing is ever posted automatically.

## 2. Deployment topology

```
 GitHub Actions (scheduled + manual)            Streamlit Community Cloud
 ┌──────────────────────────────────┐           ┌──────────────────────────────┐
 │ morning_generation  (02:30 UTC)  │           │ Dashboard (st.login + allow- │
 │ evening_generation  (12:30 UTC)  │           │ list, D-010)                 │
 │ manual_research     (dispatch)   │           │  • review / edit / approve   │
 │ health_check        (daily)      │           │  • Publish → resume graph    │
 │ db_backup           (weekly)     │           │  • copy / download fallback  │
 │ ci                  (push / PR)  │           └──────────────┬───────────────┘
 └───────────────┬──────────────────┘                          │
                 │ Supabase SDK (REST + RPC)  │ psycopg (session pooler, IPv4)
                 ▼                            ▼
          ┌────────────────────────────────────────────────┐
          │ Supabase Postgres (Free): source of truth      │
          │ app tables · RPC functions · LangGraph         │
          │ checkpoints · usage and run ledgers            │
          └────────────────────────────────────────────────┘
                 │ outbound HTTPS only, allowlisted hosts (SSRF guard ✅)
                 ▼
  Groq · OpenRouter · Openverse · GitHub · Hugging Face · arXiv · RSS · Bluesky · dev.to · LinkedIn (publish only)
```

- The dashboard and the scheduled jobs are independent. If the dashboard is asleep (Community Cloud sleeps apps after 12 hours without traffic), generation still runs.
- No component keeps state on local disk: GitHub runners and Streamlit containers are both ephemeral.
- The repository is public (D-005). Artifacts never contain secrets or content, and backups are encrypted.

## 3. Layers and modules

| Layer (plan.md §4) | Package | Responsibility |
|---|---|---|
| Core | `app/core/` | config, structured logging, errors ✅, hashing ✅, SSRF-safe URL validation ✅ |
| Schemas | `app/schemas/` | Pydantic domain models and enums, post lifecycle ✅ |
| Data access | `app/database/` | pooler-safe connection ✅, checksummed migrations ✅, initial schema ✅, repositories, RPC definitions |
| LLM | `app/llm/` | provider-independent gateway ✅ (Groq primary, OpenRouter `:free` fallback), budgets ✅, usage ledger ✅, model health check ✅ (D-008, D-016) |
| Research | `app/research/` | topic providers ✅ (GitHub, Hugging Face, arXiv, RSS), creator research ✅ (Bluesky, dev.to: 20 creators, top 10 posts in 48h), engagement-v1 scoring ✅, research ranking ✅, full-text-search retrieval ✅ (D-009, D-012, D-017) |
| Agents | `app/agents/` | creator discovery, research ingestion, engagement intelligence, content intelligence ✅, content generation ✅ (topic, brief, writer), post judge ✅, visual planner ✅ (D-021) |
| Images | `app/images/` | LLM design spec → deterministic SVG in ten formats and three canvases (portrait default) → quality gate with correction → 2× PNG ✅ (primary), Openverse CC0/PDM search ✅, validation ✅, deterministic fallback ✅ (D-011, D-015, D-019, D-020) |
| Orchestration | `app/graph/` | typed state ✅, 13 nodes over 12 service contracts ✅, bounded routing ✅, Postgres checkpoints in a private schema ✅, slot runner and ledger ✅ (D-007, D-018) |
| Publishing | `app/publishing/` | LinkedIn OAuth, image upload, post creation, publishing service (D-013) |
| Services | `app/services/` | content service and DraftStore ✅, post validation ✅, originality ✅, diversity ledger ✅, evaluation harness ✅, research ✅, approval service ✅, review support (advisory checks, validated photo search) ✅, research import ✅, on-demand agent ✅ (topic research, live progress, D-023) |
| UI | `app/dashboard/` | Streamlit pages ✅ (Approval Studio, Run agent with a live task list (D-023), Overview, Content History, Top Research, Trend Intelligence, Creator Intelligence, Settings): presentation only, every action calls a service; Google sign-in plus allowlist (D-010, D-022) |

Dependency direction: `dashboard → services → (graph, agents, publishing) → (llm, research, images) → (database, schemas, core)`. Lower layers never import higher ones.

## 4. Generation workflow (LangGraph)

```mermaid
flowchart TD
    A[load_research_context] --> B[discover_topics]
    B --> C[prepare_research_brief]
    C --> D[analyze_content_patterns]
    D --> E[generate_linkedin_post]
    E --> F{validate_post<br/>factuality + quality}
    F -- unsupported claims --> C
    F -- unsupported claims, brief cap reached --> E
    F -- quality issues --> E
    F -- ok --> G{check_originality}
    G -- too similar --> E
    G -- ok --> H[discover_relevant_image]
    H --> I{validate_image}
    I -- no valid visual --> J[deterministic fallback visual]
    I -- ok --> K[save_draft: pending_review]
    J --> K
    K --> L[[await_human_approval: interrupt]]
    L -- user clicks Publish --> M[publish_approved_post]
    L -- rejected / edited --> N((end))
```

- **State:** a `TypedDict` holding Pydantic domain models. Each node validates its own inputs and outputs (D-007).
- **Bounds:** an explicit `recursion_limit`, plus caps on loops back to the brief or generation, LLM calls per run and run duration. Hitting a cap ends the run as `failed`, with a ledger row and a dead letter.
- **Persistence:** the Postgres checkpointer through a psycopg connection we create (`prepare_threshold=None`, session pooler). `thread_id = post-{date}-{slot}`.
- **Approval:** the scheduled job stops at the interrupt. A Publish click in the dashboard resumes the same thread with `Command(resume=…)`. The resumed node re-runs, so everything before `interrupt()` is idempotent.
- **Slot idempotency:** before the graph starts, an RPC claims the `(generation_date, slot)` row, which has a unique constraint. A rerun resumes the existing thread or exits. The evening job never creates a morning post.
- **Generation services (Phase 7, D-021):**
  - **Topic:** the format rotates deterministically per slot. One LLM call picks the topic, angle and cited sources (by index). A deterministic overlap check rejects repeats of today's other post or recent topics. With no valid evidence, the post becomes explicitly opinion-only.
  - **Brief:** facts with source IDs, inferences and opinions, kept separate.
  - **Writer:** cites brief facts by index; source IDs are derived from them, never generated.
  - **Validation:** deterministic hard checks (grounded numbers, no fabricated first-person experience, writing rules), then an LLM judge that maps factual claims to brief items and scores the plan.md §10 rubric (minimum 80).
  - **Originality:** word-5-gram overlap with cited sources and recent posts.
  - **Persistence:** `save_generated_draft` writes everything in one transaction.
  - **Feedback:** the validator's issues reach the next brief *and* the next draft.
- **Generation date:** the date in `CONTENT_TIMEZONE` (IST), so the 08:00 and 18:00 IST runs share one date.

## 5. Data and integrity rules

- All writes that must be atomic (claim slot ✅, save draft ✅, approve ✅, reject ✅, edit with invalidation ✅, change image ✅, schedule ✅, start and finish publish) are Postgres functions called by RPC (D-006). Review actions are compare-and-set on the status and version the reviewer saw (D-022).
- Approvals store the version, text hash and image ID. Any edit creates a new version and invalidates the approval. Approval history is append-only.
- Research records carry provenance (source URL, collection method and time, permission status, retrieval status). Unavailable engagement metrics are `NULL`, never estimated.
- Deduplication order: source ID → canonical URL ✅ → content hash ✅ → normalised-text hash ✅, backed by unique constraints.
- Retrieval uses full-text search with metadata filters and hard limits. The LLM only ever sees the top-K records, never the 20K-record corpus.

## 6. LLM gateway

- One OpenAI-compatible httpx client and two provider profiles. Model IDs are configuration and are checked against the providers' `/models` endpoints by the health check.
- Structured output uses strict `json_schema` (Groq gpt-oss), then a bounded retry, then a controlled repair, then a recorded failure.
- On HTTP 429: honour `retry-after`, then exponential backoff with jitter, then fall back only while the fallback budget allows. Retries are always bounded.
- A daily request and token budget is enforced from the `llm_usage` ledger. Once exhausted, non-essential tasks stop and deterministic work continues.
- Deterministic work never calls an LLM: dedup, scoring, validation, scheduling.

## 7. Security model

| Threat | Control |
|---|---|
| SSRF through imported URLs or feeds | `validate_outbound_url` ✅: https only, no credentials, host allowlists, every resolved address must be public. Redirects are re-validated in the HTTP layer. |
| Prompt injection from research content | External text is delimited as data, LLM calls have no tools, outputs are schema-validated before any side effect, models cite sources and facts by index only (code maps indices to stored IDs and drops invented ones), and publishing sits behind a separate permission check. |
| Unauthorised publishing | Dashboard login plus allowlist, re-checked in services. Publishing requires a valid approval hash and an explicit click (D-004, D-010). |
| Secret leakage | Secrets live in environment variables or secret stores and are held as `SecretStr`. A log redaction filter strips them. Artifacts contain no content. The secret-file ignore test ✅ guards against commits. |
| Duplicate or uncertain publishing | Idempotency key per attempt, unique `external_post_id`, and reconciliation before any retry. |

## 8. Free-tier budgets

| Service | Limit relied on | Expected use |
|---|---|---|
| Groq | Developer-plan figures: 1K RPD, 200K TPD per model (free-plan figures unverified) | ~20 requests/day |
| OpenRouter `:free` | 20 RPM, 50 RPD | fallback only |
| Openverse (anonymous) | ~100/min, ~1,000/day (observed, undocumented) | ~10/day |
| Supabase Free | 500 MB DB, 5 GB egress, pauses after ~7 days idle | daily activity from the jobs; retention policy keeps the DB under the cap |
| GitHub Actions | free for public repositories | ~5 runs/day |
| LinkedIn | 150 member requests/day, 60-day tokens | ≤ 2 posts/day |

## 9. Known constraints

- LinkedIn: whether a "Share on LinkedIn" app may call `/rest/posts` and `/rest/images` must be confirmed with the first live call (T9.7). Tokens need manual re-authorisation every 60 days.
- The 100-creator, 20K-post research corpus depends on data the user supplies or exports. No compliant automated route exists to fetch it from LinkedIn.
- GitHub schedules are best-effort: they can be delayed or dropped, and the 60-day public-repository rule applies (D-005).
