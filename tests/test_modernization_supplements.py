import json

import pytest
from test_modernization_models import intent

from refinery_ai.modernization.models import (
    CompletionPredicate,
    ModernizationObjective,
    TargetSelection,
    TransformationSpec,
)
from refinery_ai.modernization.store import intent_digest
from refinery_ai.modernization.supplements import SupplementStore


def repair_plan(root):
    target = TargetSelection(component="dependency", group="g", artifact="a", version="2.0")
    objective = ModernizationObjective(
        id="security-1",
        category="security",
        rationale="Fix CVE",
        evidence_ids=["discovery"],
        target=target,
        advisory_ids=["CVE-test"],
        affected_coordinates=["pkg:maven/g/a@1.0"],
        completion=CompletionPredicate(
            kind="finding", analyzer="dependencies", finding_ids=["CVE-test"]
        ),
        transformations=[
            TransformationSpec(
                recipe="org.openrewrite.maven.UpgradeDependencyVersion",
                artifact="g:r:1.0",
                options={"groupId": "g", "artifactId": "a", "newVersion": "2.0"},
                effects=["security"],
            )
        ],
    )
    return intent(root, mode="full", targets=[target], objectives=[objective])


def test_supplements_preserve_original_and_validate_historical_digests(tmp_path):
    original = intent(tmp_path, mode="full")
    digest = intent_digest(original)
    store = SupplementStore(tmp_path)
    repair = repair_plan(tmp_path)
    saved = store.append(original, [], repair)
    effective, accepted = store.compose(original, [saved])
    assert intent_digest(original) == digest
    assert accepted == {digest, intent_digest(effective)}
    assert effective.plan_id == original.plan_id
    assert effective.objectives[-1].id == f"supp:{saved}:security-1"
    assert effective.objectives[-1].evidence_ids == [f"supp:{saved}:discovery"]
    assert effective.targets[-1].version == "2.0"
    resumed, resumed_digests = SupplementStore(tmp_path).compose(original, [saved])
    assert intent_digest(resumed) == intent_digest(effective)
    assert resumed_digests == accepted


def test_supplements_cannot_be_reordered_or_reused_for_another_root(tmp_path):
    original = intent(tmp_path, mode="full")
    store = SupplementStore(tmp_path)
    first = store.append(original, [], repair_plan(tmp_path))
    second = store.append(original, [first], repair_plan(tmp_path))
    with pytest.raises(ValueError, match=r"chain|parent"):
        store.compose(original, [second, first])
    with pytest.raises(ValueError, match=r"root|destination"):
        store.compose(intent(tmp_path, mode="full"), [first])
    with pytest.raises(ValueError, match=r"duplicate|chain|parent"):
        store.compose(original, [first, first])


def test_supplement_tampering_is_rejected(tmp_path):
    original = intent(tmp_path, mode="full")
    store = SupplementStore(tmp_path)
    saved = store.append(original, [], repair_plan(tmp_path))
    path = tmp_path / ".refinery" / "modernization-supplements" / f"{saved}.json"
    value = json.loads(path.read_text())
    value["supplement"]["plan"]["objectives"][0]["rationale"] = "changed"
    path.write_text(json.dumps(value))
    with pytest.raises(ValueError, match="digest"):
        store.compose(original, [saved])


@pytest.mark.parametrize("change", ["java", "framework", "repository", "mode"])
def test_supplement_cannot_change_destination(tmp_path, change):
    original = intent(tmp_path, mode="full")
    repair = repair_plan(tmp_path)
    if change == "java":
        repair.requested_jdk = 25
    elif change == "framework":
        repair.targets[0].component = "spring_boot"
    elif change == "repository":
        repair.repository = tmp_path / "other"
    else:
        repair.mode = "recommended"
    with pytest.raises(ValueError):
        SupplementStore(tmp_path).append(original, [], repair)


def test_later_security_target_supersedes_old_optional_upgrade(tmp_path):
    root = repair_plan(tmp_path)
    later = repair_plan(tmp_path)
    later.targets[0].version = "3.0"
    later.objectives[0].target.version = "3.0"
    later.objectives[0].transformations[0].options["newVersion"] = "3.0"
    store = SupplementStore(tmp_path)
    saved = store.append(root, [], later)
    effective, _ = store.compose(root, [saved])
    assert effective.objectives[0].disposition == "advisory"
    assert "Superseded" in effective.objectives[0].rationale
    assert effective.objectives[-1].disposition == "executable"
    assert root.objectives[0].disposition == "executable"


def test_supplement_cannot_supersede_required_dependency(tmp_path):
    root = repair_plan(tmp_path)
    root.objectives[0].required = True
    later = repair_plan(tmp_path)
    later.targets[0].version = "3.0"
    later.objectives[0].target.version = "3.0"
    later.objectives[0].transformations[0].options["newVersion"] = "3.0"
    store = SupplementStore(tmp_path)
    with pytest.raises(ValueError, match="required"):
        store.append(root, [], later)


def test_later_family_repair_supersedes_other_member_target(tmp_path):
    root = repair_plan(tmp_path)
    root.objectives[0].transformations[0].recipe = "refinery.UpgradeBootFamily"
    root.objectives[0].transformations[0].options = {
        "property": "jackson-bom.version",
        "newVersion": "2.21.4",
    }
    later = repair_plan(tmp_path)
    later.targets[0].artifact = "b"
    later.objectives[0].target.artifact = "b"
    later.objectives[0].transformations[0].recipe = "refinery.UpgradeBootFamily"
    later.objectives[0].transformations[0].options = {
        "property": "jackson-bom.version",
        "newVersion": "2.21.7",
    }
    store = SupplementStore(tmp_path)
    saved = store.append(root, [], later)
    effective, _ = store.compose(root, [saved])
    assert effective.objectives[0].disposition == "advisory"


def test_supplement_write_does_not_follow_predictable_temporary_symlink(tmp_path):
    root = intent(tmp_path, mode="full")
    repair = repair_plan(tmp_path)
    store = SupplementStore(tmp_path)
    state = tmp_path / ".refinery/modernization-supplements"
    state.mkdir(parents=True)
    outside = tmp_path / "outside"
    outside.write_text("preserve")
    (state / f"{repair.plan_id}.json.tmp").symlink_to(outside)
    store.append(root, [], repair)
    assert outside.read_text() == "preserve"
