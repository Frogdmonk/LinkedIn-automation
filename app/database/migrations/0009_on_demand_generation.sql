-- 0009_on_demand_generation.sql
-- On-demand generation (D-023): the reviewer runs the agent on a topic of their choice.
-- Scheduled slots keep exactly one brief per day each; on-demand briefs may be many.

alter table daily_briefs drop constraint daily_briefs_scheduled_slot_check;
alter table daily_briefs add constraint daily_briefs_scheduled_slot_check
    check (scheduled_slot in ('morning', 'evening', 'on_demand'));

-- The topic the reviewer asked for: required for on-demand briefs, absent otherwise.
alter table daily_briefs add column requested_topic text;
alter table daily_briefs add constraint daily_briefs_requested_topic_check check (
    (scheduled_slot = 'on_demand') = (requested_topic is not null)
    and (requested_topic is null or length(btrim(requested_topic)) between 3 and 200)
);

-- Idempotency (plan.md §19) still holds for the scheduled slots only.
alter table daily_briefs drop constraint daily_briefs_generation_date_scheduled_slot_key;
create unique index daily_briefs_scheduled_slot_uq on daily_briefs (generation_date, scheduled_slot)
    where scheduled_slot <> 'on_demand';

-- Same behaviour as 0006; the conflict target now names the partial unique index.
create or replace function claim_generation_slot(p_date date, p_slot text, p_execution_id uuid)
returns table (brief_id uuid, claimed boolean, retry boolean, generation_status text)
language plpgsql
as $$
declare
    v_id uuid;
    v_status text;
begin
    if p_slot = 'on_demand' then
        raise exception 'on-demand briefs are created, not claimed';
    end if;
    insert into daily_briefs (generation_date, scheduled_slot, execution_id)
    values (p_date, p_slot, p_execution_id)
    on conflict (generation_date, scheduled_slot) where scheduled_slot <> 'on_demand'
    do nothing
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
