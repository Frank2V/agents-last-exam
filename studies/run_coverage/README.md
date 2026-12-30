# Do four successful evaluations cover four planned runs?

In this controlled example **two of four** planned units have a valid score and **one** has exactly one valid score. Counting successful evaluation files gives four. Two belong to one unit and another belongs to an old revision.

| Plan row | Synthetic evidence | Classification |
| --- | --- | --- |
| 1 | Failed attempt, then a scored timeout with score zero | Unique |
| 2 | Only a score for an older task revision, in a directory shared with row 1 | Missing |
| 3 | A cancelled attempt | Unscored |
| 4 | Two completions with scores 0.5 and 1 | Multiple |

This is a synthetic counterexample to counting files. It tells us nothing about the completeness of any published benchmark. The [fixture](demo.py) uses ALE's own unit enumerator, metadata builder, task revision function and run writer. The [audit](audit.py) only reads a snapshot. It never launches an agent, reruns an evaluation, picks a score or modifies the runner.

## Replay

Use a Python 3.12 checkout of this branch. The demo writes six attempts to a temporary directory and removes them on exit. No credentials, models, VMs or private records are needed. With uv, the following commands work from the repository root.

```bash
set -eu
export GRADIO_ANALYTICS_ENABLED=False HF_HUB_OFFLINE=1 DO_NOT_TRACK=1
run_study() {
    uv run --no-project --python 3.12 --with pyyaml==6.0.3 --with pydantic==2.12.5 \
        --with python-dotenv==1.2.1 --with pytest==9.2.0 --with pytest-asyncio==1.5.0 \
        --with openenv-core==0.3.0 --with cua-bench==0.2.7 python -m "$@"
}
run_study pytest -q -o asyncio_default_fixture_loop_scope=function studies/run_coverage
run_study studies.run_coverage.demo | diff -u studies/run_coverage/expected.json -
```

The last command should print no differences. A sparse checkout needs only `ale_run/`, `tasks/demo/hello/`, `studies/run_coverage/` and `pyproject.toml`. uv can warn about absent workspace members in such a checkout. The commands resolve the listed dependencies independently.

## What the denominator means

Use the intended, filtered `Runner.enumerate_units()` list **before** resume filtering. From the repository root, call `freeze(units)` at planning time and save the returned list privately as JSON. It hashes each distinct task tree once. A row contains the original agent ID, harness class, explicit model string, task path relative to `tasks/`, nonnegative variant index and task revision. Keep the plan independent of the logs. Reconstructing it from observed attempts would omit units with no records.

Run `run_study studies.run_coverage.audit PLAN.json OUTPUT_ROOT` against a trusted, quiescent copy of one experiment's output root. Use the original ALE hierarchy, including the experiment name in OUTPUT_ROOT. Duplicate plan keys are rejected. The tool checks schema-v2 identity, directory layout and run ID, then requires a completed or timed-out attempt with a numeric score in [0, 1] matching a successful, error-free evaluation. The report uses one-based plan positions and counts. The plan itself can contain sensitive identifiers and should stay local.

* `with_scored_attempt / planned` is coverage. The units flagged `multiple` need a prespecified selection policy before aggregation, even when scores agree.
* `extra_attempts` counts additional attempts attributable to planned units. It cannot distinguish retries from intentional replicates.
* `missing` means no attributable matching record. Review `unmatched_attempts` before interpreting a missing row. Moved directories, unreadable metadata and other revisions can all leave a gap.

The prototype assumes one declared run per six-field identity. Freeze explicit resolved model names and assign distinct IDs to changes in sampling settings, image versions or budgets. The audit does not reconstruct those settings, infer identities from legacy logs or recover a missing finalization from event streams. It does not inspect trajectories or artifacts. Review and agree on the intended denominator and retry policy before using it on a study.

This AI-assisted prototype is independent of the [resume identity patch and replay](https://github.com/Frank2V/agents-last-exam/blob/1c2c9b1c620722eea7fe3bd98695f9f141dbbcd0/studies/resume_identity/README.md). It is based on [ALE 2e91edd](https://github.com/rdi-berkeley/agents-last-exam/commit/2e91edd3cd26baa35a38127c90c8e5241dfbe62f).
