"""Small checks of measurement correctness and controlled orchestration outcomes."""
import json
from copy import deepcopy

import pytest

from evals.dataset import load_cases
from evals.metrics import impact_scores, macro_f1, summarize, wilson
from evals.offline import evaluate, SCENARIOS
from evals.run import import_recording


def test_failed_run_cannot_receive_neutral_accuracy_credit():
    case = next(c for c in load_cases() if c["id"] == "no-change")
    assert impact_scores(case, None)["correct"] == 0
    assert impact_scores(case, {"impacts": {"positive": [], "negative": []}})["correct"] == 4


def test_fixed_three_class_f1_and_wilson_bounds():
    score = macro_f1([("positive", "positive"), ("negative", "positive"), ("neutral", "neutral")])
    assert score["macro_f1"] == pytest.approx(5/9)
    assert score["support"] == {"positive": 1, "negative": 1, "neutral": 1}
    assert wilson(0, 0) is None
    assert wilson(10, 10)[0] < 1
    assert wilson(0, 10)[1] > 0


@pytest.mark.asyncio
@pytest.mark.parametrize("scenario", list(SCENARIOS))
async def test_controlled_fault_outcomes_are_measured(scenario):
    row = await evaluate(load_cases()[0], scenario=scenario, delay_ms=0)
    assert row["control_passed"], row
    assert row["quality"] is None  # Scripted results cannot count as model evaluation.
    assert row["outcome"] == SCENARIOS[scenario]


@pytest.mark.asyncio
async def test_comparison_uses_matched_successful_pairs():
    case = load_cases()[0]
    first = await evaluate(case, concurrency=1, delay_ms=0)
    second = await evaluate(case, concurrency=4, delay_ms=0)
    first["elapsed_ms"], second["elapsed_ms"] = 100, 50
    summary = summarize([first, second])
    assert summary["paired_speedup_median"] == 2
    assert summary["paired_speedup_n"] == 1
    second["outcome"] = "timeout"
    summary = summarize([first, second])
    assert summary["paired_speedup_median"] is None
    assert summary["completion_rate"] == .5
    assert summary["live_impact_accuracy"] is None


def test_browser_import_rejects_edited_and_interrupted_recordings(tmp_path):
    case = load_cases()[0]
    recording = {"schema_version":1, "mode":"browser", "case_id":case["id"], "case_snapshot":case,
        "capture_integrity":True, "dataset_match":True, "model":"test-only", "provider":"test-only",
        "base_url":"http://localhost:1234/v1", "started_at_utc":"2026-01-01T00:00:00Z",
        "outcome":"failed", "elapsed_ms":100, "events":[]}
    path = tmp_path/'recording.json'
    path.write_text(json.dumps(recording))
    row = import_recording(path)
    assert row["quality"]["correct"] == 0
    assert not row["control_passed"]
    for flag in ("capture_integrity", "dataset_match"):
        altered = deepcopy(recording); altered[flag] = False
        path.write_text(json.dumps(altered))
        with pytest.raises(ValueError, match="Interrupted or edited"):
            import_recording(path)


@pytest.mark.asyncio
async def test_unmatched_models_are_not_counted_as_paired_speedup():
    first = await evaluate(load_cases()[0], concurrency=1, delay_ms=0)
    second = deepcopy(first)
    second.update(model="different-model", variant="parallel")
    assert summarize([first, second])["paired_speedup_n"] == 0
    with pytest.raises(ValueError, match="Duplicate"):
        summarize([first, deepcopy(first)])
