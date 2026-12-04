"""Live generation evaluation (T7.10): write, judge and illustrate one post per dataset
brief with the configured LLM, then compare with the stored baseline.

Usage:
    uv run python scripts/run_evaluation.py                     # compare with the baseline
    uv run python scripts/run_evaluation.py --update-baseline   # after an accepted change

About 4 LLM calls per brief (writer, judge, visual plan, at most one re-ask), recorded in
the usage ledger like any other call. Run it after
every prompt change (`GENERATION_PROMPT_VERSION`); the evaluation test fails until the
baseline matches the current prompt version. Exit code 1 on a regression or failure.
"""

import argparse
import json
import logging
import sys
from pathlib import Path

from app.agents.content_generation import WriterAgent
from app.agents.post_judge import PostJudge
from app.agents.visual_planner import VisualPlanner
from app.core.config import Feature, load_settings
from app.core.exceptions import AppError
from app.core.http import create_http_client
from app.core.logging import configure_logging, execution_context
from app.database.client import create_supabase_client
from app.database.repositories.usage import UsageRepository
from app.images.finder import VisualImageFinder
from app.images.image_validator import ImageValidator
from app.llm.gateway import build_gateway
from app.prompts.generation_prompts import GENERATION_PROMPT_VERSION
from app.services.diversity import DiversityLedger
from app.services.evaluation import (
    DatasetHistory,
    LiveServices,
    live_report,
    load_dataset,
    regressions,
)
from app.services.originality import ShingleOriginalityChecker
from app.services.post_validation import PostValidationService

log = logging.getLogger("scripts.run_evaluation")
EVALUATION_DIR = Path("tests/evaluation")
DATASET = EVALUATION_DIR / "dataset.json"
BASELINE = EVALUATION_DIR / "baseline.json"
IMAGE_HTTP_TIMEOUT_SECONDS = 30.0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--update-baseline", action="store_true")
    args = parser.parse_args(argv)
    try:
        settings = load_settings()
    except AppError as exc:
        sys.stderr.write(f"{exc}\n")
        return 1
    configure_logging(
        secrets=[
            s.get_secret_value()
            for s in (
                settings.supabase_secret_key,
                settings.groq_api_key,
                settings.openrouter_api_key,
            )
            if s is not None
        ]
    )
    if not settings.features[Feature.DATABASE]:
        log.error("The database is not configured: LLM usage must be recorded against budgets")
        return 1
    data = load_dataset(DATASET)
    history = DatasetHistory(data.sources)
    with (
        execution_context("evaluation"),
        create_http_client(settings.llm_timeout_seconds) as llm_http,
        create_http_client(IMAGE_HTTP_TIMEOUT_SECONDS) as http,
    ):
        usage = UsageRepository(create_supabase_client(settings))
        gateway = build_gateway(settings, llm_http, usage)
        if gateway is None:
            log.error("No LLM provider is configured; run scripts/check_config.py")
            return 1
        services = LiveServices(
            writer=WriterAgent(gateway, DiversityLedger(history, window_days=1)),
            validator=PostValidationService(
                PostJudge(gateway), min_score=settings.quality_min_score
            ),
            originality=ShingleOriginalityChecker(
                history,
                history,
                max_similarity=settings.originality_max_similarity,
                recent_days=settings.originality_recent_days,
            ),
            images=VisualImageFinder(VisualPlanner(gateway), ImageValidator(http)),
            describe_model=settings.groq_model,
        )
        report = live_report(data, services, GENERATION_PROMPT_VERSION)

    log.info("Evaluation complete", extra={"metrics": report["metrics"]})
    if args.update_baseline:
        if report["metrics"]["structured_output_validity"] < 1.0:
            # A baseline must measure the prompts, not a provider outage or exhausted quota.
            log.error("Not recording a baseline: some briefs produced no output")
            return 1
        BASELINE.write_text(json.dumps(report, indent=2, ensure_ascii=False) + "\n", "utf-8")
        log.info("Baseline updated", extra={"path": str(BASELINE)})
        return 0
    if not BASELINE.exists():
        log.error("No baseline yet: rerun with --update-baseline")
        return 1
    found = regressions(report, json.loads(BASELINE.read_text(encoding="utf-8")))
    if found:
        log.error("Evaluation regressed", extra={"regressions": found})
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
