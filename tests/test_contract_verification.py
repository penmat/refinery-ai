import hashlib
import sys

from refinery_ai.migration_contracts import MigrationCheck, MigrationContract, MigrationGap
from refinery_ai.models import VerificationResult


def verify_contract(*args, **kwargs):
    from refinery_ai.migrations.contract_verification import verify_contract as run

    return run(*args, **kwargs)


def build():
    return VerificationResult(command=["mvn", "test"], exit_code=0, duration_seconds=0)


def run(contract, tmp_path, **kwargs):
    repo = tmp_path / "candidate"
    repo.mkdir(exist_ok=True)
    return verify_contract(contract, repo, tmp_path / "evidence", build(), **kwargs)


def test_runtime_failure_survives_green_build(tmp_path):
    contract = MigrationContract(
        checks=[MigrationCheck(id="startup", command=[sys.executable, "-c", "raise SystemExit(7)"])]
    )
    result = run(contract, tmp_path)
    assert not result.green
    assert result.contract_results[0].exit_code == 7
    assert result.failure_kind == "verification"


def test_required_gap_needs_independent_proof(tmp_path):
    check = MigrationCheck(
        id="login", command=[sys.executable, "-c", "pass"], capabilities=["oauth2-policy"]
    )
    gap = MigrationGap(
        id="custom", capability="oauth2-policy", reason="Custom flow", required_checks=["login"]
    )
    contract = MigrationContract(gaps=[gap], checks=[check])
    assert run(contract, tmp_path).green
    assert run(contract, tmp_path, agent_applied=True).green
    contract = MigrationContract(gaps=[gap.model_copy(update={"required_checks": []})])
    result = run(contract, tmp_path, agent_applied=True)
    assert not result.green
    assert result.unresolved_gaps == ["custom"]


def test_tampered_external_input_stops_before_execution(tmp_path):
    script = tmp_path / "check.py"
    script.write_text("pass")
    digest = hashlib.sha256(script.read_bytes()).hexdigest()
    contract = MigrationContract(
        checks=[
            MigrationCheck(
                id="policy", command=[sys.executable, str(script)], inputs={str(script): digest}
            )
        ]
    )
    script.write_text("raise Exception('must not execute')")
    result = run(contract, tmp_path)
    assert not result.green
    assert result.failure_kind == "integrity"
    assert "must not execute" not in result.stderr


def test_independent_inputs_cannot_live_in_agent_candidate(tmp_path):
    repo = tmp_path / "candidate"
    repo.mkdir()
    script = repo / "check.py"
    script.write_text("pass")
    contract = MigrationContract(
        checks=[
            MigrationCheck(
                id="policy",
                command=[sys.executable, str(script)],
                inputs={str(script): hashlib.sha256(script.read_bytes()).hexdigest()},
            )
        ]
    )
    assert run(contract, tmp_path).failure_kind == "integrity"


def test_optional_failure_is_reported_without_blocking(tmp_path):
    contract = MigrationContract(
        checks=[
            MigrationCheck(
                id="optional", command=[sys.executable, "-c", "raise SystemExit(1)"], required=False
            )
        ]
    )
    result = run(contract, tmp_path)
    assert result.green
    assert not result.contract_results[0].green


def test_check_cannot_change_its_pinned_input(tmp_path):
    script = tmp_path / "check.py"
    script.write_text("from pathlib import Path\nPath(__file__).write_text('pass')\n")
    contract = MigrationContract(
        checks=[
            MigrationCheck(
                id="policy",
                command=[sys.executable, str(script)],
                inputs={str(script): hashlib.sha256(script.read_bytes()).hexdigest()},
            )
        ]
    )
    result = run(contract, tmp_path)
    assert result.failure_kind == "integrity"
    assert not result.green


def test_receipt_cannot_claim_success_with_unresolved_obligations():
    from refinery_ai.migration_contracts import CheckResult

    value = build().model_copy(update={"unresolved_gaps": ["custom"]})
    assert not value.green
    value = build().model_copy(
        update={"contract_results": [CheckResult(id="runtime", exit_code=1)]}
    )
    assert not value.green


def test_runtime_failure_score_tracks_independent_progress():
    from refinery_ai.migration_contracts import CheckResult
    from refinery_ai.migrations.runner import _failure_score

    before = VerificationResult(
        command=["mvn"],
        exit_code=1,
        duration_seconds=0,
        contract_results=[CheckResult(id="a", exit_code=1), CheckResult(id="b", exit_code=1)],
    )
    after = before.model_copy(
        update={
            "contract_results": [CheckResult(id="a", exit_code=0), CheckResult(id="b", exit_code=1)]
        }
    )
    assert _failure_score(after) < _failure_score(before)


def test_each_check_attempt_gets_fresh_evidence_directory(tmp_path):
    definition = MigrationCheck(
        id="startup",
        command=[
            sys.executable,
            "-c",
            "from pathlib import Path; import sys; (Path(sys.argv[1]) / 'run').mkdir(parents=True)",
            "{artifacts}",
        ],
    )
    contract = MigrationContract(checks=[definition])
    assert run(contract, tmp_path).green
    assert run(contract, tmp_path).green


def test_verification_cannot_change_candidate_source(tmp_path):
    repo = tmp_path / "candidate"
    repo.mkdir()
    (repo / "policy.txt").write_text("before")
    definition = MigrationCheck(
        id="policy",
        command=[
            sys.executable,
            "-c",
            "from pathlib import Path; Path('policy.txt').write_text('after')",
        ],
    )
    result = run(MigrationContract(checks=[definition]), tmp_path)
    assert not result.green
    assert result.failure_kind == "integrity"
