-- 0004_creator_platforms.sql
-- Creator research on platforms with official public APIs (D-017): Bluesky and dev.to.
-- LinkedIn offers no API for reading other members' posts, and scraping is forbidden.

-- ---------------------------------------------------------------- platforms
alter table creators
    add column platform text not null default 'other'
        check (platform in ('bluesky', 'devto', 'linkedin', 'other')),
    add column platform_handle text;
create unique index creators_platform_handle_uq on creators (platform, platform_handle)
    where platform_handle is not null;

alter table research_posts
    add column platform text check (platform in ('bluesky', 'devto', 'linkedin', 'other'));
create index research_posts_platform_recent_idx on research_posts (platform, post_date desc);

-- ---------------------------------------------------------------- "public_api" provenance
-- Data read through a platform's official, documented public API (no scraping).
alter table creators drop constraint creators_access_status_check;
alter table creators add constraint creators_access_status_check check (access_status in (
    'unverified', 'public_metadata_only', 'user_provided', 'authorized', 'unavailable',
    'public_api'));

alter table research_posts drop constraint research_posts_access_method_check;
alter table research_posts add constraint research_posts_access_method_check check (access_method in (
    'csv_import', 'json_import', 'manual_url', 'user_text', 'authorized_api', 'public_api'));

alter table research_posts drop constraint research_posts_provenance_status_check;
alter table research_posts add constraint research_posts_provenance_status_check check (provenance_status in (
    'user_provided', 'authorized', 'public_license', 'unknown', 'public_api'));

-- ---------------------------------------------------------------- refreshable platform posts
-- Insert platform posts or refresh the metrics of ones already stored (matched on
-- platform_post_id). A row colliding on another unique key (same text or URL under a
-- different ID) is skipped rather than failing the batch. Returns rows inserted or updated.
create or replace function upsert_platform_posts(p_rows jsonb) returns integer
language plpgsql
as $$
declare
    r record;
    affected integer := 0;
begin
    for r in
        select * from jsonb_to_recordset(p_rows) as x (
            creator_id uuid, platform text, platform_post_id text, source_url text,
            canonical_url text, content text, content_hash text, normalized_hash text,
            post_date timestamptz, metrics_observed_at timestamptz, reactions integer,
            comments integer, reposts integer, views integer, follower_count integer,
            engagement_score numeric, engagement_method text, topic text,
            access_method text, provenance_status text, is_sample boolean
        )
    loop
        begin
            insert into research_posts (
                creator_id, platform, platform_post_id, source_url, canonical_url, content,
                content_hash, normalized_hash, post_date, metrics_observed_at, reactions,
                comments, reposts, views, follower_count, engagement_score,
                engagement_method, topic, access_method, provenance_status, is_sample
            ) values (
                r.creator_id, r.platform, r.platform_post_id, r.source_url, r.canonical_url,
                r.content, r.content_hash, r.normalized_hash, r.post_date,
                r.metrics_observed_at, r.reactions, r.comments, r.reposts, r.views,
                r.follower_count, r.engagement_score, r.engagement_method, r.topic,
                r.access_method, r.provenance_status, coalesce(r.is_sample, false)
            )
            on conflict (platform_post_id) do update set
                reactions = excluded.reactions,
                comments = excluded.comments,
                reposts = excluded.reposts,
                views = excluded.views,
                metrics_observed_at = excluded.metrics_observed_at,
                engagement_score = excluded.engagement_score,
                engagement_method = excluded.engagement_method,
                topic = excluded.topic,
                creator_id = coalesce(excluded.creator_id, research_posts.creator_id);
            affected := affected + 1;
        exception when unique_violation then
            null;  -- duplicate on content/URL under another ID: keep the existing row
        end;
    end loop;
    return affected;
end;
$$;

revoke execute on function upsert_platform_posts(jsonb) from public;
do $$
begin
    if exists (select 1 from pg_roles where rolname = 'anon') then
        execute 'revoke execute on function upsert_platform_posts(jsonb) from anon, authenticated';
    end if;
    if exists (select 1 from pg_roles where rolname = 'service_role') then
        execute 'grant execute on function upsert_platform_posts(jsonb) to service_role';
    end if;
end;
$$;
