"""Create a temporary, provider-free experiment with known gaps and repeated attempts."""

import json
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace

from ale_run.orchestration import (
    AgentSpec,
    EnvironmentSpec,
    ExperimentSpec,
    OutputSpec,
    Runner,
    TaskSpec,
)
from ale_run.orchestration.lifecycle import _build_run_meta
from ale_run.orchestration.run_writer import RunWriter
from ale_run.tasks.revision import task_revision

from .audit import audit, freeze


def experiment(root):
    agents = [
        AgentSpec(label, "example", {"model": model, "private_field": "never-export-this"})
        for label, model in [
            ("run", "org/model.1"),
            ("run", "org-model-1"),
            ("retry", "a"),
            ("repeat", "b"),
        ]
    ]
    spec = ExperimentSpec(
        "fixture", OutputSpec(str(root)), EnvironmentSpec(), agents, [TaskSpec("demo/hello")]
    )
    runner = Runner(spec)
    return runner.output_root, runner.enumerate_units()


def attempt(root, unit, *, status="completed", score=0.0, revision=None):
    model = unit.agent_spec.config["model"]
    writer = RunWriter(
        output_root=root,
        agent_id=unit.agent_id,
        model=model,
        task_path=unit.task_path,
        variant_index=unit.variant_index,
    )
    try:
        run = _build_run_meta(
            run_id=writer.run_id,
            unit=unit,
            config=SimpleNamespace(model=model),
            executor_type="local",
            status=status,
            score=score,
            phase=None,
            error_obj=None,
            error_str=None,
            total_s=1.0,
            trajectory=None,
            category=None,
            task_revision_value=revision or task_revision(Path("tasks") / unit.task_path),
        )
        writer.write_run_json(run)
        if score is not None:
            writer.write_eval_result(
                eval_status="success", score=score, eval_duration_s=1.0, error=None
            )
        return writer.run_dir
    finally:
        writer.close()


def demo(tmp):
    root, units = experiment(tmp)
    plan = freeze(units)
    attempt(root, units[0], status="failed", score=None)
    attempt(root, units[0], status="timeout", score=0)
    attempt(root, units[1], revision="old")
    attempt(root, units[2], status="cancelled", score=None)
    attempt(root, units[3], score=0.5)
    attempt(root, units[3], score=1)
    return audit(plan, root)


if __name__ == "__main__":
    with TemporaryDirectory() as tmp:
        print(json.dumps(demo(Path(tmp)), indent=2, sort_keys=True))
