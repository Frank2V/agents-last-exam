"""Count ALE v1.5 calibration cases and reconcile optional Orbit calibration.json files."""

import argparse
import csv
import io
import json
import subprocess
import tomllib
from collections import Counter
from dataclasses import dataclass
from pathlib import Path
from statistics import mean

from orbit.core.calibration import CalibrationObservation
from orbit.core.task import case_entry, case_path
from orbit.core.taskspec import SOLUTION_CASE, TaskConfig
from orbit.core.verdict import Status

ROOT = Path(__file__).resolve().parents[2]


@dataclass(frozen=True)
class Plan:
    cohort: str
    declared: int
    overrides_solution: bool
    expectations: dict[str, dict]


def task_plan(row: dict[str, str], raw: dict, files: set[str]) -> tuple[str, Plan]:
    config = TaskConfig.model_validate(raw)
    folder = row["task"]
    name = str(config.task.name)
    if name != f"agentslastexam/{folder}":
        raise ValueError(f"Task ID disagrees with the manifest for {folder}")
    if int(row["calibration_cases"]) != len(config.calibration):
        raise ValueError(f"Declared case count disagrees for {folder}")
    if (
        config.metadata.get("suite") == "ALE v1.5"
        and "source_id" not in config.metadata
    ):
        cohort = "new"
    elif "source_id" in config.metadata and "suite" not in config.metadata:
        cohort = "rebuilt"
    else:
        raise ValueError(f"Cannot assign release cohort for {folder}")

    expected = {}
    for case in config.calibration_cases:
        path = (
            f"tasks/{folder}/{case_path(case.name)}/{case_entry(config.environment.os)}"
        )
        if path not in files:
            raise ValueError(f"Missing tracked case entry {path}")
        expected[case.name] = case.expectations()
    return name, Plan(
        cohort,
        len(config.calibration),
        any(case.name == SOLUTION_CASE for case in config.calibration),
        expected,
    )


def load_plan(root: Path) -> tuple[dict[str, str], dict[str, Plan]]:
    def git(*args):
        return subprocess.check_output(["git", "-C", str(root), *args]).decode()

    # Read the same immutable revision for the CSV, the TOMLs and the entry-point inventory.
    revision = git("rev-parse", "HEAD").strip()
    files = set(
        git("ls-tree", "-r", "-z", "--name-only", revision, "--", "tasks").split("\0")
    )
    manifest = git("show", f"{revision}:metadata/tasks.csv")
    rows = list(csv.DictReader(io.StringIO(manifest)))
    actual = {
        p.split("/")[1] for p in files if p.count("/") == 2 and p.endswith("/task.toml")
    }
    if not rows or len(actual) != len(rows) or {r["task"] for r in rows} != actual:
        raise ValueError("Need exactly one CSV row per task.toml")
    plan = {}
    for row in rows:
        config = tomllib.loads(git("show", f"{revision}:tasks/{row['task']}/task.toml"))
        name, entry = task_plan(row, config, files)
        plan[name] = entry
    source = {
        "tasks_tree": git("rev-parse", f"{revision}:tasks").strip(),
        "manifest_blob": git("rev-parse", f"{revision}:metadata/tasks.csv").strip(),
    }
    return source, plan


def inventory(plan: dict[str, Plan]) -> dict:
    cases = [case for task in plan.values() for case in task.expectations.values()]
    return {
        "tasks": len(plan),
        "declared": sum(t.declared for t in plan.values()),
        "solution_overrides": sum(t.overrides_solution for t in plan.values()),
        "non_default_solution_reward": sum(
            task.expectations[SOLUTION_CASE]["reward"] != 1 for task in plan.values()
        ),
        "solution_with_extra_metrics": sum(
            len(task.expectations[SOLUTION_CASE]) > 1 for task in plan.values()
        ),
        "resolved_cases": len(cases),
        "expected_values": sum(map(len, cases)),
        "multiple_metrics": sum(len(case) > 1 for case in cases),
        "interval_reward": sum(isinstance(case["reward"], tuple) for case in cases),
        "untouched_expecting_zero": sum(
            task.expectations.get("untouched", {}).get("reward") == 0
            for task in plan.values()
        ),
    }


def coverage(plan: dict[str, Plan], reports: list[CalibrationObservation]) -> dict:
    """Count completed observations, including unexpected scores, at most once per case."""
    run_ids = set()
    hashes = {}
    attempts = Counter()
    completed = Counter()
    if len({(r.engine.version, r.engine.commit) for r in reports}) > 1:
        raise ValueError("Cannot pool different Orbit versions")
    for report in reports:
        if report.run_id in run_ids:
            raise ValueError("Repeated run ID")
        run_ids.add(report.run_id)
        seen = set()
        episode_ids = set()
        for task in report.tasks:
            if task.name not in plan or task.name in seen:
                raise ValueError("Unknown or repeated task within a report")
            seen.add(task.name)
            if hashes.setdefault(task.name, task.spec_hash) != task.spec_hash:
                raise ValueError("Cannot pool different task specifications")
            for case in task.cases:
                expected = plan[task.name].expectations.get(case.name)
                if expected != case.expect:
                    raise ValueError("Unknown case or changed expectation")
                if case.attempt.episode_id in episode_ids:
                    raise ValueError("Repeated episode ID within a report")
                episode_ids.add(case.attempt.episode_id)
                key = (task.name, case.name)
                attempts[key] += 1
                if case.attempt.status is Status.COMPLETED:
                    completed[key] += 1

    sizes = {name: len(task.expectations) for name, task in plan.items()}
    counts = Counter(name for name, _ in completed)
    return {
        "runs": len(reports),
        "missing_cases": sum(sizes.values()) - len(attempts),
        "attempted_without_completion": len(attempts) - len(completed),
        "additional_attempts": attempts.total() - len(attempts),
        "cases_with_multiple_completions": sum(n > 1 for n in completed.values()),
        "completed_cases": len(completed),
        "fully_covered_tasks": sum(
            counts[name] == size for name, size in sizes.items()
        ),
        "case_coverage": len(completed) / sum(sizes.values()),
        "task_balanced_coverage": mean(
            counts[name] / size for name, size in sizes.items()
        ),
    }


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "observations", type=Path, nargs="*", help="Orbit calibration.json files"
    )
    args = parser.parse_args()
    source, plan = load_plan(ROOT)
    result = {"source": source, "all": inventory(plan)}
    for cohort in ("new", "rebuilt"):
        result[cohort] = inventory(
            {k: v for k, v in plan.items() if v.cohort == cohort}
        )
    if args.observations:
        try:
            reports = [
                CalibrationObservation.model_validate_json(p.read_bytes(), strict=True)
                for p in args.observations
            ]
        except (OSError, ValueError):
            parser.error("Cannot read a report as an Orbit calibration observation")
        result["observations"] = coverage(plan, reports)
    print(json.dumps(result, sort_keys=True, indent=2))


if __name__ == "__main__":
    main()
