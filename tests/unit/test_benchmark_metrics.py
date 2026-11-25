from scripts.benchmark_phase0 import (
    BenchmarkQuery,
    IndexStats,
    PipelineReport,
    evaluate,
    evaluate_gate,
    p95,
)


def test_p95_uses_nearest_rank() -> None:
    assert p95([1.0, 2.0, 3.0, 4.0, 5.0]) == 5.0
    assert p95([]) == 0.0


def test_evaluate_computes_success_and_mrr() -> None:
    query = BenchmarkQuery(
        id="q1",
        text="laptop",
        category="object",
        relevant_sha256=("b" * 64,),
    )
    report = evaluate(
        "test",
        lambda item: ["a" * 64, "b" * 64],
        [query],
        available=True,
    )
    assert report.success_at_10 == 1.0
    assert report.mrr == 0.5
    assert report.available is True


def test_evaluate_marks_unavailable_pipeline() -> None:
    query = BenchmarkQuery(
        id="q1",
        text="laptop",
        category="object",
        relevant_sha256=("b" * 64,),
    )
    report = evaluate("clip", lambda item: [], [query], available=False)
    assert report.available is False
    assert report.success_at_10 == 0.0


def make_stats(p95_index_ms: float = 100.0, malformed: int = 0) -> IndexStats:
    return IndexStats(
        image_count=10,
        fallback_count=1,
        malformed_json_count=malformed,
        embedding_failure_count=0,
        p95_index_ms=p95_index_ms,
        fallback_rate=0.1,
    )


def make_hybrid(
    success: float = 0.8,
    mrr: float = 0.6,
    latency: float = 100.0,
    available: bool = True,
) -> PipelineReport:
    return PipelineReport(
        name="hybrid",
        available=available,
        success_at_10=success,
        mrr=mrr,
        p95_search_ms=latency,
        query_count=10,
    )


def test_gate_passes_within_thresholds() -> None:
    passed, failures = evaluate_gate([make_hybrid()], make_stats(), 200.0)
    assert passed is True
    assert failures == ()


def test_gate_reports_each_failure() -> None:
    passed, failures = evaluate_gate(
        [make_hybrid(success=0.5, mrr=0.4, latency=400.0)],
        make_stats(p95_index_ms=5000.0, malformed=1),
        500.0,
    )
    assert passed is False
    assert len(failures) == 6
