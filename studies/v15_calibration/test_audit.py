import json

import pytest
from audit import ROOT, Plan, coverage, inventory, load_plan, task_plan
from orbit.core.calibration import CalibrationObservation

NAME = "agentslastexam/demo"
ZERO = {"reward": 0}
ONE = {"reward": 1}


def fixture(cases):
    raw = {
        "task": {"name": NAME},
        "metadata": {"suite": "ALE v1.5"},
        "schema_version": "0.2",
        "calibration": cases,
    }
    row = {"task": "demo", "calibration_cases": len(cases)}
    files = {
        "tasks/demo/solution/solve.sh",
        "tasks/demo/calibration/untouched/solve.sh",
    }
    return row, raw, files


def test_release_counts():
    _, plan = load_plan(ROOT)
    assert inventory(plan) == {
        "tasks": 113,
        "declared": 995,
        "resolved_cases": 1097,
        "solution_overrides": 11,
        "non_default_solution_reward": 5,
        "solution_with_extra_metrics": 9,
        "untouched_expecting_zero": 111,
        "multiple_metrics": 269,
        "interval_reward": 179,
        "expected_values": 1628,
    }
    assert sum(len(t.expectations) for t in plan.values() if t.cohort == "new") == 188


def test_implicit_and_explicit_solutions():
    cases = [{"name": "untouched", "expect": ZERO}]
    _, implicit = task_plan(*fixture(cases))
    assert implicit.expectations == {"solution": ONE, "untouched": ZERO}
    cases.append(
        {"name": "solution", "expect": {"reward": [0.4, 0.6], "extra": {"x": 3}}}
    )
    _, explicit = task_plan(*fixture(cases))
    assert explicit.expectations == {
        "solution": {"reward": (0.4, 0.6), "extra.x": 3},
        "untouched": ZERO,
    }


@pytest.mark.parametrize("mistake", ["id", "count", "solution", "untouched"])
def test_manifest_drift(mistake):
    row, config, files = fixture([{"name": "untouched", "expect": ZERO}])
    if mistake == "id":
        row["task"] = "different"
    elif mistake == "count":
        row["calibration_cases"] += 1
    else:
        files = {p for p in files if mistake not in p}
    with pytest.raises(ValueError):
        task_plan(row, config, files)


def case(name="untouched", reward=0, *, expect=None):
    finished = reward is not None
    if expect is None:
        expect = ZERO
    passed = finished and expect["reward"] == reward
    return {
        "name": name,
        "expect": expect,
        "passed": passed,
        "attempt": {
            "status": "completed" if finished else "agent_error",
            "episode_id": name,
            "rewards": {"reward": reward} if finished else None,
            "result_path": "result.json",
            "lock_path": "run.lock" if finished else None,
            "lock_digest": "sha256:" + "0" * 64 if finished else None,
        },
        "observed": {"reward": reward} if finished else {},
        "failures": [] if passed else [{"code": "test", "message": "fixture"}],
    }


def report(cases, *, run="x", task=NAME, spec="a", commit="example"):
    raw = {
        "run_id": run,
        "engine": {"version": "0.2.0", "commit": commit},
        "tasks": [
            {
                "name": task,
                "cases": cases,
                "spec_hash": "sha256:" + spec * 64,
                "passed": all(c["passed"] for c in cases),
            }
        ],
    }
    return CalibrationObservation.model_validate_json(json.dumps(raw), strict=True)


PLAN = {
    NAME: Plan("new", 1, False, {"solution": ONE, "untouched": ZERO}),
    "agentslastexam/second": Plan("rebuilt", 1, True, {"solution": ONE}),
}


def test_coverage_is_distinct_from_success():
    first = report([case(reward=1), case("solution", 1, expect=ONE)])
    assert not first.tasks[0].passed
    result = coverage(PLAN, [first])
    assert result["completed_cases"] == 2
    assert result["fully_covered_tasks"] == 1
    assert result["case_coverage"] == pytest.approx(2 / 3)
    assert result["task_balanced_coverage"] == 0.5


def test_retries_and_repeated_completions():
    failed = report([case(reward=None)])
    assert coverage(PLAN, [failed])["attempted_without_completion"] == 1
    result = coverage(
        PLAN, [failed, report([case()], run="y"), report([case()], run="z")]
    )
    assert result["additional_attempts"] == 2
    assert result["cases_with_multiple_completions"] == 1
    assert result["completed_cases"] == 1
    assert result["missing_cases"] == 2
    assert result["task_balanced_coverage"] == 0.25


@pytest.mark.parametrize(
    "change",
    [
        {"run": "x"},
        {"spec": "b"},
        {"commit": "different"},
        {"task": "unknown"},
    ],
)
def test_incompatible_reports(change):
    with pytest.raises(ValueError):
        coverage(PLAN, [report([case()]), report([case()], **{"run": "y", **change})])


@pytest.mark.parametrize("wrong", [case("unknown"), case(expect=ONE)])
def test_wrong_expectation_or_case(wrong):
    with pytest.raises(ValueError):
        coverage(PLAN, [report([wrong])])


def test_reused_episode():
    other = case("solution", 1, expect=ONE)
    other["attempt"]["episode_id"] = "untouched"
    with pytest.raises(ValueError, match="episode"):
        coverage(PLAN, [report([case(), other])])


def test_weighting_on_the_release_plan():
    # Model a cohort-only snapshot without running any task. Each case completes
    # with a synthetic result. Coverage must be independent of the pass flag.
    _, plan = load_plan(ROOT)
    tasks = []
    for name, task in plan.items():
        if task.cohort != "rebuilt":
            continue
        cases = []
        for key, expected in task.expectations.items():
            row = case(key, 0, expect=expected)
            row["attempt"]["episode_id"] = f"{name}/{key}"
            row["passed"] = False
            row["failures"] = [{"code": "fixture", "message": "synthetic"}]
            cases.append(row)
        tasks.append(
            {
                "name": name,
                "cases": cases,
                "passed": False,
                "spec_hash": "sha256:" + "a" * 64,
            }
        )
    raw = {
        "run_id": "fixture",
        "engine": {"version": "0.2.0", "commit": "fixture"},
        "tasks": tasks,
    }
    sample = CalibrationObservation.model_validate_json(json.dumps(raw), strict=True)
    result = coverage(plan, [sample])
    assert result["fully_covered_tasks"] == 19
    assert result["completed_cases"] == 909
    assert result["missing_cases"] == 188
    assert result["case_coverage"] == pytest.approx(909 / 1097)
    assert result["task_balanced_coverage"] == pytest.approx(19 / 113)
