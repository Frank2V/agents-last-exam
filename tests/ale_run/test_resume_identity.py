"""Resume must distinguish agent configurations with identical output paths."""

from __future__ import annotations

import json

import pytest

from ale_run import cli
from ale_run.orchestration.experiment_spec import AgentSpec, RunUnit
from ale_run.orchestration.run_writer import RunWriter
from ale_run.tasks.revision import task_revision


@pytest.fixture
def scored_run(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    task = tmp_path / "tasks" / "demo" / "example"
    task.mkdir(parents=True)
    logs = tmp_path / "logs"
    writer = RunWriter(
        output_root=logs,
        agent_id="trial-v1",
        model="org/model.1",
        task_path="demo/example",
        variant_index=0,
    )
    try:
        writer.write_run_json(
            {
                "schema_version": 2,
                "agent": {"id": "trial-v1", "class": "dummy", "model": "org/model.1"},
                "task": {"revision": task_revision(task)},
                "status": "completed",
                "score": 0.0,
            }
        )
        writer.write_eval_result(
            eval_status="success",
            score=0.0,
            eval_duration_s=1.0,
            error=None,
        )
    finally:
        writer.close()
    return logs, writer.run_dir / "run.json"


@pytest.mark.parametrize(
    "agent_id,harness,model,skip",
    [
        ("trial-v1", "dummy", "org/model.1", True),
        ("trial_v1", "dummy", "org/model.1", False),
        ("trial-v1", "dummy", "org-model-1", False),
        ("trial-v1", "custom", "org/model.1", False),
    ],
)
def test_resume_checks_agent_identity(scored_run, agent_id, harness, model, skip):
    logs, _ = scored_run
    agent = AgentSpec(agent_id, harness, {"model": model})
    unit = RunUnit(agent_id, agent, "demo/example", 0)
    assert cli._unit_already_done(unit, logs) is skip


@pytest.mark.parametrize("metadata", [{}, {"agent": None}, {"agent": {}}])
def test_resume_rejects_incomplete_v2_identity(scored_run, metadata):
    logs, path = scored_run
    record = json.loads(path.read_text())
    del record["agent"]
    path.write_text(json.dumps({**record, **metadata}))
    agent = AgentSpec("trial-v1", "dummy", {"model": "org/model.1"})
    unit = RunUnit(agent.id, agent, "demo/example", 0)
    assert not cli._unit_already_done(unit, logs)
