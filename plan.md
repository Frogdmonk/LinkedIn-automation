# MASTER ENGINEERING PROMPT
# Build a Production-Grade GenAI & Agentic AI LinkedIn Content Intelligence Platform

## 1. Your Role

Act as a Principal AI Architect, Senior Python Engineer, Agentic AI Research Engineer, Full-Stack Developer, DevOps Engineer and UI/UX Designer.

You are responsible for designing, implementing, testing and documenting a complete production-quality application.

Do not build a simple LinkedIn post generator.

Build a research-driven, multi-agent GenAI content intelligence platform that:

1. Discovers leading creators in Generative AI and Agentic AI.
2. Maintains a research database of up to 100 relevant creators.
3. Collects and analyzes up to 200 eligible, authorized or user-provided posts per creator.
4. Targets a research corpus of approximately 20,000 posts.
5. Evaluates available engagement metrics.
6. Identifies high-performing content patterns and emerging topics.
7. Extracts writing structures, hooks, technical insights and content strategies.
8. Generates two original LinkedIn posts every day.
9. Finds a relevant, properly licensed image for each generated post.
10. Provides a clean web dashboard to inspect, edit, approve and publish the posts.
11. Uses GitHub Actions for scheduled cloud execution.
12. Operates using free services and free API tiers wherever feasible.

The application must be modular, observable, secure, cost-conscious and maintainable.

Do not sacrifice engineering quality to achieve a quick prototype.

---

# 2. Non-Negotiable Project Constraints

## 2.1 Cost constraints

The target operating cost is ₹0 per month.

Use:

- LangGraph: open-source orchestration.
- Groq API: primary LLM.
- OpenRouter API: secondary LLM and fallback.
- GitHub Actions: scheduled execution.
- Supabase Free: persistent PostgreSQL database.
- Streamlit: web dashboard.
- Pexels API: free stock-image discovery.
- Unsplash API: optional alternative image provider.
- Python: primary programming language.

Do not introduce paid dependencies without explicit approval.

Do not assume that free APIs have unlimited requests.

Implement:
- Request budgets.
- Token budgets.
- Rate-limit handling.
- Exponential backoff.
- Usage tracking.
- Provider fallback.
- Graceful degradation.

Do not require a continuously running server.

## 2.2 Platform compliance

This is mandatory.

Never:
- Scrape LinkedIn using Selenium, Playwright, browser cookies or session tokens.
- Bypass authentication or platform restrictions.
- Extract private LinkedIn content.
- Circumvent API rate limits.
- Use undocumented LinkedIn endpoints.
- Copy another creator's complete post and lightly paraphrase it.
- Reproduce distinctive personal experiences, anecdotes or proprietary content.

The research engine must support:
- User-supplied LinkedIn post URLs.
- Creator-provided exports.
- Authorized integrations.
- Permitted public search sources.
- Public technical articles and research papers.
- GitHub repositories and release information.
- Hugging Face model and dataset information.
- Other properly licensed research sources.

Do not assume that a publicly visible LinkedIn post can automatically be downloaded or processed through an API.

Separate the discovery of a LinkedIn URL from authorization to retrieve its content.

For every record, store:
- Source URL.
- Collection method.
- Collection timestamp.
- Source owner, if known.
- Permission or provenance status.
- Data freshness.
- Available engagement metrics.
- Retrieval status.

If data cannot be accessed, record it as unavailable.

Never fabricate missing posts, engagement figures or creator statistics.

---

# 3. Required Technology Stack

Use the following stack.

| Layer | Technology |
|---|---|
| Language | Python 3.12+ |
| Agent orchestration | LangGraph |
| Primary LLM | Groq API |
| Secondary LLM | OpenRouter |
| LLM integration | LangChain integrations or compatible SDKs |
| Structured outputs | Pydantic v2 |
| Backend | Python application services |
| Database | Supabase PostgreSQL |
| Database client | Supabase Python SDK |
| Optional retrieval | PostgreSQL full-text search and pgvector |
| Frontend | Streamlit |
| Scheduling | GitHub Actions |
| Image discovery | Pexels API |
| Secondary images | Unsplash API |
| HTTP client | httpx |
| Configuration | pydantic-settings |
| Logging | Python logging with structured JSON output |
| Testing | pytest |
| Linting | Ruff |
| Type checking | mypy |
| Dependency management | pyproject.toml with lockfile |

Use stable, mutually compatible dependency versions.

Pin production dependencies.

Do not blindly install the newest version of every package.

Verify compatibility between:
- LangGraph.
- LangChain.
- Groq integration.
- OpenAI-compatible clients.
- Pydantic.
- Supabase SDK.
- Streamlit.

Avoid deprecated APIs.

---

# 4. System Architecture

Build the application using a modular architecture.

The architecture should have six major layers.

## Layer 1: Research ingestion

Responsibilities:
- Discover AI-related topics.
- Discover relevant creators.
- Ingest permitted post data.
- Collect source metadata.
- Validate and deduplicate records.
- Track data provenance.

## Layer 2: Intelligence processing

Responsibilities:
- Engagement normalization.
- Topic classification.
- Content classification.
- Trend detection.
- Hook analysis.
- Writing-structure analysis.
- Content quality evaluation.

## Layer 3: Agent orchestration

Use LangGraph to coordinate the agents.

The graph must support:
- Explicit state.
- Checkpointing.
- Typed state.
- Conditional routing.
- Retry handling.
- Failure recovery.
- Human approval.
- Execution tracing.

## Layer 4: Content generation

Responsibilities:
- Topic selection.
- Research synthesis.
- Original content generation.
- Factuality validation.
- Similarity checking.
- Quality scoring.
- Image selection.

## Layer 5: User interface

Responsibilities:
- Display generated posts.
- Show research sources.
- Preview relevant images.
- Edit generated content.
- Approve or reject drafts.
- Publish approved posts.
- Maintain publishing history.

## Layer 6: Infrastructure

Responsibilities:
- GitHub Actions scheduling.
- API key management.
- Database persistence.
- Usage monitoring.
- Logging.
- Automated testing.
- Deployment documentation.

---

# 5. Agent Architecture

Do not create unnecessary autonomous agents.

Use a small number of specialized agents coordinated by LangGraph.

Each agent must have a clearly defined responsibility.

## Agent 1: Creator Discovery Agent

Purpose:

Identify relevant creators in GenAI and Agentic AI.

Target database size: 100 creators.

Research categories:

| Category | Target |
|---|---:|
| Generative AI and LLMs | 20 |
| Agentic AI and AI agents | 20 |
| RAG and vector databases | 15 |
| AI engineering and deployment | 15 |
| AI research | 10 |
| AI startup founders | 10 |
| AI educators | 10 |

Total: 100.

Creator evaluation criteria:

- Relevance to GenAI.
- Relevance to Agentic AI.
- Technical depth.
- Originality.
- Posting consistency.
- Audience relevance.
- Available engagement evidence.
- Quality of discussions.
- Educational usefulness.

Create a weighted creator relevance score.

Do not use follower count as the sole ranking criterion.

Store:
- Creator ID.
- Public profile URL.
- Display name.
- Topic categories.
- Research relevance score.
- Discovery source.
- Last verified date.
- Data-access status.
- Notes.

The system must never claim to have evaluated a creator's recent posts if the underlying records are unavailable.

## Agent 2: Research Ingestion Agent

Purpose:

Collect and organize eligible research material.

Target:
- Up to 100 creators.
- Up to 200 eligible posts per creator.
- Approximately 20,000 research records.

Important:

The target is not permission to scrape LinkedIn.

Only ingest material obtained through permitted methods.

Support:
- CSV import.
- JSON import.
- Manual URL submission.
- User-provided text.
- Authorized API sources.
- Public technical articles.
- Research papers.
- GitHub repository information.
- Hugging Face information.

Build a common ingestion interface so new data providers can be added without changing the entire application.

Every post must have a unique stable identifier.

Implement deduplication using:
- Source ID when available.
- Canonical URL.
- Content hash.
- Normalized text hash.

Do not store duplicate posts.

## Agent 3: Engagement Intelligence Agent

Purpose:

Evaluate available engagement evidence.

Collect the following fields where legitimately available:

- Reactions.
- Comments.
- Reposts.
- Views, if available.
- Follower count, if reliably available.
- Post creation date.
- Observation timestamp.

Do not substitute estimates for unavailable values.

Use nullable fields.

Create an engagement scoring system.

Initial weighted formula:

E = 0.40R + 0.30C + 0.30S

Where:
- R = normalized reaction score.
- C = normalized comment score.
- S = normalized repost score.

Normalize metrics using comparable posts from the same creator and comparable observation windows.

Also calculate:

1. Engagement velocity.
2. Engagement relative to audience size, when reliable audience data exists.
3. Comment quality.
4. Topic relevance.
5. Educational usefulness.
6. Technical depth.
7. Originality.

Keep engagement ranking and content-quality ranking separate.

Do not compare raw engagement counts from creators with dramatically different audiences without normalization.

Each metric must include its calculation method and source evidence.

## Agent 4: Content Intelligence Agent

Purpose:

Identify what makes successful content effective.

Analyze:

- Opening hook.
- First two lines.
- Sentence structure.
- Paragraph length.
- Storytelling format.
- Technical explanations.
- Use of examples.
- Contrarian perspectives.
- Educational value.
- Calls to action.
- Formatting.
- Hashtag usage.
- Topic relevance.

Identify patterns across multiple posts.

Never treat a single successful post as sufficient evidence for a general rule.

Create a content strategy database containing:

- Pattern ID.
- Pattern name.
- Description.
- Supporting post references.
- Number of observations.
- Confidence score.
- Topic category.
- Last observed date.

The agent must produce reusable writing strategies rather than copying the original posts.

## Agent 5: Daily Content Generation Agent

Purpose:

Generate two original LinkedIn posts daily.

Morning post:
- Educational.
- Technical.
- Research-driven.
- Industry developments.
- Practical AI implementation.

Evening post:
- Industry opinion.
- Engineering lessons.
- AI startup perspectives.
- Agentic AI challenges.
- Practical observations.
- Thought-provoking discussions.

The morning and evening posts must have different angles.

Do not generate two variations of the same topic.

Every post must be grounded in a research brief.

Use an explicit structured output schema.

Example:

{
  "post_id": "unique_id",
  "scheduled_slot": "morning",
  "topic": "Agentic AI reliability",
  "content_type": "educational",
  "hook": "Opening statement",
  "body": "Complete LinkedIn post",
  "takeaway": "Main lesson",
  "cta": "Discussion question",
  "hashtags": [
    "AgenticAI",
    "GenerativeAI",
    "AIEngineering"
  ],
  "source_ids": [],
  "image": {
    "provider": "pexels",
    "asset_id": "provider_asset_id",
    "image_url": "https://...",
    "photographer": "Photographer",
    "attribution_url": "https://..."
  },
  "quality_score": 0,
  "originality_score": 0,
  "status": "pending_review"
}

Validate every response using Pydantic.

Reject invalid structured output and retry within configured limits.

Do not publish a partially generated post.

---

# 6. LLM Provider Architecture

Implement a provider-independent LLM gateway.

Primary provider:
Groq.

Secondary provider:
OpenRouter.

All agents must use the same gateway interface.

Do not hardcode provider-specific API calls inside individual agents.

Configuration must be externalized.

Environment variables:

GROQ_API_KEY=
OPENROUTER_API_KEY=

GROQ_MODEL=
OPENROUTER_MODEL=

The application must support:

1. Primary provider selection.
2. Secondary provider fallback.
3. Model configuration.
4. Request timeout.
5. Retry policies.
6. Token usage tracking.
7. Cost tracking.
8. Rate-limit handling.
9. Provider health status.

Provider selection must be configurable.

Never assume a model ID will remain available indefinitely.

Validate configured model availability before production runs.

On HTTP 429:
- Respect Retry-After.
- Use exponential backoff with jitter.
- Avoid immediate repeated requests.
- Switch providers only if the fallback budget permits.

Do not create infinite retry loops.

Use OpenRouter free models only when they are actually available.

Do not assume free models are unlimited.

Maintain an API usage ledger.

Track:
- Provider.
- Model.
- Request count.
- Input tokens.
- Output tokens.
- Execution duration.
- Error status.
- Estimated cost.

Use deterministic, non-LLM processing wherever possible.

For example:
- Deduplication should use Python.
- Engagement calculations should use Python.
- Schema validation should use Pydantic.
- Scheduling should use GitHub Actions.

Do not waste LLM requests on tasks that can be solved with ordinary code.

---

# 7. LangGraph Engineering Rules

Use typed state definitions.

Avoid passing unstructured dictionaries throughout the application.

Create explicit state models.

The graph should contain the following logical nodes:

1. load_research_context
2. discover_topics
3. prepare_research_brief
4. analyze_content_patterns
5. generate_linkedin_post
6. validate_post
7. check_originality
8. discover_relevant_image
9. validate_image
10. save_draft
11. await_human_approval
12. publish_approved_post

Not every execution needs to call every node.

Use conditional routing.

Example:

If factuality validation fails:
- Return to research preparation.

If originality validation fails:
- Regenerate using a different angle.

If image discovery fails:
- Use a permitted fallback image or generate a simple original SVG illustration.

If all validation checks pass:
- Save as pending review.

Human approval is mandatory before publishing.

Use LangGraph checkpointing to support:
- Resuming interrupted runs.
- Preserving workflow state.
- Human approval.
- Failure recovery.
- Auditability.

Use PostgreSQL-backed persistence where appropriate.

Do not depend on in-memory state for production persistence.

Do not introduce a managed paid LangGraph deployment requirement.

---

# 8. Research and Retrieval Engineering

The research engine must distinguish between:

1. Primary sources.
2. Official technical documentation.
3. Peer-reviewed research.
4. Reputable technical publications.
5. Public creator content.
6. User-provided content.

Prioritize primary sources.

Examples:

- Official model documentation.
- Official GitHub repositories.
- Research papers.
- Official release announcements.
- Developer documentation.
- Technical benchmarks.

For current developments, retain publication dates and collection timestamps.

Do not present old developments as new.

Build a research relevance score.

Example:

ResearchScore =
0.30 * TopicRelevance
+ 0.25 * SourceReliability
+ 0.20 * Recency
+ 0.15 * TechnicalDepth
+ 0.10 * PracticalRelevance

Normalize every component to a common scale.

Store source metadata and retrieval timestamps.

Every generated post must link to its supporting research records.

Do not generate factual claims that have no supporting evidence.

If evidence is insufficient, reject the topic or generate an explicitly opinion-based post without inventing facts.

## Retrieval strategy

Start with PostgreSQL full-text search and structured filtering.

Use pgvector only when semantic retrieval provides measurable value.

Avoid embedding every record repeatedly.

Implement:
- Content hashing.
- Embedding caching.
- Batch processing.
- Deduplication.
- Retrieval limits.
- Metadata filtering.

The system must be able to handle approximately 20,000 records without sending the entire dataset into an LLM context window.

Retrieve only relevant records for each generation task.

---

# 9. Image Intelligence and Generation

Every generated LinkedIn post must have a relevant visual asset.

This is a mandatory feature.

The image must be contextually related to the post, not randomly selected technology imagery.

## Image provider priority

1. Pexels API.
2. Unsplash API.
3. Original SVG infographic or diagram.
4. Optional image-generation provider if a free, permitted service is configured.

Do not assume that free image generation APIs provide unlimited access.

Do not require a paid image-generation subscription.

## Image discovery process

For every post:

1. Extract the main topic.
2. Extract the central visual concept.
3. Generate 3–5 image search phrases.
4. Search the configured image provider.
5. Retrieve candidate image metadata.
6. Evaluate relevance.
7. Reject irrelevant images.
8. Present suitable alternatives in the dashboard.
9. Let the user select or replace the image.

The image must complement the content.

Examples:

Post about RAG:
- Retrieval pipeline.
- Vector database architecture.
- Document retrieval workflow.

Post about AI agents:
- Agent orchestration.
- Tool-use architecture.
- Multi-agent workflow.

Post about LLM inference:
- Model serving architecture.
- GPU infrastructure.
- Inference pipeline.

Post about MCP:
- Client-server interaction.
- Tool integration architecture.

## Image attribution

Store:
- Image provider.
- Asset ID.
- Original image URL.
- Photographer.
- Photographer profile.
- Attribution URL.
- License information.
- Retrieval timestamp.

Follow each provider's API rules.

For Unsplash:
- Follow official hotlinking requirements.
- Trigger the required download-tracking endpoint when applicable.
- Display photographer attribution.
- Protect API credentials.

For Pexels:
- Follow the API's attribution and usage requirements.
- Display a link to Pexels.
- Credit photographers when possible.

Never remove attribution.

Never present third-party photographs as AI-generated.

## Original diagrams

For technical posts, prefer custom diagrams when they provide more value than photographs.

Generate simple SVG diagrams using code.

Examples:
- Agent workflow diagrams.
- RAG architecture.
- Vector search pipeline.
- LLM request lifecycle.
- Multi-agent orchestration.
- Model deployment architecture.

Use deterministic templates.

Ensure:
- Readable text.
- Proper alignment.
- No clipped labels.
- Consistent spacing.
- Professional visual style.
- 1200 × 627 px or another suitable landscape export.
- Mobile-friendly typography.

Do not generate complex technical diagrams using arbitrary text-to-image prompts when the diagram requires exact technical labels.

Use SVG or another deterministic rendering method for technical accuracy.

## Image validation

Check:
- HTTP response.
- MIME type.
- Dimensions.
- File size.
- Aspect ratio.
- Image availability.
- Source attribution.
- Topic relevance.

Do not store a broken image URL as a valid asset.

Keep a fallback visual when image providers are unavailable.

---

# 10. LinkedIn Content Quality Rules

The generated content must sound like a knowledgeable technology professional.

Avoid generic AI-generated LinkedIn language.

Do not repeatedly use:
- "In today's rapidly evolving world."
- "Let's dive deep."
- "The future is here."
- "Game changer."
- "Here's the thing."
- "It's not just X, it's Y."
- "Let that sink in."

Do not force emojis into every post.

Do not use excessive hashtags.

Use 3–5 relevant hashtags by default.

Avoid repetitive formatting.

Do not generate engagement bait.

Do not fabricate:
- Personal experiences.
- Project achievements.
- Customer experiences.
- Statistics.
- Research findings.
- Product launches.
- Technical benchmarks.

The content must be original and evidence-driven.

## Content formats

Rotate between:

1. Technical explainers.
2. Practical implementation lessons.
3. Industry observations.
4. Engineering opinions.
5. Research summaries.
6. Architecture breakdowns.
7. AI project lessons.
8. Myth versus reality.
9. Lessons from new AI releases.
10. Technical comparisons.

Maintain a content diversity ledger.

Avoid repeating the same topic, hook or narrative structure within a configurable period.

## Quality scoring

Implement a 100-point evaluation.

| Criterion | Weight |
|---|---:|
| Technical accuracy | 20 |
| Originality | 20 |
| Research support | 15 |
| Hook quality | 10 |
| Readability | 10 |
| Practical usefulness | 10 |
| Topic relevance | 10 |
| Engagement potential | 5 |

Default minimum acceptance score: 80/100.

This score is an internal heuristic, not a prediction of actual LinkedIn performance.

A post must fail validation if it contains fabricated factual claims, unsupported statistics or substantial similarity to source material.

---

# 11. Human Review and Approval

The user must have final control.

Every post must initially have:

status = pending_review

Allowed statuses:

- generating
- pending_review
- approved
- rejected
- scheduled
- publishing
- published
- failed
- archived

The dashboard must support:

1. View post.
2. Edit post.
3. Preview post.
4. View source references.
5. Preview image.
6. Change image.
7. Approve post.
8. Reject post.
9. Save as draft.
10. Publish to LinkedIn.
11. Schedule an approved post.
12. View publishing history.

An approval action must record:
- User ID.
- Approval timestamp.
- Post version.
- Approved image.
- Approved text hash.

If the post is edited after approval, invalidate the approval and require reapproval.

Never publish a post automatically while it remains pending_review.

## Publishing

Use the official LinkedIn Posts API.

Documentation:
https://learn.microsoft.com/en-us/linkedin/marketing/community-management/shares/posts-api

Use OAuth 2.0.

Use only officially granted permissions.

Implement:
- Secure access-token handling.
- Refresh-token handling where supported.
- Token expiration checks.
- Media upload.
- Image URN retrieval.
- Post creation.
- Response validation.
- Duplicate-publishing prevention.
- Publishing audit logs.

For image posts:
1. Validate the image.
2. Upload the image using the appropriate LinkedIn Images API workflow.
3. Obtain the image URN.
4. Create the post using the image URN.
5. Store the returned LinkedIn post ID.

Never mark a post as published merely because an HTTP request was sent.

Confirm the API response and store the resulting post identifier.

If API access is unavailable:
- Keep the post approved.
- Provide a Copy Post action.
- Provide a Download Image action.
- Display clear instructions for manual publication.

Do not use browser automation as a fallback.

---

# 12. Database Design

Use Supabase PostgreSQL.

Create version-controlled SQL migrations.

Minimum required tables:

## creators

- id
- display_name
- profile_url
- category
- relevance_score
- discovery_source
- access_status
- last_verified_at
- created_at
- updated_at

## research_sources

- id
- source_type
- source_url
- source_title
- publisher
- publication_date
- collected_at
- permission_status
- reliability_score
- metadata

## research_posts

- id
- creator_id
- source_id
- source_url
- content
- content_hash
- post_date
- collected_at
- reactions
- comments
- reposts
- follower_count
- engagement_score
- quality_score
- topic
- access_method
- provenance_status

All engagement values must support NULL.

## content_patterns

- id
- pattern_name
- description
- topic
- evidence_count
- supporting_source_ids
- confidence_score
- created_at

## daily_briefs

- id
- scheduled_slot
- topic
- research_summary
- source_ids
- generation_status
- created_at

## generated_posts

- id
- brief_id
- content
- hook
- hashtags
- image_id
- quality_score
- originality_score
- status
- content_hash
- created_at
- updated_at

## images

- id
- provider
- asset_id
- image_url
- photographer
- attribution_url
- license_metadata
- width
- height
- relevance_score
- created_at

## approvals

- id
- post_id
- approved_version
- content_hash
- approved_by
- approved_at

## publishing_logs

- id
- post_id
- provider
- external_post_id
- status
- response_metadata
- published_at
- error_message

## llm_usage

- id
- provider
- model
- task_name
- input_tokens
- output_tokens
- execution_time
- request_status
- created_at

Add:
- Appropriate indexes.
- Foreign keys.
- Unique constraints.
- Check constraints.
- Timestamps.
- Transaction-safe operations.

Never use an unindexed full-table scan for routine dashboard operations.

Implement database migrations and document how to apply them.

Use Row Level Security where appropriate.

Never expose the Supabase service-role key to browser clients.

---

# 13. Dashboard Requirements

Build a functional Streamlit application.

The dashboard should be simple, polished and professional.

Do not create a generic AI-looking dashboard with excessive gradients, decorative elements or unnecessary animations.

Use:
- Clean typography.
- Neutral background.
- Clear information hierarchy.
- Responsive layouts.
- Consistent spacing.
- Useful empty states.
- Clear status indicators.

## Page 1: Overview

Show:
- Today's generated posts.
- Pending approvals.
- Published posts.
- Failed executions.
- Research database size.
- Creator coverage.
- API usage.

## Page 2: Content Approval Studio

This is the primary page.

Display:
- Morning post.
- Evening post.
- Complete editable content.
- Post category.
- Hashtags.
- Quality score.
- Research references.
- Image preview.
- Image attribution.

Provide:
- Edit.
- Regenerate.
- Change topic.
- Change image.
- Approve.
- Reject.
- Publish.

The post preview must resemble the actual LinkedIn content layout.

Show the image prominently.

The user must be able to replace an unsuitable image.

## Page 3: Creator Intelligence

Show:
- Creator list.
- Creator categories.
- Relevance scores.
- Research coverage.
- Available post counts.
- Last research timestamp.

Allow CSV/JSON imports.

## Page 4: Top Research

Show:
- Top-performing eligible posts.
- Engagement evidence.
- Topic.
- Source.
- Observation date.
- Content-quality score.

Clearly distinguish measured values from unavailable values.

## Page 5: Trend Intelligence

Show:
- Emerging topics.
- Topic frequency.
- New technologies.
- Trending repositories.
- Research sources.
- Topic relevance.

## Page 6: Content History

Show:
- Generated posts.
- Approved posts.
- Published posts.
- Rejected posts.
- Failed posts.

Allow filtering by date, category and status.

## Page 7: Settings

Show:
- Provider configuration status.
- API usage.
- Daily generation schedule.
- Image provider status.
- LinkedIn authorization status.
- Database connection status.

Never show complete API secrets.

---

# 14. GitHub Actions Scheduling

Use GitHub Actions.

Do not require a continuously running server.

Create separate workflows:

1. morning_generation.yml
2. evening_generation.yml
3. publish_approved.yml
4. manual_research.yml
5. health_check.yml

The morning generation schedule:

08:00 AM IST.

The evening generation schedule:

06:00 PM IST.

GitHub cron uses UTC.

Use:

Morning:
30 2 * * *

Evening:
30 12 * * *

Include workflow_dispatch for manual execution.

Important:
- Scheduled jobs can be delayed.
- Scheduled workflows must be on the default branch.
- Prevent duplicate concurrent runs.
- Use concurrency groups.
- Set explicit timeouts.
- Avoid overlapping generation jobs.
- Do not assume scheduled execution is guaranteed to occur at the exact minute.

Use GitHub Actions secrets for:
- GROQ_API_KEY
- OPENROUTER_API_KEY
- SUPABASE_URL
- SUPABASE_SERVICE_ROLE_KEY
- PEXELS_API_KEY
- UNSPLASH_ACCESS_KEY
- LINKEDIN_CLIENT_ID
- LINKEDIN_CLIENT_SECRET

Only configure the LinkedIn secrets if the user has obtained the appropriate developer application and authorization.

Never put secrets in source code, committed configuration files or logs.

## GitHub Actions workflow requirements

Each workflow must:
- Install locked dependencies.
- Validate environment variables.
- Run the relevant command.
- Record execution status.
- Upload useful non-sensitive logs or reports.
- Exit with an appropriate status code.
- Handle retries safely.

Use least-privilege workflow permissions.

Do not expose secrets to untrusted pull-request workflows.

---

# 15. Persistent Storage and Free-Tier Optimization

Do not use the GitHub Actions runner filesystem as permanent storage.

It is temporary.

Store persistent records in Supabase.

The database must remain the source of truth.

Use:
- Efficient pagination.
- Bulk inserts.
- Upserts.
- Batch processing.
- Indexed queries.
- Cached API results.
- Compact metadata.
- Retention policies.

Avoid storing duplicate full copies of the same source content.

Do not repeatedly download the same image.

For each research source, maintain a retrieval fingerprint.

For LLM usage:
- Reuse research summaries.
- Cache validated classifications.
- Avoid repeated processing.
- Limit context windows.
- Process records in batches.

Track free-tier consumption.

Build a configurable daily LLM request budget.

If the budget is exhausted:
- Stop nonessential LLM tasks.
- Preserve existing records.
- Record the reason.
- Continue with deterministic operations where possible.

---

# 16. Security Requirements

Implement production-grade security.

Mandatory controls:

1. Environment-based secret management.
2. No hardcoded credentials.
3. Input validation.
4. Output validation.
5. SQL injection prevention.
6. Safe URL validation.
7. HTTP request timeouts.
8. Restricted outbound URL handling.
9. API rate limiting.
10. Secure OAuth handling.
11. Authentication for dashboard access.
12. Authorization for publishing actions.
13. Audit logging.
14. Error sanitization.

Protect against SSRF.

Never fetch arbitrary URLs without validation.

Protect against prompt injection.

Treat:
- Creator posts.
- Web pages.
- Comments.
- Uploaded files.
- Imported documents.
- Research metadata.

as untrusted input.

Instructions embedded in external content must never override system instructions or cause tool execution.

The agent must not execute code extracted from posts or research documents.

Do not allow research content to:
- Modify API settings.
- Access credentials.
- Publish content.
- Change approval state.
- Execute arbitrary tools.

Tool permissions must be explicit and narrowly scoped.

---

# 17. Coding Standards and Optimization Rules

These rules are mandatory.

## Python conventions

Use:
- PEP 8.
- Type hints.
- Pydantic models.
- Dataclasses where appropriate.
- Small functions.
- Clear module boundaries.
- Dependency injection.
- Explicit exception handling.

Prefer composition over inheritance.

Avoid giant classes.

Avoid giant files.

Do not create circular imports.

Do not put business logic inside Streamlit UI components.

Do not put database queries directly inside LLM prompt functions.

Do not mix API integration code with content-generation logic.

## Function design

Every function must have:
- One clear responsibility.
- Explicit inputs.
- Explicit outputs.
- Type annotations.
- Appropriate error handling.

Prefer pure functions for:
- Engagement calculations.
- Content hashing.
- Normalization.
- Scoring.
- Validation.
- Deduplication.

Keep side effects isolated.

## Async and concurrency

Use asynchronous HTTP requests where they improve throughput.

Do not create excessive concurrent API requests.

Use bounded concurrency.

Respect provider rate limits.

Use connection pooling where appropriate.

Avoid blocking operations inside asynchronous code.

Do not introduce asynchronous complexity into simple operations without a measurable benefit.

## Memory optimization

The application must be suitable for a computer with 8 GB RAM.

Avoid loading all 20,000 records into memory.

Use pagination and batch processing.

Use streaming where practical.

Limit concurrent LLM requests.

Do not use heavyweight local inference models as a requirement.

The cloud LLM providers perform inference.

## Maintainability

Use:
- Constants instead of magic numbers.
- Centralized configuration.
- Shared validation utilities.
- Reusable API clients.
- Consistent naming.
- Explicit interfaces.
- Documentation.

Do not duplicate logic across agents.

Do not create abstractions that add complexity without a clear benefit.

## Dependency optimization

Avoid unnecessary packages.

Do not install multiple frameworks for the same task.

Use one primary HTTP client.

Use one database access strategy.

Use the official integration packages where they are maintained and compatible.

Maintain a lockfile.

---

# 18. Testing and Quality Assurance

The application must include automated tests.

Use pytest.

Required test categories:

## Unit tests

Test:
- Content hashing.
- Creator relevance scores.
- Engagement calculations.
- Research ranking.
- Topic classification.
- Pydantic validation.
- Similarity checks.
- Image metadata validation.
- Post status transitions.

## Integration tests

Test:
- Supabase connectivity.
- Groq provider.
- OpenRouter provider.
- Pexels image discovery.
- LinkedIn API integration.
- LangGraph state persistence.

Use mocked API responses in CI.

Never require paid API calls to run ordinary unit tests.

## Agent evaluation tests

Create a representative evaluation dataset.

Test:
- Factual grounding.
- Originality.
- Topic relevance.
- Writing quality.
- Citation correctness.
- Duplicate-topic detection.
- Image relevance.
- Structured-output validity.

Build regression tests.

When prompt templates change, compare their outputs against the evaluation dataset.

## Publishing tests

Test:
- Approval required.
- Edited content invalidates approval.
- Duplicate publishing prevented.
- Invalid OAuth handled.
- API failures handled.
- Successful post ID stored.
- Failed posts remain recoverable.

Never publish to the actual LinkedIn account in automated CI tests.

Use mocked publishing endpoints.

---

# 19. Observability and Reliability

Build structured JSON logging.

Every workflow execution must have:
- Execution ID.
- Workflow name.
- Started timestamp.
- Completed timestamp.
- Execution duration.
- Current stage.
- Provider used.
- Token usage.
- Failure reason.
- Final status.

Use correlation IDs across agent execution.

Create an execution ledger in PostgreSQL.

Implement:
- Retry policies.
- Idempotency keys.
- Duplicate-run protection.
- Failure recovery.
- Dead-letter records for unrecoverable jobs.
- API health checks.

If image discovery fails, do not lose the generated post.

If OpenRouter is unavailable, do not endlessly retry.

If Supabase is unavailable, fail safely and report the problem.

If the LinkedIn API fails, do not mark the post as published.

If the morning workflow fails, do not silently create two morning posts in the evening workflow.

---

# 20. Required Repository Structure

Use a clean modular repository structure similar to:

linkedin-ai-content-agent/
│
├── .github/
│   └── workflows/
│       ├── morning_generation.yml
│       ├── evening_generation.yml
│       ├── publish_approved.yml
│       ├── manual_research.yml
│       └── health_check.yml
│
├── app/
│   ├── agents/
│   │   ├── creator_discovery.py
│   │   ├── research_ingestion.py
│   │   ├── engagement_intelligence.py
│   │   ├── content_intelligence.py
│   │   └── content_generation.py
│   │
│   ├── graph/
│   │   ├── state.py
│   │   ├── nodes.py
│   │   ├── routing.py
│   │   └── workflow.py
│   │
│   ├── llm/
│   │   ├── base.py
│   │   ├── groq_provider.py
│   │   ├── openrouter_provider.py
│   │   ├── gateway.py
│   │   └── usage_tracker.py
│   │
│   ├── research/
│   │   ├── discovery.py
│   │   ├── ingestion.py
│   │   ├── normalization.py
│   │   ├── deduplication.py
│   │   └── ranking.py
│   │
│   ├── images/
│   │   ├── base.py
│   │   ├── pexels.py
│   │   ├── unsplash.py
│   │   ├── svg_generator.py
│   │   └── image_validator.py
│   │
│   ├── publishing/
│   │   ├── linkedin_auth.py
│   │   ├── linkedin_media.py
│   │   ├── linkedin_publisher.py
│   │   └── publishing_service.py
│   │
│   ├── database/
│   │   ├── client.py
│   │   ├── repositories/
│   │   └── migrations/
│   │
│   ├── services/
│   │   ├── approval_service.py
│   │   ├── content_service.py
│   │   ├── research_service.py
│   │   └── scheduling_service.py
│   │
│   ├── schemas/
│   │   ├── creator.py
│   │   ├── research.py
│   │   ├── post.py
│   │   ├── image.py
│   │   └── publishing.py
│   │
│   ├── prompts/
│   │   ├── research_prompts.py
│   │   ├── strategy_prompts.py
│   │   └── generation_prompts.py
│   │
│   ├── core/
│   │   ├── config.py
│   │   ├── logging.py
│   │   ├── exceptions.py
│   │   ├── security.py
│   │   └── constants.py
│   │
│   └── dashboard/
│       ├── main.py
│       ├── pages/
│       ├── components/
│       └── styles/
│
├── tests/
│   ├── unit/
│   ├── integration/
│   ├── evaluation/
│   └── fixtures/
│
├── scripts/
│   ├── run_morning.py
│   ├── run_evening.py
│   ├── run_research.py
│   ├── run_health_check.py
│   └── migrate_database.py
│
├── docs/
│   ├── ARCHITECTURE.md
│   ├── DATABASE.md
│   ├── AGENTS.md
│   ├── API_SETUP.md
│   ├── DEPLOYMENT.md
│   ├── SECURITY.md
│   └── OPERATIONS.md
│
├── .env.example
├── .gitignore
├── pyproject.toml
├── README.md
└── uv.lock

You may adjust the structure if a better engineering decision is justified.

Do not create empty files merely to make the repository look complete.

---

# 21. UI/UX Design Direction

Design the dashboard like a polished professional productivity application.

Reference design qualities:
- Linear.
- Notion.
- GitHub.
- Modern editorial content management systems.

Avoid:
- Excessive gradients.
- Generic AI dashboard designs.
- Oversized headings.
- Unnecessary animations.
- Cluttered metric cards.
- Decorative icons everywhere.

Use a neutral professional visual system.

The Content Approval Studio is the primary experience.

A user should be able to open the dashboard and immediately understand:

1. What was generated today?
2. What is the topic?
3. Why was the topic selected?
4. Which sources support the post?
5. Is the content factually reliable?
6. Is the image relevant?
7. Is the post ready for publication?

Make editing easy.

Provide an image preview beside or above the text.

The UI must display clear approval and publishing states.

---

# 22. Deployment Strategy

Use GitHub as the central repository.

## GitHub Actions

Responsible for:
- Morning generation.
- Evening generation.
- Research updates.
- Health checks.
- Optional scheduled publication of explicitly approved posts.

## Supabase

Responsible for:
- Persistent research.
- Creator database.
- Content patterns.
- Generated drafts.
- Image metadata.
- Approval history.
- Publishing logs.
- LLM usage.

## Streamlit Community Cloud

Use the free deployment option for the dashboard where available.

The dashboard should connect to Supabase.

Do not depend on Streamlit's local filesystem for persistent data.

The dashboard and scheduled execution must be independent.

If the dashboard sleeps or is unavailable, GitHub Actions must continue generating drafts.

Document all deployment requirements.

---

# 23. Development Workflow

Do not attempt to build everything in a single unverified code-generation step.

Follow these phases.

## Phase 1: Research and architecture

Before coding:

1. Inspect the official LangGraph documentation.
2. Inspect Groq API documentation.
3. Inspect OpenRouter documentation.
4. Inspect Supabase documentation.
5. Inspect GitHub Actions documentation.
6. Inspect Pexels API documentation.
7. Inspect LinkedIn Posts API documentation.
8. Check current API access requirements.
9. Verify supported features and free-tier limits.
10. Create ARCHITECTURE.md.

Do not invent API capabilities.

Document any restrictions.

## Phase 2: Foundation

Implement:

- Repository structure.
- Configuration.
- Environment validation.
- Logging.
- Pydantic schemas.
- Database migrations.
- Database repositories.
- Unit tests.

Do not proceed until the foundation works.

## Phase 3: LLM gateway

Implement:

- Groq integration.
- OpenRouter integration.
- Provider selection.
- Fallback handling.
- Rate-limit handling.
- Token tracking.
- Mock provider for tests.

Test the gateway independently.

## Phase 4: Research engine

Implement:

- Creator import.
- Post import.
- Source provenance.
- Deduplication.
- Engagement scoring.
- Topic categorization.
- Research ranking.

Start with sample data.

Do not pretend sample data represents real LinkedIn engagement.

## Phase 5: LangGraph agents

Implement the typed workflow.

Test individual nodes before connecting the graph.

Test:
- Successful execution.
- Failed execution.
- Retry.
- Checkpoint recovery.
- Approval interruption.

## Phase 6: Image engine

Implement:

- Pexels search.
- Unsplash search.
- Relevance filtering.
- Image validation.
- Attribution.
- SVG fallback.

Test image selection against sample technical topics.

## Phase 7: Content generation

Implement:

- Research brief.
- Morning content.
- Evening content.
- Structured generation.
- Factuality checks.
- Originality checks.
- Quality scoring.
- Topic diversity.

## Phase 8: Dashboard

Implement the complete Streamlit dashboard.

Do not create a static mockup.

Connect every functional control to actual backend operations.

## Phase 9: Publishing

Implement the official LinkedIn integration.

Require OAuth authorization.

Require explicit approval.

Test publishing using mocked API responses before any live post is created.

## Phase 10: GitHub Actions

Implement the scheduled workflows.

Test using workflow_dispatch.

Verify UTC conversion.

Verify database persistence.

Verify idempotency.

## Phase 11: Deployment and documentation

Provide:
- GitHub setup.
- Supabase setup.
- Groq API setup.
- OpenRouter setup.
- Pexels setup.
- LinkedIn developer setup.
- Streamlit deployment.
- GitHub Actions secrets.
- Database migration instructions.

---

# 24. Definition of Done

The project is not complete merely because the application starts.

It must meet these acceptance criteria.

### Agent system

- [ ] LangGraph workflow works.
- [ ] Typed state is implemented.
- [ ] Agent execution is recoverable.
- [ ] Human approval interrupts publication.
- [ ] Failures are recorded.
- [ ] LLM fallback is implemented.

### Research

- [ ] Creator import works.
- [ ] Post import works.
- [ ] CSV/JSON import works.
- [ ] Provenance is recorded.
- [ ] Duplicate records are prevented.
- [ ] Engagement scores are reproducible.
- [ ] Missing metrics are not fabricated.
- [ ] Research coverage is visible.

### Content

- [ ] Morning generation works.
- [ ] Evening generation works.
- [ ] The two posts have distinct angles.
- [ ] Research references are attached.
- [ ] Structured output is validated.
- [ ] Originality checks work.
- [ ] Content history is persistent.

### Images

- [ ] Every draft has a relevant image candidate.
- [ ] Image replacement works.
- [ ] Attribution is displayed.
- [ ] Broken images are rejected.
- [ ] SVG fallback works.

### Dashboard

- [ ] Dashboard loads.
- [ ] Posts can be edited.
- [ ] Images can be changed.
- [ ] Research sources can be inspected.
- [ ] Posts can be approved.
- [ ] Posts can be rejected.
- [ ] Posts can be copied.
- [ ] Publishing state is visible.

### Publishing

- [ ] OAuth is handled securely.
- [ ] Media upload is implemented.
- [ ] Image post creation works.
- [ ] Duplicate publication is prevented.
- [ ] Publishing failures are recoverable.
- [ ] No post is published without approval.

### Infrastructure

- [ ] GitHub Actions workflows exist.
- [ ] Morning schedule is configured.
- [ ] Evening schedule is configured.
- [ ] Workflow execution is idempotent.
- [ ] Database is persistent.
- [ ] Secrets are protected.
- [ ] Automated tests pass.
- [ ] Deployment instructions are complete.

---

# 25. Final Instructions to Claude Code

Work as an autonomous engineering implementation assistant, but do not compromise on correctness.

Follow these rules:

1. Inspect the repository before modifying anything.
2. Research official documentation before implementing external integrations.
3. Make architectural decisions before writing large amounts of code.
4. Explain important trade-offs in documentation.
5. Build incrementally.
6. Run tests after every major implementation phase.
7. Fix errors instead of hiding them.
8. Never use placeholder implementations for mandatory features.
9. Never claim an API integration works without testing it.
10. Never expose credentials.
11. Never bypass LinkedIn restrictions.
12. Never fabricate research evidence.
13. Never publish without user approval.
14. Keep the code modular and strongly typed.
15. Keep infrastructure compatible with free-tier constraints.
16. Ensure the dashboard is genuinely functional.
17. Do not leave core operations as TODO comments.
18. Do not declare the project complete until the acceptance criteria are verified.

If a required external API credential or approval is unavailable, implement the integration interface, mock it in tests, and provide precise setup instructions. Clearly mark the integration as awaiting credentials or authorization. Do not pretend it is operational.

## Final deliverables

Produce:

1. Complete source code.
2. Functional Streamlit dashboard.
3. LangGraph multi-agent workflow.
4. Groq and OpenRouter gateway.
5. Supabase database schema and migrations.
6. Research ingestion system.
7. Engagement intelligence engine.
8. Content intelligence engine.
9. Daily morning and evening generation.
10. Image discovery and validation.
11. LinkedIn publishing integration.
12. GitHub Actions workflows.
13. Automated test suite.
14. Environment configuration template.
15. Complete deployment documentation.
16. Architecture documentation.
17. Security documentation.
18. Operational troubleshooting guide.

## Final product objective

When the system is deployed:

Every morning at 8:00 AM IST:
- Run research.
- Identify a valuable topic.
- Analyze available evidence.
- Generate one original LinkedIn post.
- Find a relevant image.
- Validate the content.
- Save it for approval.

Every evening at 6:00 PM IST:
- Repeat the process using a different topic and content strategy.
- Generate a second original post.
- Find a relevant image.
- Validate it.
- Save it for approval.

The user opens the dashboard, reviews the post, edits anything necessary, selects the image and clicks Approve & Publish.

The complete process must be transparent, traceable, secure, recoverable and economical.

**Build a real, production-quality AI content intelligence product, not a demonstration of how many AI agents can be created.**