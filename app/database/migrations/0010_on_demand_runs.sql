-- 0010_on_demand_runs.sql
-- On-demand generation (D-023) also writes the execution ledger: 0009 widened
-- daily_briefs.scheduled_slot but missed workflow_runs.scheduled_slot.
alter table workflow_runs drop constraint workflow_runs_scheduled_slot_check;
alter table workflow_runs add constraint workflow_runs_scheduled_slot_check
    check (scheduled_slot in ('morning', 'evening', 'on_demand'));
