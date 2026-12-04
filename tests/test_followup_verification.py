import hashlib
import json

import pytest
from test_modernization_models import intent
from test_modernization_progress import evidence
from test_modernization_supplements import repair_plan

from refinery_ai.config import Settings
from refinery_ai.migration_contracts import MigrationCheck, MigrationContract
from refinery_ai.migrations.contract_verification import validate_check_inputs
from refinery_ai.modernization.runner import ModernizationRunner
from refinery_ai.modernization.supplements import SupplementStore
from refinery_ai.modernization.verification import bind_intent_verification


def frozen_root(tmp_path):
    repository = tmp_path / "candidate"
    repository.mkdir()
    probe = tmp_path / "probe.py"
    probe.write_text("raise SystemExit(1)")
    check = MigrationCheck(
        id="runtime",
        command=["python", str(probe)],
        inputs={str(probe): hashlib.sha256(probe.read_bytes()).hexdigest()},
    )
    root = intent(repository, mode="full")
    root.objectives[0].transformations[0].migration_contract = MigrationContract(checks=[check])
    return root, check, probe


@pytest.mark.parametrize("live_manifest", [False, True])
def test_followup_inherits_root_checks_without_loading_live_manifest(
    tmp_path, monkeypatch, live_manifest
):
    root, check, probe = frozen_root(tmp_path)
    probe.write_text("raise SystemExit(0)")
    manifest = tmp_path / "checks.json"
    manifest.write_text(
        json.dumps(
            {
                "schema_version": 1,
                "checks": [
                    {"id": "runtime", "command": ["python", str(probe)], "inputs": [str(probe)]}
                ],
            }
        )
    )
    settings = Settings(migration_verification_manifest=manifest if live_manifest else None)

    def resolve(repository, target, mode, received_settings, **kwargs):
        candidate = repair_plan(repository)
        bind_intent_verification(candidate, received_settings, followup=True)
        return candidate

    monkeypatch.setattr("refinery_ai.modernization.resolver.resolve_intent", resolve)
    result = ModernizationRunner(root.repository, settings).resolve_followup(
        root,
        evidence(root.repository),
        "b" * 32,
    )
    contract = result.objectives[0].transformations[0].migration_contract
    assert contract is not None
    assert contract.checks == [check]
    with pytest.raises(ValueError, match="changed"):
        validate_check_inputs(contract, root.repository)
    assert settings.migration_verification_manifest == (manifest if live_manifest else None)


@pytest.mark.parametrize("change", ["missing", "command", "inputs", "required", "additional"])
@pytest.mark.parametrize("restored", [False, True])
def test_supplement_must_preserve_frozen_root_checks(tmp_path, change, restored):
    root, check, _ = frozen_root(tmp_path)
    candidate = repair_plan(root.repository)
    step = candidate.objectives[0].transformations[0]
    step.migration_contract = MigrationContract(checks=[check.model_copy(deep=True)])
    store = SupplementStore(root.repository)
    if restored:
        identifier = store.append(root, [], candidate)
    if change == "missing":
        step.migration_contract = None
    elif change == "command":
        step.migration_contract.checks[0].command = ["true"]
    elif change == "inputs":
        step.migration_contract.checks[0].inputs = {}
    elif change == "required":
        step.migration_contract.checks[0].required = False
    else:
        step.migration_contract.checks.append(MigrationCheck(id="extra", command=["true"]))
    if restored:
        path = root.repository / ".refinery/modernization-supplements" / f"{identifier}.json"
        payload = json.loads(path.read_text())
        payload["supplement"]["plan"] = candidate.model_dump(mode="json")
        payload["content_digest"] = hashlib.sha256(
            json.dumps(payload["supplement"], sort_keys=True).encode()
        ).hexdigest()
        path.write_text(json.dumps(payload))
        with pytest.raises(ValueError, match="verification"):
            store.compose(root, [identifier])
    else:
        with pytest.raises(ValueError, match="verification"):
            store.append(root, [], candidate)
