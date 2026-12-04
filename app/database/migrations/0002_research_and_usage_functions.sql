-- 0002_research_and_usage_functions.sql
-- RPC functions used by the research and LLM-usage repositories (D-006).
-- Functions are callable only with the server-side secret key (service_role).

-- Insert research posts, silently skipping any row that conflicts on ANY unique key
-- (platform_post_id, canonical_url, content_hash, normalized_hash), including duplicates
-- inside the same batch. A REST upsert can only target one constraint, hence this function.
-- Returns the number of rows actually inserted.
create or replace function insert_research_posts(p_rows jsonb) returns integer
language sql
as $$
    with inserted as (
        insert into research_posts (
            creator_id, source_id, platform_post_id, source_url, canonical_url, content,
            content_hash, normalized_hash, post_date, metrics_observed_at, reactions,
            comments, reposts, views, follower_count, topic, access_method,
            provenance_status, is_sample
        )
        select r.creator_id, r.source_id, r.platform_post_id, r.source_url, r.canonical_url,
               r.content, r.content_hash, r.normalized_hash, r.post_date,
               r.metrics_observed_at, r.reactions, r.comments, r.reposts, r.views,
               r.follower_count, r.topic, r.access_method, r.provenance_status,
               coalesce(r.is_sample, false)
        from jsonb_to_recordset(p_rows) as r (
            creator_id uuid, source_id uuid, platform_post_id text, source_url text,
            canonical_url text, content text, content_hash text, normalized_hash text,
            post_date timestamptz, metrics_observed_at timestamptz, reactions integer,
            comments integer, reposts integer, views integer, follower_count integer,
            topic text, access_method text, provenance_status text, is_sample boolean
        )
        on conflict do nothing
        returning 1
    )
    select count(*)::integer from inserted;
$$;

-- Per-provider request and token totals since a point in time (daily budget checks).
create or replace function llm_usage_totals(p_since timestamptz)
returns table (provider text, requests bigint, input_tokens bigint, output_tokens bigint)
language sql
stable
as $$
    select u.provider, count(*), coalesce(sum(u.input_tokens), 0), coalesce(sum(u.output_tokens), 0)
    from llm_usage u
    where u.created_at >= p_since
    group by u.provider;
$$;

-- Postgres grants EXECUTE to PUBLIC by default and Supabase exposes functions over REST:
-- restrict both functions to the server-side role.
revoke execute on function insert_research_posts(jsonb) from public;
revoke execute on function llm_usage_totals(timestamptz) from public;
do $$
begin
    if exists (select 1 from pg_roles where rolname = 'anon') then
        execute 'revoke execute on function insert_research_posts(jsonb) from anon, authenticated';
        execute 'revoke execute on function llm_usage_totals(timestamptz) from anon, authenticated';
    end if;
    if exists (select 1 from pg_roles where rolname = 'service_role') then
        execute 'grant execute on function insert_research_posts(jsonb) to service_role';
        execute 'grant execute on function llm_usage_totals(timestamptz) to service_role';
    end if;
end;
$$;
