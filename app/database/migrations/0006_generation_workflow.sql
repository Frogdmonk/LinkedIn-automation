-- 0006_generation_workflow.sql
-- Phase 5: private schema for LangGraph checkpoints, and atomic generation-slot claiming.

-- ---------------------------------------------------------------- checkpoint schema
-- LangGraph's PostgresSaver.setup() creates its tables in the connection's schema. Keeping
-- them out of `public` means Supabase's REST API never exposes workflow state.
create schema if not exists langgraph;
revoke all on schema langgraph from public;
do $$
begin
    if exists (select 1 from pg_roles where rolname = 'anon') then
        execute 'revoke all on schema langgraph from anon, authenticated';
    end if;
end;
$$;

-- ---------------------------------------------------------------- slot claiming
-- Atomically claim (generation_date, slot) for an execution (plan.md §19, D-007):
--   * new slot                    -> claimed = true,  retry = false
--   * slot whose last run failed  -> reset to 'claimed', claimed = true, retry = true
--     (the caller discards the failed workflow thread and starts fresh)
--   * slot in progress or done    -> claimed = false; the caller resumes or skips
create or replace function claim_generation_slot(p_date date, p_slot text, p_execution_id uuid)
returns table (brief_id uuid, claimed boolean, retry boolean, generation_status text)
language plpgsql
as $$
declare
    v_id uuid;
    v_status text;
begin
    insert into daily_briefs (generation_date, scheduled_slot, execution_id)
    values (p_date, p_slot, p_execution_id)
    on conflict (generation_date, scheduled_slot) do nothing
    returning id into v_id;
    if v_id is not null then
        return query select v_id, true, false, 'claimed'::text;
        return;
    end if;

    select d.id, d.generation_status into v_id, v_status
    from daily_briefs d
    where d.generation_date = p_date and d.scheduled_slot = p_slot
    for update;

    if v_status = 'failed' then
        update daily_briefs
        set generation_status = 'claimed', execution_id = p_execution_id, topic = null,
            content_format = null, research_summary = null
        where id = v_id;
        return query select v_id, true, true, 'claimed'::text;
        return;
    end if;
    return query select v_id, false, false, v_status;
end;
$$;

revoke execute on function claim_generation_slot(date, text, uuid) from public;
do $$
begin
    if exists (select 1 from pg_roles where rolname = 'anon') then
        execute 'revoke execute on function claim_generation_slot(date, text, uuid) from anon, authenticated';
    end if;
    if exists (select 1 from pg_roles where rolname = 'service_role') then
        execute 'grant execute on function claim_generation_slot(date, text, uuid) to service_role';
    end if;
end;
$$;
