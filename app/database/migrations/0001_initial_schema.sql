-- 0001_initial_schema.sql
-- Initial schema for the content intelligence platform (plan.md §12, DECISIONS D-006).
-- Conventions:
--   * Finite value sets are text + CHECK constraints (easier to evolve than enum types).
--   * Every engagement metric is nullable: unavailable values are NULL, never estimated.
--   * RLS is enabled on every table with no policies: only the server-side secret key
--     (which bypasses RLS) can access data; publishable/anon keys see nothing.
--   * Atomic multi-row operations are added as RPC functions alongside the services that
--     call them (claim slot, approve, publish), not here.

-- ---------------------------------------------------------------- shared helpers
create or replace function set_updated_at() returns trigger
language plpgsql as $$
begin
    new.updated_at = now();
    return new;
end;
$$;

-- ---------------------------------------------------------------- creators
create table creators (
    id                uuid primary key default gen_random_uuid(),
    display_name      text not null check (length(btrim(display_name)) > 0),
    profile_url       text not null unique,          -- canonical form (app/core/hashing.py)
    relevance_score   numeric(5, 2) check (relevance_score between 0 and 100),
    discovery_source  text not null,
    access_status     text not null default 'unverified' check (access_status in (
                          'unverified', 'public_metadata_only', 'user_provided',
                          'authorized', 'unavailable')),
    notes             text,
    is_sample         boolean not null default false,  -- development fixture, never real data
    last_verified_at  timestamptz,
    created_at        timestamptz not null default now(),
    updated_at        timestamptz not null default now()
);
create index creators_relevance_idx on creators (relevance_score desc nulls last);
create trigger creators_updated_at before update on creators
    for each row execute function set_updated_at();

create table creator_categories (
    creator_id  uuid not null references creators (id) on delete cascade,
    category    text not null check (category in (
                    'generative_ai', 'agentic_ai', 'rag_vector_db', 'ai_engineering',
                    'ai_research', 'ai_founders', 'ai_educators')),
    primary key (creator_id, category)
);
create index creator_categories_category_idx on creator_categories (category);

-- ---------------------------------------------------------------- research sources
create table research_sources (
    id                     uuid primary key default gen_random_uuid(),
    source_type            text not null check (source_type in (
                               'primary', 'official_docs', 'peer_reviewed',
                               'technical_publication', 'creator_content', 'user_provided')),
    source_url             text not null,
    canonical_url          text not null unique,
    source_title           text,
    publisher              text,
    summary                text,
    publication_date       timestamptz,
    collected_at           timestamptz not null default now(),
    collection_method      text not null check (collection_method in (
                               'csv_import', 'json_import', 'manual_url', 'user_text',
                               'github_api', 'huggingface_api', 'arxiv_api', 'rss',
                               'authorized_api')),
    permission_status      text not null check (permission_status in (
                               'user_provided', 'authorized', 'public_license',
                               'public_metadata', 'unknown')),
    retrieval_status       text not null check (retrieval_status in (
                               'retrieved', 'discovered_only', 'unavailable', 'failed')),
    reliability_score      numeric(5, 2) check (reliability_score between 0 and 100),
    retrieval_fingerprint  text,                     -- hash of last fetched payload
    metadata               jsonb not null default '{}'::jsonb,
    fts                    tsvector generated always as (
                               to_tsvector('english',
                                   coalesce(source_title, '') || ' ' || coalesce(summary, ''))
                           ) stored
);
create index research_sources_fts_idx on research_sources using gin (fts);
create index research_sources_published_idx on research_sources (publication_date desc nulls last);
create index research_sources_type_idx on research_sources (source_type);

-- ---------------------------------------------------------------- research posts
create table research_posts (
    id                  uuid primary key default gen_random_uuid(),
    creator_id          uuid references creators (id) on delete set null,
    source_id           uuid references research_sources (id) on delete set null,
    platform_post_id    text unique,                 -- source ID when the platform provides one
    source_url          text,
    canonical_url       text unique,
    content             text not null check (length(btrim(content)) > 0),
    content_hash        text not null unique,
    normalized_hash     text not null unique,        -- near-duplicate guard
    post_date           timestamptz,
    collected_at        timestamptz not null default now(),
    metrics_observed_at timestamptz,
    reactions           integer check (reactions >= 0),
    comments            integer check (comments >= 0),
    reposts             integer check (reposts >= 0),
    views               integer check (views >= 0),
    follower_count      integer check (follower_count >= 0),
    engagement_score    numeric(8, 4),
    engagement_method   text,                        -- how the score was computed
    quality_score       numeric(5, 2) check (quality_score between 0 and 100),
    topic               text,
    access_method       text not null check (access_method in (
                            'csv_import', 'json_import', 'manual_url', 'user_text',
                            'authorized_api')),
    provenance_status   text not null check (provenance_status in (
                            'user_provided', 'authorized', 'public_license', 'unknown')),
    is_sample           boolean not null default false,
    fts                 tsvector generated always as (to_tsvector('english', content)) stored,
    -- A score is only meaningful together with the method that produced it.
    check (engagement_score is null or engagement_method is not null),
    -- Metrics require an observation timestamp.
    check ((reactions is null and comments is null and reposts is null and views is null)
           or metrics_observed_at is not null)
);
create index research_posts_fts_idx on research_posts using gin (fts);
create index research_posts_creator_idx on research_posts (creator_id, post_date desc);
create index research_posts_engagement_idx on research_posts (engagement_score desc nulls last);
create index research_posts_topic_idx on research_posts (topic);

-- ---------------------------------------------------------------- content patterns
create table content_patterns (
    id                     uuid primary key default gen_random_uuid(),
    pattern_name           text not null unique,
    description            text not null,
    topic                  text,
    evidence_count         integer not null check (evidence_count >= 0),
    supporting_source_ids  uuid[] not null default '{}',
    confidence_score       numeric(4, 3) not null check (confidence_score between 0 and 1),
    last_observed_at       timestamptz,
    created_at             timestamptz not null default now(),
    updated_at             timestamptz not null default now(),
    -- plan.md §5: one post is never sufficient evidence for a general rule.
    check (evidence_count >= 2)
);
create trigger content_patterns_updated_at before update on content_patterns
    for each row execute function set_updated_at();

-- ---------------------------------------------------------------- execution ledger
create table workflow_runs (
    id               uuid primary key default gen_random_uuid(),   -- execution ID
    workflow         text not null,
    generation_date  date,
    scheduled_slot   text check (scheduled_slot in ('morning', 'evening')),
    stage            text,
    status           text not null default 'running' check (status in (
                         'running', 'succeeded', 'failed', 'skipped')),
    provider         text,
    input_tokens     integer not null default 0 check (input_tokens >= 0),
    output_tokens    integer not null default 0 check (output_tokens >= 0),
    failure_reason   text,
    started_at       timestamptz not null default now(),
    completed_at     timestamptz,
    check (status = 'running' or completed_at is not null),
    check (status <> 'failed' or failure_reason is not null)
);
create index workflow_runs_recent_idx on workflow_runs (workflow, started_at desc);
create index workflow_runs_status_idx on workflow_runs (status, started_at desc);

create table dead_letters (
    id            uuid primary key default gen_random_uuid(),
    execution_id  uuid references workflow_runs (id) on delete set null,
    job_type      text not null,
    payload       jsonb not null default '{}'::jsonb,
    error         text not null,
    created_at    timestamptz not null default now(),
    resolved_at   timestamptz
);
create index dead_letters_open_idx on dead_letters (created_at desc) where resolved_at is null;

-- ---------------------------------------------------------------- daily briefs (generation slots)
create table daily_briefs (
    id                 uuid primary key default gen_random_uuid(),
    generation_date    date not null,
    scheduled_slot     text not null check (scheduled_slot in ('morning', 'evening')),
    topic              text,
    content_format     text check (content_format in (
                           'technical_explainer', 'implementation_lesson', 'industry_observation',
                           'engineering_opinion', 'research_summary', 'architecture_breakdown',
                           'project_lesson', 'myth_vs_reality', 'release_lessons',
                           'technical_comparison')),
    research_summary   jsonb,                        -- facts (with source refs), inferences, opinions
    generation_status  text not null default 'claimed' check (generation_status in (
                           'claimed', 'researching', 'generating', 'completed', 'failed')),
    execution_id       uuid references workflow_runs (id) on delete set null,
    created_at         timestamptz not null default now(),
    updated_at         timestamptz not null default now(),
    -- Idempotency: exactly one brief per slot per day (plan.md §19).
    unique (generation_date, scheduled_slot),
    check (generation_status in ('claimed', 'researching', 'failed') or topic is not null)
);
create trigger daily_briefs_updated_at before update on daily_briefs
    for each row execute function set_updated_at();

-- A brief cites research sources or research posts (exactly one per row).
create table brief_sources (
    brief_id          uuid not null references daily_briefs (id) on delete cascade,
    research_source_id uuid references research_sources (id) on delete restrict,
    research_post_id  uuid references research_posts (id) on delete restrict,
    check (num_nonnulls(research_source_id, research_post_id) = 1)
);
create unique index brief_sources_source_uq on brief_sources (brief_id, research_source_id)
    where research_source_id is not null;
create unique index brief_sources_post_uq on brief_sources (brief_id, research_post_id)
    where research_post_id is not null;

-- ---------------------------------------------------------------- images
create table images (
    id                uuid primary key default gen_random_uuid(),
    provider          text not null check (provider in ('generated', 'openverse')),
    asset_id          text,                          -- provider's ID; null for generated
    image_url         text,                          -- original file URL (photos)
    landing_url       text,                          -- provider page for license verification
    creator_name      text,
    creator_url       text,
    license_code      text check (license_code in ('cc0', 'pdm', 'original')),
    license_url       text,
    attribution_text  text,
    svg_markup        text,                          -- deterministic diagram source (generated)
    width             integer check (width > 0),
    height            integer check (height > 0),
    mime_type         text,
    retrieved_at      timestamptz not null default now(),
    unique (provider, asset_id),
    check (
        (provider = 'generated' and svg_markup is not null and license_code = 'original')
        or (provider <> 'generated' and image_url is not null and landing_url is not null
            and license_code in ('cc0', 'pdm'))
    )
);

-- ---------------------------------------------------------------- generated posts
create table generated_posts (
    id                 uuid primary key default gen_random_uuid(),
    brief_id           uuid not null unique references daily_briefs (id) on delete restrict,
    thread_id          text not null unique,         -- LangGraph thread (D-007)
    status             text not null default 'generating' check (status in (
                           'generating', 'pending_review', 'approved', 'rejected', 'scheduled',
                           'publishing', 'published', 'failed', 'archived')),
    current_version    integer not null default 1 check (current_version >= 1),
    hook_type          text,                         -- diversity ledger dimensions
    structure          text,
    quality_score      numeric(5, 2) check (quality_score between 0 and 100),
    originality_score  numeric(5, 2) check (originality_score between 0 and 100),
    quality_breakdown  jsonb,
    image_id           uuid references images (id) on delete set null,
    scheduled_for      timestamptz,                  -- reminder only; never auto-publishes (D-004)
    created_at         timestamptz not null default now(),
    updated_at         timestamptz not null default now(),
    check (status <> 'scheduled' or scheduled_for is not null)
);
create index generated_posts_status_idx on generated_posts (status, created_at desc);
create index generated_posts_recent_idx on generated_posts (created_at desc);
create trigger generated_posts_updated_at before update on generated_posts
    for each row execute function set_updated_at();

create table post_versions (
    post_id       uuid not null references generated_posts (id) on delete cascade,
    version       integer not null check (version >= 1),
    hook          text not null,
    body          text not null check (length(btrim(body)) > 0),
    takeaway      text,
    cta           text,
    hashtags      text[] not null default '{}' check (cardinality(hashtags) <= 10),
    content_hash  text not null,                     -- hash of the full rendered post
    edited_by     text,                              -- null = generated by the system
    created_at    timestamptz not null default now(),
    primary key (post_id, version)
);

create table image_candidates (
    post_id          uuid not null references generated_posts (id) on delete cascade,
    image_id         uuid not null references images (id) on delete cascade,
    relevance_score  numeric(5, 2) check (relevance_score between 0 and 100),
    rank             smallint not null check (rank >= 1),
    primary key (post_id, image_id),
    unique (post_id, rank)
);

-- ---------------------------------------------------------------- approvals (append-only)
create table approvals (
    id                uuid primary key default gen_random_uuid(),
    post_id           uuid not null,
    approved_version  integer not null,
    content_hash      text not null,
    image_id          uuid references images (id) on delete restrict,
    approved_by       text not null,
    approved_at       timestamptz not null default now(),
    revoked_at        timestamptz,
    revoke_reason     text,
    foreign key (post_id, approved_version) references post_versions (post_id, version),
    check ((revoked_at is null) = (revoke_reason is null))
);
-- At most one active approval per post.
create unique index approvals_one_active_uq on approvals (post_id) where revoked_at is null;

-- Approval history is an audit trail: rows are never deleted and only the revocation
-- fields may be set, once (CLAUDE.md §12).
create or replace function approvals_append_only() returns trigger
language plpgsql as $$
begin
    if tg_op = 'DELETE' then
        raise exception 'approvals are append-only';
    end if;
    if old.revoked_at is not null
       or (new.post_id, new.approved_version, new.content_hash, new.image_id,
           new.approved_by, new.approved_at)
          is distinct from
          (old.post_id, old.approved_version, old.content_hash, old.image_id,
           old.approved_by, old.approved_at) then
        raise exception 'approvals are append-only: only an active approval can be revoked';
    end if;
    return new;
end;
$$;
create trigger approvals_append_only before update or delete on approvals
    for each row execute function approvals_append_only();

-- ---------------------------------------------------------------- publishing
create table publishing_logs (
    id                 uuid primary key default gen_random_uuid(),
    post_id            uuid not null references generated_posts (id) on delete restrict,
    approval_id        uuid not null references approvals (id) on delete restrict,
    idempotency_key    text not null unique,
    provider           text not null check (provider in ('linkedin', 'manual')),
    status             text not null default 'started' check (status in (
                           'started', 'succeeded', 'failed', 'uncertain')),
    external_post_id   text unique,
    response_metadata  jsonb not null default '{}'::jsonb,
    error_message      text,
    started_at         timestamptz not null default now(),
    published_at       timestamptz,
    -- Never "published" without a confirmed external ID and timestamp (plan.md §11).
    check (status <> 'succeeded' or (published_at is not null
                                     and (provider = 'manual' or external_post_id is not null)))
);
-- A post can be successfully published at most once.
create unique index publishing_logs_one_success_uq on publishing_logs (post_id)
    where status = 'succeeded';
create index publishing_logs_post_idx on publishing_logs (post_id, started_at desc);

-- ---------------------------------------------------------------- LLM usage ledger
create table llm_usage (
    id                  bigint generated always as identity primary key,
    execution_id        uuid references workflow_runs (id) on delete set null,
    provider            text not null check (provider in ('groq', 'openrouter')),
    model               text not null,
    task_name           text not null,
    input_tokens        integer not null default 0 check (input_tokens >= 0),
    output_tokens       integer not null default 0 check (output_tokens >= 0),
    duration_ms         integer not null check (duration_ms >= 0),
    request_status      text not null check (request_status in (
                            'success', 'error', 'rate_limited', 'invalid_output', 'timeout')),
    estimated_cost_usd  numeric(10, 6) not null default 0 check (estimated_cost_usd >= 0),
    error_code          text,
    created_at          timestamptz not null default now()
);
create index llm_usage_daily_idx on llm_usage (provider, created_at desc);

-- ---------------------------------------------------------------- diversity ledger (plan.md §10)
create view content_diversity_ledger as
select gp.id as post_id,
       db.generation_date,
       db.scheduled_slot,
       db.topic,
       db.content_format,
       gp.hook_type,
       gp.structure,
       gp.status
from generated_posts gp
join daily_briefs db on db.id = gp.brief_id;

-- ---------------------------------------------------------------- row level security
alter table creators enable row level security;
alter table creator_categories enable row level security;
alter table research_sources enable row level security;
alter table research_posts enable row level security;
alter table content_patterns enable row level security;
alter table workflow_runs enable row level security;
alter table dead_letters enable row level security;
alter table daily_briefs enable row level security;
alter table brief_sources enable row level security;
alter table images enable row level security;
alter table generated_posts enable row level security;
alter table post_versions enable row level security;
alter table image_candidates enable row level security;
alter table approvals enable row level security;
alter table publishing_logs enable row level security;
alter table llm_usage enable row level security;
-- Views run with the owner's rights by default; make the ledger respect RLS of the caller.
alter view content_diversity_ledger set (security_invoker = true);
