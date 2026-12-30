# Calibration coverage for Agents' Last Exam v1.5

**How much of the benchmark did a calibration batch exercise?** Two summaries answer different questions. Counting completed cases gives more weight to tasks with larger calibration suites. Averaging each task's completion fraction weights all 113 tasks equally.

For a controlled example, suppose only the 19 rebuilt tasks have complete observations. That covers **909/1,097 cases (82.86%)** and **19/113 tasks (16.81%)**. The [test](test_audit.py) constructs this example in memory with Orbit's observation schema. These percentages illustrate the weighting effect. They are not results from Berkeley's runs.

## Resolve the plan before counting observations

The [public CSV](https://github.com/rdi-berkeley/agents-last-exam/blob/db160ba42e4682ef687a47c4b5e1c29df519bda8/metadata/tasks.csv) counts authored calibration declarations. [Orbit](https://github.com/AgentsLastExam/orbit/blob/2a7b8145488ab3625a4ec24949f4aa2cc045beb2/packages/orbit-core/src/orbit/core/taskspec.py#L1862-L1871) supplies a reference solution unless the task explicitly sets its expectation. These counts describe different stages.

| Release cohort | Tasks | Declarations | Explicit solutions | Resolved cases | Expected numbers |
| --- | ---: | ---: | ---: | ---: | ---: |
| New | 94 | 94 | 0 | 188 | 188 |
| Rebuilt | 19 | 901 | 11 | 909 | 1,440 |
| Total | 113 | 995 | 11 | 1,097 | 1,628 |

All 94 new tasks declare an untouched state expecting zero reward. Five reference cases change the default reward expectation and nine include other metrics. Those sets overlap. Across both cohorts, 179 cases specify a reward interval and 269 check more than one number.

The script reads the tracked CSV and TOMLs from one Git revision and verifies each case's script path in the Git tree. It resolves expectations using Orbit's public `TaskConfig` and `case_entry`/`case_path` functions. The two cohorts use the release-specific `metadata.suite` and `metadata.source_id` markers. Unexpected cohort metadata fails the audit. The output records Git object IDs for the manifest and tasks. The script does not download task assets, execute solutions or assess whether a grader actually awards the expected score.

## Reproduce from an empty directory

Requires Git and uv. The two sparse checkouts need the task metadata and Orbit core only. No provider, model keys, task assets or Docker are needed.

```bash
set -eu
git clone --single-branch --depth 1 --branch study/v15-calibration-coverage --filter=blob:none --no-checkout https://github.com/Frank2V/agents-last-exam.git ale
git -C ale sparse-checkout set --no-cone '/tasks/*/task.toml' '/metadata/tasks.csv' '/studies/v15_calibration/'
git -C ale checkout --detach HEAD
git clone --filter=blob:none --no-checkout https://github.com/AgentsLastExam/orbit.git orbit
git -C orbit sparse-checkout set --no-cone '/packages/orbit-core/src/'
git -C orbit checkout --detach 2a7b8145488ab3625a4ec24949f4aa2cc045beb2
export PYTHONPATH="$PWD/orbit/packages/orbit-core/src"
export PYTEST_DISABLE_PLUGIN_AUTOLOAD=1
run_audit() {
    uv run --no-project --python 3.12 --with pydantic==2.14.4 \
        --with 'atif[pydantic]==2.0.0' --with pytest==9.2.0 python "$@"
}
study=ale/studies/v15_calibration
run_audit "$study/audit.py" > inventory.json
diff -u "$study/expected.json" inventory.json
run_audit -m pytest -q "$study"
```

## Compare a private batch locally

Pass one or more `orbit calibrate` outputs as arguments to the last script, for example `run_audit "$study/audit.py" run-a/calibration.json run-b/calibration.json`. Keep observations private. Standard output contains counts and Git object IDs only.

* A completed episode contributes once to coverage even if its score fails the check. Incomplete attempts and retries remain visible. Multiple completions never add another case to the numerator.
* The script rejects incompatible engines, repeated run IDs, repeated task or episode IDs within one report, conflicting task spec hashes, unknown cases and changed expectations. Partial batches are allowed.
* Input reports must be from a trusted, common release and configuration. A consistent Orbit spec hash across reports cannot independently establish that a run used the published source, assets or VM image. Inspect the run locks separately. No leaderboard scores are selected or calculated.

This independent, AI-assisted study targets the [v1.5 release](https://github.com/rdi-berkeley/agents-last-exam/pull/160). It does not change benchmark tasks, runtime code or scoring.
