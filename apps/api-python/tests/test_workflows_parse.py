"""Every GitHub Actions workflow must be valid YAML with the shape GitHub needs.

A workflow GitHub cannot parse is not rejected loudly: it registers under its
file path, runs zero jobs and "fails" on every push. The nightly database backup
shipped like that once (a colon inside a step name), so text searches alone are
not enough: the files are parsed here.
"""
from pathlib import Path

import pytest
import yaml

WORKFLOWS = sorted((Path(__file__).resolve().parents[3] / ".github" / "workflows").glob("*.yml"))


def _load(path):
    return yaml.safe_load(path.read_text(encoding="utf-8"))


def _triggers(doc):
    # PyYAML reads the bare key `on` as the boolean True (YAML 1.1).
    return doc.get("on", doc.get(True))


@pytest.mark.parametrize("path", WORKFLOWS, ids=lambda p: p.name)
def test_the_workflow_is_valid_yaml(path):
    assert isinstance(_load(path), dict)


@pytest.mark.parametrize("path", WORKFLOWS, ids=lambda p: p.name)
def test_the_workflow_has_a_name_triggers_and_jobs(path):
    doc = _load(path)
    assert doc.get("name"), "a workflow without a name shows up as its file path"
    assert _triggers(doc), "no trigger means it never runs"
    assert doc.get("jobs"), "no jobs means nothing to run"


@pytest.mark.parametrize("path", WORKFLOWS, ids=lambda p: p.name)
def test_every_job_has_a_runner_and_steps(path):
    for name, job in _load(path)["jobs"].items():
        assert job.get("runs-on"), f"{path.name}: job {name} has no runner"
        steps = job.get("steps")
        assert steps, f"{path.name}: job {name} has no steps"
        for step in steps:
            assert step.get("run") or step.get("uses"), f"{path.name}: a step in {name} does nothing"


def test_the_backup_can_be_started_by_hand_and_on_a_schedule():
    doc = _load(next(p for p in WORKFLOWS if p.name == "database-backup.yml"))
    triggers = _triggers(doc)
    assert "workflow_dispatch" in triggers and triggers["schedule"][0]["cron"]
