"""Compare a frozen ALE run plan against a read-only snapshot of schema-v2 outputs."""

import argparse
import json
from collections import Counter
from collections.abc import Iterable, Iterator
from dataclasses import asdict, dataclass
from pathlib import Path

from ale_run.orchestration.experiment_spec import RunUnit
from ale_run.orchestration.run_writer import build_run_id, slug_agent, slug_model, slug_task
from ale_run.tasks.revision import task_revision


@dataclass(frozen=True)
class Unit:
    agent_id: str
    harness: str
    model: str
    task_path: str
    variant_index: int
    revision: str

    def __post_init__(self) -> None:
        if not all(
            isinstance(s, str) and s.strip()
            for s in (self.agent_id, self.harness, self.task_path, self.revision)
        ):
            raise ValueError("Incomplete identity")
        if (
            not isinstance(self.model, str)
            or type(self.variant_index) is not int
            or self.variant_index < 0
        ):
            raise ValueError("Invalid model or variant")
        if any(part in ("", ".", "..") for part in self.task_path.split("/")):
            raise ValueError("Expected a relative task path")

    @classmethod
    def from_run(cls, run: dict) -> "Unit":
        if type(run["schema_version"]) is not int or run["schema_version"] != 2:
            raise ValueError("Unsupported schema")
        agent, task = run["agent"], run["task"]
        path = task["path"]
        if not isinstance(path, str) or not path.startswith("tasks/"):
            raise ValueError("Missing task prefix")
        return cls(
            agent["id"],
            agent["class"],
            agent["model"],
            path.removeprefix("tasks/"),
            task["variant_index"],
            task["revision"],
        )

    def matches_location(self, relative: Path, run_id: str | None) -> bool:
        expected = (
            slug_agent(self.agent_id),
            slug_model(self.model),
            slug_task(self.task_path),
            f"v{self.variant_index}",
        )
        return relative.parent.parts == expected and run_id == build_run_id(
            agent_id=self.agent_id,
            model=self.model,
            task_path=self.task_path,
            variant_index=self.variant_index,
            ts=relative.name,
        )


def freeze(units: Iterable[RunUnit]) -> list[dict]:
    """Project the selected RunUnits before resume filtering. Do not serialize credentials."""
    revisions = {}
    plan = []
    for u in units:
        if u.task_path not in revisions:
            revisions[u.task_path] = task_revision(Path("tasks") / u.task_path)
        unit = Unit(
            u.agent_id,
            u.agent_spec.class_,
            u.agent_spec.config.get("model", ""),
            u.task_path,
            u.variant_index,
            revisions[u.task_path],
        )
        plan.append(asdict(unit))
    return plan


def _attempts(root: Path, depth: int = 0) -> Iterator[Path]:
    # RunWriter stores <agent>/<model>/<task>/v<index>/<timestamp>. Never enter artifacts.
    if root.is_symlink():
        raise ValueError("Symlinks in the run directory tree are unsupported")
    if depth == 5:
        yield root
        return
    for child in root.iterdir():
        if child.is_symlink() or child.is_dir():
            yield from _attempts(child, depth + 1)


def _read(path: Path) -> dict:
    if path.is_symlink() or not path.is_file():
        raise ValueError("Expected a regular file")
    result = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(result, dict):
        raise TypeError("Expected a JSON object")
    return result


def _verdict(folder: Path, run: dict) -> str:
    if run.get("status") not in ("completed", "timeout"):
        return "nonterminal_or_failed"
    try:
        evaluation = _read(folder / "eval_result.json")
    except (OSError, TypeError, ValueError):
        return "unreadable_evaluation"
    if evaluation.get("eval_status") != "success" or evaluation.get("error"):
        return "evaluation_failed"
    score = run.get("score")
    if type(score) not in (float, int) or not 0 <= score <= 1:
        return "invalid_score"
    other = evaluation.get("score")
    if type(other) not in (float, int) or score != other:
        return "score_mismatch"
    return "scored"


def audit(plan: list[dict], root: Path) -> dict:
    """Count evidence without selecting a score, exposing run metadata or modifying outputs."""
    if not isinstance(plan, list) or not plan:
        raise ValueError("Expected a nonempty list of planned units")
    units = [Unit(**item) for item in plan]
    if len(set(units)) != len(units):
        raise ValueError("Duplicate planned identity")
    counts = {key: Counter() for key in units}
    unmatched = Counter()
    for folder in _attempts(root):
        try:
            run = _read(folder / "run.json")
            key = Unit.from_run(run)
        except (KeyError, TypeError, ValueError, OSError):
            unmatched["unattributed"] += 1
            continue
        if not key.matches_location(folder.relative_to(root), run.get("run_id")):
            unmatched["inconsistent_location"] += 1
        elif key not in counts:
            unmatched["outside_plan"] += 1
        else:
            counts[key][_verdict(folder, run)] += 1

    rows = []
    states = Counter()
    for number, outcomes in enumerate(counts.values(), 1):
        valid = outcomes["scored"]
        if not outcomes:
            state = "missing"
        elif valid == 0:
            state = "unscored"
        elif valid == 1:
            state = "unique"
        else:
            state = "multiple"
        states[state] += 1
        rows.append({"plan_row": number, "state": state, "attempts": dict(outcomes)})
    return {
        "planned": len(rows),
        "states": dict(states),
        "with_scored_attempt": states["unique"] + states["multiple"],
        "extra_attempts": sum(max(0, c.total() - 1) for c in counts.values()),
        "unmatched_attempts": dict(unmatched),
        "units": rows,
    }


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("plan", type=Path)
    parser.add_argument("output_root", type=Path)
    args = parser.parse_args()
    try:
        result = audit(json.loads(args.plan.read_text(encoding="utf-8")), args.output_root)
    except (ValueError, OSError, TypeError):
        parser.error("Invalid plan or unreadable output tree. Check the manifest and snapshot.")
    print(json.dumps(result, indent=2, sort_keys=True))


if __name__ == "__main__":
    main()
