"""Integration checks with ALE's own plan enumerator, metadata builder and run writer."""

import json
import sys
from dataclasses import replace

import pytest

from studies.run_coverage.audit import audit, freeze, main
from studies.run_coverage.demo import attempt, demo, experiment


def test_declared_fixture(tmp_path):
    result = demo(tmp_path)
    assert result["states"] == {"unique": 1, "missing": 1, "unscored": 1, "multiple": 1}
    assert result["unmatched_attempts"] == {"outside_plan": 1}
    assert result["planned"] == 4
    assert result["extra_attempts"] == 2
    assert result["with_scored_attempt"] == 2
    assert [r["state"] for r in result["units"]] == ["unique", "missing", "unscored", "multiple"]


def test_shared_directory_and_identical_retries(tmp_path):
    root, units = experiment(tmp_path)
    first = attempt(root, units[0])
    second = attempt(root, units[1])
    assert first.parent == second.parent and first != second
    attempt(root, units[1])
    report = audit(freeze(units[:2]), root)
    assert report["states"] == {"unique": 1, "multiple": 1}
    assert report["extra_attempts"] == 1


@pytest.mark.parametrize(
    "field,value",
    [
        ("agent_id", "RUN"),
        ("harness", "other"),
        ("model", "org-model-1"),
        ("task_path", "demo__hello"),
        ("variant_index", 1),
        ("revision", "older"),
    ],
)
def test_a_single_identity_difference_is_decisive(tmp_path, field, value):
    root, units = experiment(tmp_path)
    attempt(root, units[0])
    plan = freeze(units[:1])
    plan[0][field] = value
    result = audit(plan, root)
    assert result["states"] == {"missing": 1}
    assert result["unmatched_attempts"] == {"outside_plan": 1}


@pytest.mark.parametrize(
    "status,score,expected",
    [
        ("timeout", 0, "unique"),
        ("completed", 1, "unique"),
        ("completed", 0.25, "unique"),
        ("failed", 0.8, "unscored"),
        ("cancelled", 0, "unscored"),
        ("completed", None, "unscored"),
        ("completed", True, "unscored"),
        ("completed", False, "unscored"),
        ("completed", 1.01, "unscored"),
        ("completed", -0.01, "unscored"),
        ("completed", float("nan"), "unscored"),
        ("completed", float("inf"), "unscored"),
        ("completed", "0", "unscored"),
    ],
)
def test_score_requirements(tmp_path, status, score, expected):
    root, units = experiment(tmp_path)
    attempt(root, units[0], status=status, score=score)
    assert audit(freeze(units[:1]), root)["states"] == {expected: 1}


@pytest.mark.parametrize(
    "change",
    [
        {"score": False},
        {"score": 0.3},
        {"error": {"message": "redacted"}},
        {"eval_status": "failed"},
    ],
)
def test_eval_file_must_agree(tmp_path, change):
    root, units = experiment(tmp_path)
    path = attempt(root, units[0]) / "eval_result.json"
    path.write_text(json.dumps({**json.loads(path.read_text()), **change}))
    assert audit(freeze(units[:1]), root)["states"] == {"unscored": 1}


@pytest.mark.parametrize(
    "file,content",
    [
        ("run.json", b"{"),
        ("run.json", b"[]"),
        ("run.json", b"{}"),
        ("eval_result.json", b"null"),
        ("eval_result.json", b"\xff"),
    ],
)
def test_unreadable_attempt_does_not_hide_a_valid_attempt(tmp_path, file, content):
    root, units = experiment(tmp_path)
    (attempt(root, units[0]) / file).write_bytes(content)
    attempt(root, units[0])
    result = audit(freeze(units[:1]), root)
    assert result["states"] == {"unique": 1}
    if file == "run.json":
        assert result["unmatched_attempts"] == {"unattributed": 1}
    else:
        assert result["units"][0]["attempts"] == {"scored": 1, "unreadable_evaluation": 1}


def test_moved_attempt_is_not_credited(tmp_path):
    root, units = experiment(tmp_path)
    folder = attempt(root, units[0])
    folder.rename(folder.with_name("moved"))
    report = audit(freeze(units[:1]), root)
    assert report["states"] == {"missing": 1}
    assert report["unmatched_attempts"] == {"inconsistent_location": 1}


def test_reject_duplicate_or_invalid_plan(tmp_path):
    root, units = experiment(tmp_path)
    plan = freeze(units[:1])
    for invalid in ([], plan + plan, [dict(plan[0], variant_index=False)]):
        with pytest.raises(ValueError):
            audit(invalid, root)


def test_cli_reads_only_metadata_and_does_not_write(tmp_path, monkeypatch, capsys):
    root, units = experiment(tmp_path)
    variant = replace(units[0], variant_index=3)
    folder = attempt(root, variant)
    (folder / "trajectory.json").write_text("not valid JSON")
    plan = tmp_path / "plan.json"
    plan.write_text(json.dumps(freeze([variant])))
    assert "never-export-this" not in plan.read_text()
    before = {p: p.read_bytes() for p in root.rglob("*") if p.is_file()}
    monkeypatch.setattr(sys, "argv", ["audit", str(plan), str(root)])
    main()
    out = capsys.readouterr().out
    assert json.loads(out)["states"] == {"unique": 1}
    for value in ["never-export-this", "org/model.1", str(tmp_path), "demo/hello"]:
        assert value not in out
    assert before == {p: p.read_bytes() for p in root.rglob("*") if p.is_file()}


def test_linked_records_are_not_used(tmp_path):
    root, units = experiment(tmp_path)
    file = attempt(root, units[0]) / "run.json"
    target = file.rename(tmp_path / "external")
    file.symlink_to(target)
    assert audit(freeze(units[:1]), root)["unmatched_attempts"] == {"unattributed": 1}
    (root / "link").symlink_to(tmp_path, target_is_directory=True)
    with pytest.raises(ValueError, match="Symlinks"):
        audit(freeze(units[:1]), root)


@pytest.mark.parametrize(
    "change",
    [
        {"schema_version": 1},
        {"schema_version": 2.0},
        {"task": None},
        {"agent": []},
    ],
)
def test_malformed_metadata_is_never_a_match(tmp_path, change):
    root, units = experiment(tmp_path)
    record = attempt(root, units[0]) / "run.json"
    record.write_text(json.dumps({**json.loads(record.read_text()), **change}))
    result = audit(freeze(units[:1]), root)
    assert result["states"] == {"missing": 1}
    assert result["unmatched_attempts"] == {"unattributed": 1}


def test_missing_root_is_an_input_error(tmp_path, monkeypatch, capsys):
    root, units = experiment(tmp_path)
    plan = tmp_path / "plan.json"
    plan.write_text(json.dumps(freeze(units)))
    monkeypatch.setattr(sys, "argv", ["audit", str(plan), str(root)])
    with pytest.raises(SystemExit) as exc:
        main()
    assert exc.value.code == 2
    captured = capsys.readouterr()
    assert not captured.out
    assert str(tmp_path) not in captured.err
