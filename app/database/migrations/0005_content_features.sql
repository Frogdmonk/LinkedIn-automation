-- 0005_content_features.sql
-- Cache the validated content-feature classification for each research post (plan.md §15:
-- "cache validated classifications"), so each post goes to the LLM only once (T4.10).
-- Features use a closed taxonomy (hook style, structure, devices, CTA style) and never
-- contain text from the post.

alter table research_posts
    add column content_features jsonb
        check (content_features is null or jsonb_typeof(content_features) = 'object');

create index research_posts_unanalysed_idx on research_posts (post_date desc)
    where content_features is null and access_method = 'public_api';
