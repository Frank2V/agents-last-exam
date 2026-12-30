"""Stress test ALE resume on synthetic records using the shipped agent identities.

Run inside either checkout. No agent or provider is invoked. Only synthetic logs
are written to a temporary directory. Preset environment references use dummy strings.
"""

import json
import os
import sys
from collections import defaultdict
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

sys.path.insert(0, str(Path.cwd()))
from ale_run.cli import _filter_resume
from ale_run.orchestration.config_loader import _ENV_RE, _build_agent_from_path
from ale_run.orchestration.experiment_spec import AgentSpec, RunUnit
from ale_run.orchestration.run_writer import (
    RunWriter,
    slug_agent,
    slug_model,
    slug_task,
)
from ale_run.tasks.revision import task_revision


def presets():
    for path in sorted(Path("configs/agents").glob("*.yaml")):
        names = _ENV_RE.findall(path.read_text())
        with patch.dict(os.environ, dict.fromkeys(names, "unused"), clear=True):
            spec = _build_agent_from_path(str(path), base_dir=Path.cwd())
        yield spec.id, spec.class_, spec.config.get("model", "")


def record(root, agent_id, harness, model, revision):
    writer = RunWriter(
        output_root=root,
        agent_id=agent_id,
        model=model,
        task_path="demo/hello",
        variant_index=0,
    )
    try:
        writer.write_run_json(
            {
                "schema_version": 2,
                "agent": {"id": agent_id, "class": harness, "model": model},
                "task": {
                    "path": "tasks/demo/hello",
                    "revision": revision,
                    "variant_index": 0,
                },
                "status": "completed",
                "score": 0.0,
            }
        )
        writer.write_eval_result(eval_status="success", score=0.0, eval_duration_s=1.0, error=None)
        assert all((writer.run_dir / path).is_file() for path in ("run.json", "eval_result.json"))
    finally:
        writer.close()


def main():
    identities = list(presets())
    tasks = [
        line.strip()
        for line in Path("selected_tasks/full.txt").read_text().splitlines()
        if line.strip() and not line.lstrip().startswith("#")
    ]
    keys = {
        (slug_agent(agent), slug_model(model), slug_task(task))
        for agent, _, model in identities
        for task in tasks
    }
    summary = {
        "published_presets": len(identities),
        "listed_task_paths": len(tasks),
        "distinct_planning_keys_at_variant_0": len(keys),
        "distinct_raw_combinations": len(set(identities)) * len(set(tasks)),
    }
    assert len(identities) == 24 and len(tasks) == 122, "Expected the v1.1 snapshot from 2e91edd"
    # This checks the path namespace only. Runtime compatibility is not assumed.
    assert len(keys) == len(identities) * len(tasks)

    with TemporaryDirectory() as temp:
        root = Path(temp)
        revision = task_revision(Path("tasks/demo/hello"))
        cases = defaultdict(list)
        for agent, harness, model in identities:
            record(root, agent, harness, model, revision)
            # Add punctuation that the corresponding path transformation drops.
            alt_id = agent + "!"
            alt_model = model + "!"
            assert alt_id != agent and slug_agent(alt_id) == slug_agent(agent)
            assert alt_model != model and slug_model(alt_model) == slug_model(model)
            for kind, new_id, new_class, new_model in (
                ("same", agent, harness, model),
                ("colliding_id", alt_id, harness, model),
                ("colliding_model", agent, harness, alt_model),
                ("different_harness", agent, harness + ".Other", model),
                ("distinct_path", agent, harness, model + "-control"),
            ):
                spec = AgentSpec(new_id, new_class, {"model": new_model})
                cases[kind].append(RunUnit(new_id, spec, "demo/hello", 0))
        summary["units_retained_for_rerun"] = {
            name: len(_filter_resume(units, root)) for name, units in cases.items()
        }
        # A valid prior attempt must still count if another identity shares its directory.
        for u in cases["colliding_model"]:
            record(
                root,
                u.agent_id,
                u.agent_spec.class_,
                u.agent_spec.config["model"],
                revision,
            )
        summary["after_both_models_complete"] = len(
            _filter_resume(cases["colliding_model"] + cases["same"], root)
        )
    print(json.dumps(summary, indent=2))


if __name__ == "__main__":
    main()
