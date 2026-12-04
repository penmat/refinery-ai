import hashlib
import json

import pytest

from refinery_ai.migration_contracts import MigrationCheck, MigrationContract, MigrationGap
from refinery_ai.migrations.contract_verification import validate_check_inputs


def _load(path, repository):
    from refinery_ai.verification_manifest import load_verification_manifest

    return load_verification_manifest(path, repository)


def _manifest(tmp_path, **changes):
    document = {
        "schema_version": 1,
        "checks": [
            {
                "id": "startup",
                "command": ["python", "probe.py", "{repository}", "{artifacts}"],
                "capabilities": ["dependency-cycle"],
                "inputs": ["probe.py"],
            }
        ],
    }
    document.update(changes)
    path = tmp_path / "verification.json"
    path.write_text(json.dumps(document))
    return path


def test_loader_freezes_external_inputs_and_preserves_argv(tmp_path):
    repository = tmp_path / "candidate"
    repository.mkdir()
    probe = tmp_path / "probe.py"
    probe.write_text("print('baseline')")
    checks = _load(_manifest(tmp_path), repository)
    assert checks[0].inputs == {str(probe): hashlib.sha256(probe.read_bytes()).hexdigest()}
    assert checks[0].command == ["python", str(probe), "{repository}", "{artifacts}"]
    probe.write_text("print('changed')")
    with pytest.raises(ValueError, match="changed"):
        validate_check_inputs(MigrationContract(checks=checks), repository)


@pytest.mark.parametrize("kind", ["missing", "internal", "symlink", "symlink-parent"])
def test_loader_rejects_untrusted_inputs(tmp_path, kind):
    repository = tmp_path / "candidate"
    repository.mkdir()
    probe = tmp_path / "probe.py"
    if kind == "internal":
        probe = repository / "probe.py"
        probe.write_text("pass")
    elif kind == "symlink":
        target = tmp_path / "target.py"
        target.write_text("pass")
        probe.symlink_to(target)
    elif kind == "symlink-parent":
        directory = tmp_path / "real"
        directory.mkdir()
        (directory / "probe.py").write_text("pass")
        link = tmp_path / "link"
        link.symlink_to(directory, target_is_directory=True)
        probe = link / "probe.py"
    manifest = _manifest(
        tmp_path,
        checks=[
            {
                "id": "startup",
                "command": ["python", str(probe)],
                "inputs": [str(probe)],
            }
        ],
    )
    with pytest.raises(ValueError, match="input"):
        _load(manifest, repository)


@pytest.mark.parametrize(
    "change",
    [
        {"schema_version": 2},
        {"unexpected": True},
        {"checks": [{"id": "probe", "command": "python probe.py"}]},
        {"checks": [{"id": "probe", "command": ["true"]}] * 2},
    ],
)
def test_loader_rejects_invalid_definitions(tmp_path, change):
    (tmp_path / "probe.py").write_text("pass")
    with pytest.raises(ValueError):
        _load(_manifest(tmp_path, **change), tmp_path / "candidate")


def test_loader_rejects_incorrect_supplied_digest(tmp_path):
    probe = tmp_path / "probe.py"
    probe.write_text("pass")
    manifest = _manifest(
        tmp_path,
        checks=[
            {
                "id": "startup",
                "command": ["python", str(probe)],
                "inputs": {str(probe): "0" * 64},
            }
        ],
    )
    with pytest.raises(ValueError, match="input"):
        _load(manifest, tmp_path / "candidate")


def test_binding_keeps_unverified_gaps_and_requires_matching_mandatory_checks():
    from refinery_ai.verification_manifest import bind_verification_checks

    contract = MigrationContract(
        gaps=[
            MigrationGap(id="cycle", capability="dependency-cycle", reason="Custom wiring"),
            MigrationGap(id="policy", capability="webdav-policy", reason="Custom policy"),
        ]
    )
    checks = [
        MigrationCheck(id="startup", command=["true"], capabilities=["dependency-cycle"]),
        MigrationCheck(
            id="optional", command=["true"], capabilities=["webdav-policy"], required=False
        ),
    ]
    bound = bind_verification_checks(contract, checks)
    assert bound.gaps[0].required_checks == ["startup"]
    assert bound.gaps[1].required_checks == []
    assert len(bound.checks) == 2
    assert contract.gaps[0].required_checks == []
    assert bind_verification_checks(None, []) is None
    assert bind_verification_checks(None, checks).checks == checks


def test_binding_cannot_replace_existing_check_definition():
    from refinery_ai.verification_manifest import bind_verification_checks

    existing = MigrationCheck(id="startup", command=["true"])
    contract = MigrationContract(checks=[existing])
    assert bind_verification_checks(contract, [existing]).checks == [existing]
    with pytest.raises(ValueError, match="check"):
        bind_verification_checks(contract, [MigrationCheck(id="startup", command=["false"])])


@pytest.mark.parametrize("argument", ["probe.py", "./probe.py"])
def test_relative_probe_executes_frozen_external_input_not_candidate(tmp_path, argument):
    import sys

    from refinery_ai.migrations.contract_verification import verify_contract
    from refinery_ai.models import VerificationResult

    repository = tmp_path / "candidate"
    repository.mkdir()
    (tmp_path / "probe.py").write_text("print('independent failure'); raise SystemExit(7)")
    (repository / "probe.py").write_text("print('candidate forged success')")
    manifest = _manifest(
        tmp_path,
        checks=[
            {
                "id": "runtime",
                "command": [sys.executable, argument],
                "inputs": ["probe.py"],
            }
        ],
    )
    checks = _load(manifest, repository)
    result = verify_contract(
        MigrationContract(checks=checks),
        repository,
        tmp_path / "artifacts",
        VerificationResult(command=["true"], exit_code=0, duration_seconds=0),
    )
    assert not result.green
    assert result.contract_results[0].exit_code == 7
    assert "independent failure" in result.contract_results[0].stdout
    assert "forged" not in result.contract_results[0].stdout


def test_ambiguous_relative_probe_is_rejected(tmp_path):
    other = tmp_path / "other"
    other.mkdir()
    probe = other / "probe.py"
    probe.write_text("pass")
    manifest = _manifest(
        tmp_path,
        checks=[
            {
                "id": "runtime",
                "command": ["python", "probe.py"],
                "inputs": [str(probe)],
            }
        ],
    )
    with pytest.raises(ValueError, match="ambiguous"):
        _load(manifest, tmp_path / "candidate")


def test_inline_option_uses_frozen_external_expectation(tmp_path):
    import sys

    from refinery_ai.migrations.contract_verification import verify_contract
    from refinery_ai.models import VerificationResult

    repository = tmp_path / "candidate"
    repository.mkdir()
    probe = tmp_path / "probe.py"
    probe.write_text(
        "import pathlib, sys\n"
        "expected = pathlib.Path(sys.argv[1].split('=', 1)[1]).read_text()\n"
        "raise SystemExit(int(expected))\n"
    )
    (tmp_path / "expected.txt").write_text("9")
    (repository / "expected.txt").write_text("0")
    manifest = _manifest(
        tmp_path,
        checks=[
            {
                "id": "runtime",
                "command": [sys.executable, str(probe), "--expected=expected.txt"],
                "inputs": ["probe.py", "expected.txt"],
            }
        ],
    )
    result = verify_contract(
        MigrationContract(checks=_load(manifest, repository)),
        repository,
        tmp_path / "artifacts",
        VerificationResult(command=["true"], exit_code=0, duration_seconds=0),
    )
    assert not result.green
    assert result.contract_results[0].exit_code == 9
