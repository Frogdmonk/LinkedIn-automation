from datetime import UTC, datetime, timedelta

import pytest

from app.research.engagement import (
    METHOD_VERSION,
    EngagementInput,
    EngagementScore,
    creator_baselines,
    score_posts,
    top_posts,
)

pytestmark = pytest.mark.unit

NOW = datetime(2026, 12, 4, 12, tzinfo=UTC)


def post(
    key: str,
    creator: str = "c1",
    reactions: int | None = 10,
    comments: int | None = 2,
    reposts: int | None = 1,
    age_hours: float = 10,
) -> EngagementInput:
    return EngagementInput(
        post_key=key,
        creator_key=creator,
        posted_at=NOW - timedelta(hours=age_hours),
        observed_at=NOW,
        reactions=reactions,
        comments=comments,
        reposts=reposts,
    )


def by_key(scores: list[EngagementScore]) -> dict[str, EngagementScore]:
    return {s.post_key: s for s in scores}


class TestBaselines:
    def test_median_per_creator_and_metric(self) -> None:
        history = [post(f"h{i}", reactions=r) for i, r in enumerate([10, 30, 20])]
        assert creator_baselines(history)["c1"]["reactions"] == 20

    def test_too_few_posts_gives_no_baseline(self) -> None:
        history = [post("h1"), post("h2")]
        assert creator_baselines(history)["c1"] == {}

    def test_null_metrics_are_ignored_not_zeroed(self) -> None:
        history = [post(f"h{i}", reposts=None) for i in range(3)]
        baseline = creator_baselines(history)["c1"]
        assert "reposts" not in baseline
        assert baseline["reactions"] == 10


class TestScoring:
    def test_scores_are_in_unit_interval_and_order_preserved(self) -> None:
        candidates = [post("a", reactions=5), post("b", reactions=500), post("c", reactions=50)]
        scores = score_posts(candidates, {})
        assert [s.post_key for s in scores] == ["a", "b", "c"]
        assert all(s.score is not None and 0 <= s.score <= 1 for s in scores)
        assert by_key(scores)["b"].score == max(s.score or 0 for s in scores)

    def test_weights_follow_plan_formula(self) -> None:
        # "top" wins reactions only; "low" wins comments and reposts.
        candidates = [
            post("top", reactions=100, comments=1, reposts=1),
            post("low", reactions=1, comments=100, reposts=100),
        ]
        scores = by_key(score_posts(candidates, {}))
        assert scores["top"].score == pytest.approx(0.40)
        assert scores["low"].score == pytest.approx(0.60)

    def test_creator_lift_lets_small_creator_outperformer_win(self) -> None:
        baselines = creator_baselines(
            [post(f"big{i}", "big", 1000, 100, 50) for i in range(3)]
            + [post(f"small{i}", "small", 5, 1, 0) for i in range(3)]
        )
        candidates = [
            post("big-average", "big", 1000, 100, 50),
            post("small-breakout", "small", 200, 30, 20),
        ]
        scores = by_key(score_posts(candidates, baselines))
        assert (scores["small-breakout"].score or 0) > (scores["big-average"].score or 0)
        assert "normalisation=creator-lift" in scores["small-breakout"].method

    def test_without_baseline_absolute_counts_decide(self) -> None:
        candidates = [post("big", "big", 1000, 100, 50), post("small", "small", 200, 30, 20)]
        scores = by_key(score_posts(candidates, {}))
        assert (scores["big"].score or 0) > (scores["small"].score or 0)
        assert "normalisation=window-median" in scores["big"].method

    def test_missing_metric_renormalises_weights(self) -> None:
        candidates = [
            post("a", reposts=None, reactions=50, comments=9),
            post("b", reactions=1, comments=1, reposts=1),
        ]
        a = by_key(score_posts(candidates, {}))["a"]
        assert a.score == pytest.approx(1.0)  # best on both available metrics
        assert "metrics=reactions,comments;" in a.method

    def test_post_without_metrics_is_unscored(self) -> None:
        scores = by_key(
            score_posts([post("none", reactions=None, comments=None, reposts=None), post("x")], {})
        )
        assert scores["none"].score is None
        assert scores["none"].velocity is None
        assert "metrics=none" in scores["none"].method

    def test_ties_share_average_percentile(self) -> None:
        candidates = [
            post("a", reactions=10, comments=2, reposts=1),
            post("b", reactions=10, comments=2, reposts=1),
            post("c", reactions=0, comments=0, reposts=0),
        ]
        scores = by_key(score_posts(candidates, {}))
        assert scores["a"].score == scores["b"].score == pytest.approx(0.75)

    def test_single_candidate_gets_full_percentile(self) -> None:
        assert score_posts([post("only")], {})[0].score == pytest.approx(1.0)

    def test_velocity_uses_age_with_minimum_one_hour(self) -> None:
        scores = by_key(
            score_posts(
                [
                    post("old", reactions=10, comments=5, reposts=5, age_hours=10),
                    post("new", reactions=10, comments=5, reposts=5, age_hours=0.1),
                ],
                {},
            )
        )
        assert scores["old"].velocity == pytest.approx(2.0)
        assert scores["new"].velocity == pytest.approx(20.0)

    def test_method_records_version_and_window(self) -> None:
        method = score_posts([post("a"), post("b")], {})[0].method
        assert method.startswith(METHOD_VERSION)
        assert "window_size=2" in method

    def test_scoring_is_deterministic(self) -> None:
        candidates = [post(str(i), reactions=i * 3 % 7) for i in range(20)]
        assert score_posts(candidates, {}) == score_posts(candidates, {})


class TestTopPosts:
    def test_returns_k_best_excluding_unscored(self) -> None:
        scores = [
            EngagementScore("a", 0.2, 1.0, "m"),
            EngagementScore("b", 0.9, 1.0, "m"),
            EngagementScore("c", None, None, "m"),
            EngagementScore("d", 0.5, 1.0, "m"),
        ]
        assert [s.post_key for s in top_posts(scores, 2)] == ["b", "d"]
        assert len(top_posts(scores, 10)) == 3

    def test_ties_broken_by_velocity(self) -> None:
        scores = [EngagementScore("slow", 0.5, 1.0, "m"), EngagementScore("fast", 0.5, 9.0, "m")]
        assert top_posts(scores, 1)[0].post_key == "fast"


def test_creators_without_history_are_not_favoured_over_those_with_it() -> None:
    """Regression: raw log counts must not be ranked against lifts in one window."""
    baselines = creator_baselines(
        [post(f"h{i}", "veteran", reactions=10, comments=1, reposts=1) for i in range(3)]
    )
    candidates = [
        post("veteran-breakout", "veteran", reactions=200, comments=5, reposts=5),
        post("newcomer-average", "newcomer", reactions=60, comments=5, reposts=5),
        post("veteran-normal", "veteran", reactions=30, comments=1, reposts=1),
    ]
    scores = by_key(score_posts(candidates, baselines))
    assert (scores["veteran-breakout"].score or 0) > (scores["newcomer-average"].score or 0)
