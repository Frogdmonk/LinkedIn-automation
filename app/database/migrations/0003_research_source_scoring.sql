-- 0003_research_source_scoring.sql
-- Store the deterministic research score (plan.md §8) and topic classification on each
-- research source, and index the score for "top research" queries.

alter table research_sources
    add column research_score numeric(5, 2) check (research_score between 0 and 100),
    add column topic text check (topic in (
        'generative_ai', 'agentic_ai', 'rag_vector_db', 'ai_engineering', 'ai_research'));

create index research_sources_score_idx on research_sources (research_score desc nulls last);
