# DECISIONS.md — Architecture & Engineering Decision Log

Lightweight ADRs. One entry per decision that is non-obvious, deviates from `plan.md`, or adds a dependency (CLAUDE.md §16).
Entries are append-only: supersede an entry with a new one instead of editing history.

## Template

```
## D-NNN — Title
- Date: YYYY-MM-DD
- Status: Proposed | Accepted | Superseded by D-NNN
- Context: What problem or constraint forces a decision.
- Decision: What we chose.
- Consequences: Trade-offs, follow-up work, risks.
```

---

## D-001 — Add a `ci.yml` workflow beyond the five operational workflows

- Date: 2026-12-04
- Status: Accepted
- Context: plan.md §14 lists five scheduled/operational workflows, none of which validates code. The Definition of Done (plan.md §24) requires "Automated tests pass", and CLAUDE.md §15 requires lint, format, type and test checks.
- Decision: Add `.github/workflows/ci.yml`, triggered on push to `main` and on pull requests. It has `contents: read` permission only, receives no secrets, and runs ruff, mypy, vulture and pytest against the locked dependency set. Third-party actions are pinned to commit SHAs.
- Consequences: Pull requests from forks can run CI safely because no secrets are exposed. Operational workflows (Phase 10) stay separate and hold the secrets.

## D-002 — Pin Python to 3.12

- Date: 2026-12-04
- Status: Accepted
- Context: plan.md §3 requires Python 3.12+. The development machine has 3.13 and 3.14, but stack compatibility (LangGraph, Supabase SDK, Streamlit Community Cloud, GitHub runners) is most mature on 3.12.
- Decision: `requires-python = ">=3.12,<3.13"` and `.python-version = 3.12`. uv downloads a managed 3.12 interpreter, so no system install is needed.
- Consequences: The upper bound is deliberate. Raise it in a new entry once every runtime dependency is verified on a newer Python.

## D-003 — Development tooling dependencies

- Date: 2026-12-04
- Status: Accepted
- Context: CLAUDE.md §15–16 require ruff, mypy, pytest and coverage, plus a dead-code check that ruff cannot fully provide.
- Decision: The dev dependency group contains `ruff` (lint and format), `mypy` (strict type checking), `pytest`, `coverage` (run directly, so no pytest plugin is needed) and `vulture`. Ruff detects unused imports and variables but not unused functions or classes; vulture covers that requirement from CLAUDE.md §3. All are actively maintained and pure dev-time tools. The build backend is `uv_build`, configured for the flat `app/` layout, so no separate build tool dependency is needed.
- Consequences: Vulture can flag framework-registered code (Streamlit pages, LangGraph nodes) as unused. Address false positives with a reviewed whitelist file, never by lowering the confidence threshold globally.
