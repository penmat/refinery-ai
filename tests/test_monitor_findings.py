import json
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from test_modernization_models import intent
from test_modernization_progress import evidence

from refinery_ai.config import Settings
from refinery_ai.modernization.runner import ModernizationRunner
from refinery_ai.modernization.store import IntentPlanStore
from refinery_ai.monitor.journals import JournalCatalog
from refinery_ai.monitor.server import create_app


def client(root):
    return TestClient(
        create_app(root, Path(".refinery"), allowed_host="127.0.0.1:8765"),
        base_url="http://127.0.0.1:8765",
    )


@pytest.mark.parametrize("blocked", [False, True])
def test_completion_report_exposes_actual_findings_and_limitations(tmp_path, blocked):
    plan = intent(tmp_path, mode="full", blocked_reasons=["No exact candidate"] if blocked else [])
    IntentPlanStore(tmp_path).save(plan)
    current = evidence(tmp_path)
    current.limitations = ["Dependency scan incomplete"]
    runner = ModernizationRunner(
        tmp_path, Settings(), collect=lambda: current, verify_final=lambda: True
    )
    result = runner.run(plan.plan_id, apply=True)
    catalog = JournalCatalog(tmp_path, Path(".refinery"))
    events = catalog.snapshot(plan.plan_id).events
    with client(tmp_path) as api:
        response = api.get(f"/api/runs/{plan.plan_id}/findings?generation={events[-1].generation}")
    assert response.status_code == 200
    payload = response.json()
    assert payload["run_id"] == plan.plan_id
    assert payload["generation"] == events[-1].generation
    assert payload["message"] == result.message
    assert payload["findings"] == result.findings
    assert payload["limitations"] == result.limitations
    assert payload["objectives"] == result.objectives
    assert result.findings  # Includes honest coverage gaps in this fixture.


def test_resumed_reports_remain_bound_to_their_generation(tmp_path):
    plan = intent(tmp_path, mode="full")
    IntentPlanStore(tmp_path).save(plan)
    current = evidence(tmp_path)
    current.limitations = ["First scan unavailable"]
    runner = ModernizationRunner(
        tmp_path, Settings(), collect=lambda: current, verify_final=lambda: True
    )
    runner.run(plan.plan_id, apply=True)
    current.limitations = ["Second scan incomplete"]
    runner.run(plan.plan_id, apply=True)
    with client(tmp_path) as api:
        first = api.get(f"/api/runs/{plan.plan_id}/findings?generation=0")
        second = api.get(f"/api/runs/{plan.plan_id}/findings?generation=1")
        assert first.status_code == second.status_code == 200
        assert "First scan unavailable" in first.json()["limitations"]
        assert "Second scan incomplete" in second.json()["limitations"]
        assert "Second scan incomplete" not in first.json()["limitations"]


def test_old_journal_has_no_report_and_cannot_select_invalid_identity(tmp_path):
    from test_monitor_journals import journal

    journal(tmp_path)
    with client(tmp_path) as api:
        assert api.get(f"/api/runs/{'a' * 32}/findings?generation=0").status_code == 404
        assert api.get(f"/api/runs/{'b' * 32}/findings?generation=0").status_code == 404
        assert api.get("/api/runs/bad/findings?generation=0").status_code == 400
        assert api.get(f"/api/runs/{'a' * 32}/findings?generation=-1").status_code == 422


@pytest.mark.parametrize(
    "case", ["symlink", "directory_symlink", "mismatch", "malformed", "large", "incomplete"]
)
def test_findings_api_rejects_unsafe_or_invalid_artifacts(tmp_path, case):
    from test_monitor_journals import journal

    journal(tmp_path)
    directory = tmp_path / ".refinery/monitor-findings"
    directory.mkdir()
    path = directory / f"{'a' * 32}-0.json"
    payload = {"run_id": "a" * 32, "generation": 0, "message": "Review", "findings": []}
    if case == "symlink":
        outside = tmp_path / "outside.json"
        outside.write_text(json.dumps(payload))
        path.symlink_to(outside)
    elif case == "directory_symlink":
        directory.rmdir()
        outside = tmp_path / "outside"
        outside.mkdir()
        (outside / path.name).write_text(json.dumps(payload))
        directory.symlink_to(outside, target_is_directory=True)
    else:
        if case == "mismatch":
            payload["generation"] = 1
        path.write_text(
            "{"
            if case == "malformed"
            else "x" * (16 * 1024 * 1024 + 1)
            if case == "large"
            else json.dumps(payload)
        )
    with client(tmp_path) as api:
        assert api.get(f"/api/runs/{'a' * 32}/findings?generation=0").status_code == 422


def test_findings_api_rejects_non_regular_files_without_blocking(tmp_path):
    import os
    import subprocess
    import sys

    from test_monitor_journals import journal

    if not hasattr(os, "mkfifo"):
        pytest.skip("Named pipes require POSIX")
    journal(tmp_path)
    directory = tmp_path / ".refinery/monitor-findings"
    directory.mkdir()
    os.mkfifo(directory / f"{'a' * 32}-0.json")
    script = """
import sys
from pathlib import Path
from fastapi.testclient import TestClient
from refinery_ai.monitor.server import create_app
with TestClient(create_app(Path(sys.argv[1]), Path('.refinery'), allowed_host='testserver')) as api:
    print(api.get('/api/runs/' + 'a' * 32 + '/findings?generation=0').status_code)
"""
    response = subprocess.run(
        [sys.executable, "-c", script, str(tmp_path)],
        capture_output=True,
        text=True,
        timeout=5,
        check=True,
    )
    assert response.stdout.strip() == "422"
