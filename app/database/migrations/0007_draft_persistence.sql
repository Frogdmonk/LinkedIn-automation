-- 0007_draft_persistence.sql
-- Phase 7 (T7.9): persist a generated draft atomically and idempotently. No new tables:
-- the brief, its sources, the image, the post, its first version and its image candidate
-- are written to the existing 0001 tables in one transaction (a function body runs in the
-- caller's transaction, so any failure rolls everything back).

-- p_draft keys: brief_id, thread_id, topic, content_format, research_summary (jsonb),
-- source_ids (uuid[] as jsonb), image (jsonb), hook, body, takeaway, cta, hashtags,
-- content_hash, hook_type, structure, quality_score, originality_score, quality_breakdown.
create or replace function save_generated_draft(p_draft jsonb) returns uuid
language plpgsql
as $$
declare
    v_brief_id uuid := (p_draft ->> 'brief_id')::uuid;
    v_image jsonb := p_draft -> 'image';
    v_post_id uuid;
    v_image_id uuid;
begin
    -- Idempotent: if save_draft re-runs after a crash, return the post already stored.
    select id into v_post_id from generated_posts where brief_id = v_brief_id;
    if v_post_id is not null then
        return v_post_id;
    end if;

    update daily_briefs
    set topic = p_draft ->> 'topic',
        content_format = p_draft ->> 'content_format',
        research_summary = p_draft -> 'research_summary',
        generation_status = 'generating'
    where id = v_brief_id;
    if not found then
        raise exception 'brief % does not exist', v_brief_id;
    end if;

    insert into brief_sources (brief_id, research_source_id)
    select v_brief_id, value::uuid
    from jsonb_array_elements_text(p_draft -> 'source_ids')
    on conflict do nothing;

    -- The same Openverse asset is stored once (unique provider + asset_id); generated
    -- images have no asset_id and are always new rows.
    insert into images (provider, asset_id, image_url, landing_url, creator_name,
                        license_code, attribution_text, svg_markup, width, height)
    values (v_image ->> 'provider', v_image ->> 'asset_id', v_image ->> 'image_url',
            v_image ->> 'landing_url', v_image ->> 'creator_name', v_image ->> 'license_code',
            v_image ->> 'attribution_text', v_image ->> 'svg_markup',
            (v_image ->> 'width')::integer, (v_image ->> 'height')::integer)
    on conflict (provider, asset_id) do update set retrieved_at = now()
    returning id into v_image_id;

    insert into generated_posts (brief_id, thread_id, status, hook_type, structure,
                                 quality_score, originality_score, quality_breakdown, image_id)
    values (v_brief_id, p_draft ->> 'thread_id', 'pending_review', p_draft ->> 'hook_type',
            p_draft ->> 'structure', (p_draft ->> 'quality_score')::numeric,
            (p_draft ->> 'originality_score')::numeric, p_draft -> 'quality_breakdown',
            v_image_id)
    returning id into v_post_id;

    insert into post_versions (post_id, version, hook, body, takeaway, cta, hashtags,
                               content_hash)
    values (v_post_id, 1, p_draft ->> 'hook', p_draft ->> 'body', p_draft ->> 'takeaway',
            p_draft ->> 'cta',
            array(select jsonb_array_elements_text(p_draft -> 'hashtags')),
            p_draft ->> 'content_hash');

    insert into image_candidates (post_id, image_id, relevance_score, rank)
    values (v_post_id, v_image_id, (v_image ->> 'relevance_score')::numeric, 1);

    return v_post_id;
end;
$$;

revoke execute on function save_generated_draft(jsonb) from public;
do $$
begin
    if exists (select 1 from pg_roles where rolname = 'anon') then
        execute 'revoke execute on function save_generated_draft(jsonb) from anon, authenticated';
    end if;
    if exists (select 1 from pg_roles where rolname = 'service_role') then
        execute 'grant execute on function save_generated_draft(jsonb) to service_role';
    end if;
end;
$$;
