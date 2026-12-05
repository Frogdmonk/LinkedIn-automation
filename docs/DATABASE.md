# Database

Supabase Postgres 17 (Free plan) is the single source of truth (plan.md §15). The schema lives in versioned SQL migrations under `app/database/migrations/`. Design decisions are in DECISIONS.md, chiefly D-006.

## Access paths

| Path | Used by | Notes |
|---|---|---|
| Supabase SDK (REST + RPC) with `SUPABASE_SECRET_KEY` | application reads and writes (repositories, T2.10) | server-side only; the secret key bypasses RLS |
| psycopg through the **session pooler** with `SUPABASE_DB_URL` | migrations, LangGraph checkpointer | IPv4, port 5432; `prepare_threshold=None`; connection errors are sanitised (`app/database/client.py`) |

The publishable (anon) key is not used anywhere. RLS is enabled on every table and no policies exist, so a publishable key can read and write nothing.

## Applying migrations

```bash
uv run python scripts/check_config.py               # database must show "configured"
uv run python scripts/migrate_database.py --dry-run  # list pending migrations
uv run python scripts/migrate_database.py           # apply them
```

- Each migration runs in its own transaction, so a failure leaves no partial schema.
- Applied migrations are recorded with a SHA-256 checksum in `schema_migrations`. **Never edit an applied migration.** The runner refuses to continue if a checksum changes. Add `NNNN_description.sql` instead.
- A Postgres advisory lock serialises concurrent runs.
- Migrations never run at application startup (CLAUDE.md §12).

## Tables

| Table | Purpose | Key integrity rules |
|---|---|---|
| `creators`, `creator_categories` | research creator registry (up to 100) | canonical `profile_url` unique; seven category codes; `is_sample` flags fixtures |
| `research_sources` | articles, papers, repos, releases, feeds | canonical URL unique; provenance (method, permission, retrieval status); full-text-search `fts` column with GIN index |
| `research_posts` | eligible creator posts | dedup on `platform_post_id`, `canonical_url`, `content_hash`, `normalized_hash`; **every metric nullable**; metrics require `metrics_observed_at`; a score requires its `engagement_method` |
| `content_patterns` | reusable writing strategies | `evidence_count >= 2`: one post is never a rule |
| `daily_briefs`, `brief_sources` | one research brief per generation slot | **unique `(generation_date, scheduled_slot)` for morning and evening** (partial index, 0009): the evening run cannot create a second morning post. `on_demand` briefs (D-023) can be many per day and require `requested_topic`. Each source link references exactly one source or post |
| `generated_posts`, `post_versions` | drafts and every edit | one post per brief; LangGraph `thread_id` unique; status limited to the nine plan.md §11 values; `scheduled` requires `scheduled_for` (a reminder only, D-004) |
| `images`, `image_candidates` | visuals and ranked alternatives per post | providers `generated` (requires SVG, licence `original`) or `openverse` (requires CC0/PDM licence and a landing URL, D-015); `(provider, asset_id)` unique, so no re-downloads |
| `post_events` | review audit trail (0008) | one row per approve, reject, edit, image change or schedule, with its actor; **append-only trigger** |
| `approvals` | approval audit trail | references an existing post version; at most one active approval per post; **append-only trigger**: no deletes, and only one-time revocation |
| `publishing_logs` | every publish attempt | unique idempotency key; `succeeded` requires `published_at`, plus an external post ID for LinkedIn; at most one success per post |
| `workflow_runs`, `dead_letters` | execution ledger and unrecoverable jobs | finished runs need `completed_at`; failed runs need a reason |
| `llm_usage` | per-call token and cost ledger | used for daily budget enforcement |
| `content_diversity_ledger` (view) | recent topics, formats, hooks and structures | `security_invoker` view over posts and briefs |
| `schema_migrations` | migration ledger | managed by the runner |

Atomic multi-row operations are Postgres functions, added with the services that call them. Each is executable only by the service role.

| Function | Migration | What it does |
|---|---|---|
| `claim_generation_slot(date, slot, execution_id)` | 0006 | claims a slot, or reports that it is in progress or done; a failed slot is reset for a fresh retry |
| `approve_post`, `reject_post`, `edit_post`, `change_post_image`, `schedule_post` | 0008 | review actions (D-022): each locks the post and compares the status (and version, hash and image for approvals and edits) the reviewer saw. A mismatch raises `PT409` (HTTP 409). An edit or image change revokes the active approval and returns the post to review. Each action writes a `post_events` row |
| `save_generated_draft(jsonb)` | 0007 | in one transaction: records the brief (topic, format, research summary), links its sources, stores the image (an Openverse asset once), and creates the `pending_review` post, its version 1 with the content hash, and its rank-1 image candidate. **Idempotent:** a re-run returns the post already stored for the brief |

Publishing functions follow in T9.4. The LangGraph checkpointer creates its own tables via `setup()`, run by the migration script.

## Verification

`tests/integration/test_schema.py` applies every migration into a throwaway schema inside one transaction against the configured database, checks each constraint above, and rolls back, leaving nothing behind. The test is skipped when no database is configured (CI).

## Retention and size

The Free plan caps the database at 500 MB. A retention policy (archiving old research posts and pruning `llm_usage`) is defined with the research engine in Phase 4. Backups are weekly encrypted `pg_dump`s (T10.8, D-005), because the Free plan includes none.
