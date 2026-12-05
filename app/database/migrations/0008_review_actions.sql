-- 0008_review_actions.sql
-- Phase 8 (T8.10): atomic review actions for the dashboard, and their audit trail.
--
-- Every action is a compare-and-set. The caller passes the status (and, for edits and
-- approvals, the version) it showed the reviewer. The function locks the post and fails
-- with SQLSTATE PT409 (HTTP 409 through PostgREST) if anything changed, so a stale screen
-- can never approve or overwrite newer content. Which transitions are legal is decided by
-- the application's transition table (app/schemas/post.py), not duplicated here.

-- ---------------------------------------------------------------- audit trail
-- Append-only log of review actions that have no other record (rejection, scheduling,
-- image changes); approvals and edits are also audited by `approvals` and `post_versions`.
create table post_events (
    id          bigint generated always as identity primary key,
    post_id     uuid not null references generated_posts (id) on delete cascade,
    event       text not null check (event in (
                    'approved', 'rejected', 'edited', 'image_changed', 'scheduled')),
    actor       text not null check (length(btrim(actor)) > 0),
    detail      jsonb not null default '{}'::jsonb,
    created_at  timestamptz not null default now()
);
create index post_events_post_idx on post_events (post_id, created_at desc);
alter table post_events enable row level security;

create or replace function post_events_append_only() returns trigger
language plpgsql
as $$
begin
    raise exception 'post_events is append-only';
end;
$$;
create trigger post_events_no_update before update or delete on post_events
    for each row execute function post_events_append_only();

-- ---------------------------------------------------------------- shared helpers
-- Lock the post and check the status the reviewer saw.
create or replace function _lock_post(p_post_id uuid, p_expected_status text)
returns generated_posts
language plpgsql
as $$
declare
    v_post generated_posts;
begin
    select * into v_post from generated_posts where id = p_post_id for update;
    if not found then
        raise exception 'Post % does not exist', p_post_id using errcode = 'PT404';
    end if;
    if v_post.status <> p_expected_status then
        raise exception 'The post is now %, not %: reload it', v_post.status, p_expected_status
            using errcode = 'PT409';
    end if;
    return v_post;
end;
$$;

-- Revoke the active approval, if any (approvals allow exactly one revocation).
create or replace function _revoke_approval(p_post_id uuid, p_reason text) returns void
language sql
as $$
    update approvals set revoked_at = now(), revoke_reason = p_reason
    where post_id = p_post_id and revoked_at is null;
$$;

-- ---------------------------------------------------------------- actions
create or replace function approve_post(
    p_post_id uuid, p_version integer, p_content_hash text, p_image_id uuid, p_actor text
) returns uuid
language plpgsql
as $$
declare
    v_post generated_posts := _lock_post(p_post_id, 'pending_review');
    v_hash text;
    v_approval_id uuid;
begin
    select content_hash into v_hash
    from post_versions where post_id = p_post_id and version = v_post.current_version;
    if v_post.current_version <> p_version or v_hash <> p_content_hash
            or v_post.image_id is distinct from p_image_id then
        raise exception 'The post changed since it was reviewed: reload it' using errcode = 'PT409';
    end if;
    insert into approvals (post_id, approved_version, content_hash, image_id, approved_by)
    values (p_post_id, p_version, p_content_hash, p_image_id, p_actor)
    returning id into v_approval_id;
    update generated_posts set status = 'approved' where id = p_post_id;
    insert into post_events (post_id, event, actor, detail)
    values (p_post_id, 'approved', p_actor, jsonb_build_object('version', p_version));
    return v_approval_id;
end;
$$;

create or replace function reject_post(
    p_post_id uuid, p_expected_status text, p_actor text, p_reason text
) returns void
language plpgsql
as $$
begin
    perform _lock_post(p_post_id, p_expected_status);
    perform _revoke_approval(p_post_id, 'post rejected');
    update generated_posts set status = 'rejected', scheduled_for = null where id = p_post_id;
    insert into post_events (post_id, event, actor, detail)
    values (p_post_id, 'rejected', p_actor, jsonb_build_object('reason', p_reason));
end;
$$;

-- An edit creates the next version and sends the post back to review.
create or replace function edit_post(
    p_post_id uuid, p_expected_status text, p_expected_version integer, p_hook text,
    p_body text, p_takeaway text, p_cta text, p_hashtags text[], p_content_hash text,
    p_actor text
) returns integer
language plpgsql
as $$
declare
    v_post generated_posts := _lock_post(p_post_id, p_expected_status);
    v_version integer := v_post.current_version + 1;
begin
    if v_post.current_version <> p_expected_version then
        raise exception 'Someone saved a newer version: reload it' using errcode = 'PT409';
    end if;
    insert into post_versions (post_id, version, hook, body, takeaway, cta, hashtags,
                               content_hash, edited_by)
    values (p_post_id, v_version, p_hook, p_body, p_takeaway, p_cta, p_hashtags,
            p_content_hash, p_actor);
    perform _revoke_approval(p_post_id, 'edited after approval');
    update generated_posts
    set current_version = v_version, status = 'pending_review', scheduled_for = null
    where id = p_post_id;
    insert into post_events (post_id, event, actor, detail)
    values (p_post_id, 'edited', p_actor, jsonb_build_object('version', v_version));
    return v_version;
end;
$$;

-- Replace the post's image (an approval covers the image too, so it is revoked).
create or replace function change_post_image(
    p_post_id uuid, p_expected_status text, p_image jsonb, p_actor text
) returns uuid
language plpgsql
as $$
declare
    v_image_id uuid;
begin
    perform _lock_post(p_post_id, p_expected_status);
    insert into images (provider, asset_id, image_url, landing_url, creator_name,
                        license_code, attribution_text, svg_markup, width, height)
    values (p_image ->> 'provider', p_image ->> 'asset_id', p_image ->> 'image_url',
            p_image ->> 'landing_url', p_image ->> 'creator_name', p_image ->> 'license_code',
            p_image ->> 'attribution_text', p_image ->> 'svg_markup',
            (p_image ->> 'width')::integer, (p_image ->> 'height')::integer)
    on conflict (provider, asset_id) do update set retrieved_at = now()
    returning id into v_image_id;
    insert into image_candidates (post_id, image_id, relevance_score, rank)
    select p_post_id, v_image_id, (p_image ->> 'relevance_score')::numeric,
           coalesce(max(rank), 0) + 1
    from image_candidates where post_id = p_post_id
    on conflict (post_id, image_id) do nothing;
    perform _revoke_approval(p_post_id, 'image changed');
    update generated_posts
    set image_id = v_image_id, status = 'pending_review', scheduled_for = null
    where id = p_post_id;
    insert into post_events (post_id, event, actor, detail)
    values (p_post_id, 'image_changed', p_actor, jsonb_build_object('image_id', v_image_id));
    return v_image_id;
end;
$$;

-- A reminder time for an approved post. Publishing is still a click (D-004).
create or replace function schedule_post(
    p_post_id uuid, p_scheduled_for timestamptz, p_actor text
) returns void
language plpgsql
as $$
begin
    perform _lock_post(p_post_id, 'approved');
    update generated_posts set status = 'scheduled', scheduled_for = p_scheduled_for
    where id = p_post_id;
    insert into post_events (post_id, event, actor, detail)
    values (p_post_id, 'scheduled', p_actor,
            jsonb_build_object('scheduled_for', p_scheduled_for));
end;
$$;

-- ---------------------------------------------------------------- privileges
do $$
declare
    v_signature text;
begin
    foreach v_signature in array array[
        '_lock_post(uuid, text)',
        '_revoke_approval(uuid, text)',
        'approve_post(uuid, integer, text, uuid, text)',
        'reject_post(uuid, text, text, text)',
        'edit_post(uuid, text, integer, text, text, text, text, text[], text, text)',
        'change_post_image(uuid, text, jsonb, text)',
        'schedule_post(uuid, timestamptz, text)'
    ] loop
        execute format('revoke execute on function %s from public', v_signature);
        if exists (select 1 from pg_roles where rolname = 'anon') then
            execute format('revoke execute on function %s from anon, authenticated', v_signature);
        end if;
        if exists (select 1 from pg_roles where rolname = 'service_role') then
            execute format('grant execute on function %s to service_role', v_signature);
        end if;
    end loop;
end;
$$;
