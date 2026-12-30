# Can one ALE run accidentally satisfy another on resume?

In a shared output directory, `org/model.1` and `org-model-1` have the same model slug. At [2e91edd](https://github.com/rdi-berkeley/agents-last-exam/commit/2e91edd3cd26baa35a38127c90c8e5241dfbe62f), a scored completion for the first can make the runner skip the second. The [proposed fix and regression tests](https://github.com/Frank2V/agents-last-exam/commit/dc86d5277d86c803c897d08039abcd770b1ccd8c) check the saved agent ID, class and model.

**Scope.** The 24 supplied agent presets and 122 published task paths give 2,928 distinct directory keys at variant zero. This checks names only. It establishes neither runtime compatibility nor a problem with any published score.

## Controlled replay

For each preset, use the real `RunWriter` to save a synthetic successful zero-score completion on `demo/hello`. Keep the task revision and variant fixed. Change one identity field at a time. The table counts units **still scheduled** by `_filter_resume`, out of 24 per row.

| New request | Expected | Baseline | Patch |
| --- | ---: | ---: | ---: |
| Original identity | 0 | 0 | 0 |
| Different agent ID, same slug | 24 | 0 | 24 |
| Different model, same slug | 24 | 0 | 24 |
| Different harness class | 24 | 0 | 24 |
| Different model and directory | 24 | 24 | 24 |

After recording both models under their common slug, both revisions correctly skip all 48 completed requests. See the [baseline](base.json), [patched result](fixed.json) and [replay](replay.py).

The collisions are intentional. A trailing exclamation mark exercises the slug transformation and a placeholder class exercises harness identity. These inputs never reach a provider. The 72 mismatches test the decision rule, so their frequency cannot estimate real-world prevalence. The patch does not distinguish sampling settings or reconstruct identities missing from legacy records.

## Reproduce locally

Run in a scratch directory with Git and uv. Only the framework, public presets, task list, demo and study are needed. The parent of the patch supplies the baseline. No API keys, model calls, cloud resources or private logs are needed.

```bash
set -eu
git clone --branch study/resume-identity --single-branch --depth 3 --filter=blob:none --no-checkout https://github.com/Frank2V/agents-last-exam.git ale-replay
cd ale-replay
git sparse-checkout set --no-cone '/ale_run/' '/configs/agents/' '/tasks/demo/hello/' '/selected_tasks/full.txt' '/studies/resume_identity/'
git checkout --detach HEAD
study="$PWD/studies/resume_identity"
for entry in base:2e91edd3cd26baa35a38127c90c8e5241dfbe62f fixed:dc86d5277d86c803c897d08039abcd770b1ccd8c; do
    ref=${entry#*:}
    label=${entry%:*}
    git worktree add --detach --no-checkout "../ale-$label" "$ref"
    (
        cd "../ale-$label"
        git sparse-checkout set --no-cone '/ale_run/' '/configs/agents/' '/tasks/demo/hello/' '/selected_tasks/full.txt'
        git checkout --detach "$ref"
        uv run --no-project --python 3.12 --with pyyaml==6.0.3 --with pydantic==2.12.5 --with python-dotenv==1.2.1 python "$study/replay.py" > replay.json
        diff -u "$study/$label.json" replay.json
    )
done
```

The replay reads the checkout in the current directory. The expected outputs are pinned to the two revisions above. Both diffs should be empty. This AI-assisted experiment lives on a separate fork branch so the proposed code change stays small.
