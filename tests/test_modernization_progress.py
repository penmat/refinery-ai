from test_modernization_models import intent

from refinery_ai.models import BuildSystem, DiscoverySnapshot
from refinery_ai.modernization.evidence import ProjectEvidence
from refinery_ai.modernization.progress import check_objectives


def evidence(root, java="21"):
    return ProjectEvidence(
        snapshot=DiscoverySnapshot(
            repository=root, build_system=BuildSystem.MAVEN, java_version=java
        ),
        revision="abc",
        build_fingerprint="build",
        source_fingerprint="source",
        module_versions={".": {"java": java, "spring_boot": None}},
    )


def test_exact_versions_all_modules(tmp_path):
    plan = intent(tmp_path)
    result = evidence(tmp_path)
    assert check_objectives(plan, result, [])[0].status == "satisfied"
    result.module_versions["child"] = {"java": "17"}
    assert check_objectives(plan, result, [])[0].status == "pending"


def test_source_requires_verified_receipt(tmp_path):
    from refinery_ai.modernization.models import CompletionPredicate

    plan = intent(tmp_path)
    plan.objectives[0].completion = CompletionPredicate(kind="receipt")
    assert check_objectives(plan, evidence(tmp_path), [])[0].status == "pending"


def test_security_scan_outage_leaves_objective_incomplete(tmp_path):
    from refinery_ai.modernization.models import CompletionPredicate

    plan = intent(tmp_path)
    plan.objectives[0].completion = CompletionPredicate(
        kind="finding", analyzer="dependencies", finding_ids=["CVE-test"]
    )
    assert check_objectives(plan, evidence(tmp_path), [])[0].status == "blocked"


def test_source_finding_disappearance_still_requires_receipts(tmp_path):
    from refinery_ai.modernization.models import AnalysisAvailability, CompletionPredicate

    plan = intent(tmp_path)
    plan.objectives[0].category = "source"
    plan.objectives[0].completion = CompletionPredicate(
        kind="finding", analyzer="sonarqube", finding_ids=["rule"]
    )
    observed = evidence(tmp_path)
    observed.analysis = [AnalysisAvailability(analyzer="sonarqube", status="completed")]
    observed.findings = {"sonarqube": []}
    assert check_objectives(plan, observed, [])[0].status == "pending"


def test_bom_security_target_checks_owner_and_fresh_graph(tmp_path):
    from refinery_ai.modernization.models import (
        AnalysisAvailability,
        CompletionPredicate,
        TargetSelection,
    )

    plan = intent(tmp_path)
    target = TargetSelection(component="dependency", group="g", artifact="bom", version="2.0")
    plan.targets = [target]
    objective = plan.objectives[0]
    objective.target = target
    objective.category = "security"
    objective.completion = CompletionPredicate(
        kind="finding", analyzer="dependencies", finding_ids=["CVE-test"]
    )
    observed = evidence(tmp_path)
    observed.analysis = [AnalysisAvailability(analyzer="dependencies", status="completed")]
    observed.owners = {"g:bom": {"kind": "bom", "version": "2.0"}}
    observed.findings = {"dependencies": []}
    assert check_objectives(plan, observed, [])[0].status == "satisfied"
    observed.owners["g:bom"]["version"] = "1.0"
    assert check_objectives(plan, observed, [])[0].status == "pending"


def test_java_version_alone_cannot_skip_locked_source_migration(tmp_path):
    from types import SimpleNamespace

    from refinery_ai.models import RecipePriority, RecipeRecommendation

    plan = intent(tmp_path)
    step = plan.objectives[0].transformations[0]
    step.recipe_lock = {
        "original_recipe": step.recipe,
        "active_recipe": "refinery.locked.Java21",
        "documents": [],
        "selections": [],
    }
    observed = evidence(tmp_path, java="21")
    assert check_objectives(plan, observed, [])[0].status == "pending"
    recipe = RecipeRecommendation(
        recipe=step.recipe,
        recipe_artifact=step.artifact,
        recipe_lock=step.recipe_lock,
        objective_id="java",
        reason="Java",
        evidence=["discovery"],
        expected_benefit="Java",
        priority=RecipePriority.HIGH,
        confidence=1,
    )
    receipt = SimpleNamespace(
        recipe=recipe,
        execution=SimpleNamespace(green=True),
        verification=SimpleNamespace(green=True),
    )
    assert check_objectives(plan, observed, [receipt])[0].status == "satisfied"
    recipe.recipe_lock = {**step.recipe_lock, "active_recipe": "changed"}
    assert check_objectives(plan, observed, [receipt])[0].status == "pending"


def removed_dependency_case(root):
    """A verified framework migration replaced the original JAXB dependency."""
    import json
    from types import SimpleNamespace

    from refinery_ai.modernization.models import (
        AnalysisAvailability,
        CompletionPredicate,
        EvidenceReference,
        ModernizationObjective,
        TargetSelection,
        TransformationSpec,
    )

    plan = intent(root)
    target = TargetSelection(
        component="dependency", group="javax.xml.bind", artifact="jaxb-api", version="2.3.1"
    )
    plan.targets.append(target)
    plan.objectives.append(
        ModernizationObjective(
            id="maintenance-2",
            category="dependency",
            rationale="Maintain JAXB",
            evidence_ids=["dependencies"],
            target=target,
            transformations=[
                TransformationSpec(
                    recipe="org.openrewrite.maven.UpgradeDependencyVersion",
                    artifact="g:a:1.0",
                    options={
                        "groupId": "javax.xml.bind",
                        "artifactId": "jaxb-api",
                        "newVersion": "2.3.1",
                    },
                )
            ],
            completion=CompletionPredicate(kind="version", component="dependency", version="2.3.1"),
        )
    )
    plan.evidence.append(
        EvidenceReference(
            id="dependencies",
            source="dependencies",
            detail=json.dumps(
                {
                    "status": "completed",
                    "tool": {
                        "metadata": {
                            "resolvedDependencies": [
                                {
                                    "group": "javax.xml.bind",
                                    "artifact": "jaxb-api",
                                    "version": "2.3.0",
                                }
                            ]
                        }
                    },
                }
            ),
        )
    )
    observed = evidence(root)
    observed.analysis = [
        AnalysisAvailability(analyzer="dependencies", status="completed", fingerprint="build")
    ]
    observed.inventory = [
        {"group": "jakarta.xml.bind", "artifact": "jakarta.xml.bind-api", "version": "4.0.2"}
    ]
    receipt = SimpleNamespace(
        recipe=SimpleNamespace(
            objective_id="java",
            recipe="example.Java21",
            recipe_artifact="g:a:1.0",
            options={},
            recipe_lock=None,
        ),
        checkpoint="abc",
        execution=SimpleNamespace(green=True),
        verification=SimpleNamespace(green=True),
    )
    return plan, observed, receipt


def test_verified_dependency_replacement_satisfies_obsolete_maintenance(tmp_path):
    from refinery_ai.modernization.store import intent_digest

    plan, observed, receipt = removed_dependency_case(tmp_path)
    digest = intent_digest(plan)
    progress = check_objectives(plan, observed, [receipt])[-1]
    assert progress.status == "satisfied"
    assert "absent" in progress.reason.lower()
    assert intent_digest(plan) == digest


def test_verified_dependency_removal_without_replacement(tmp_path):
    plan, observed, receipt = removed_dependency_case(tmp_path)
    observed.inventory = []
    assert check_objectives(plan, observed, [receipt])[-1].status == "satisfied"


def test_removed_dependency_requires_complete_current_evidence(tmp_path):
    for status, fingerprint in [
        ("partial", "build"),
        ("unavailable", "build"),
        ("off", "build"),
        ("completed", "old"),
    ]:
        plan, observed, receipt = removed_dependency_case(tmp_path)
        observed.analysis[0].status = status
        observed.analysis[0].fingerprint = fingerprint
        assert check_objectives(plan, observed, [receipt])[-1].status != "satisfied"


def test_removed_dependency_requires_verified_current_receipt(tmp_path):
    for flaw in [
        "missing",
        "old_revision",
        "failed_execution",
        "failed_tests",
        "unknown_objective",
    ]:
        plan, observed, receipt = removed_dependency_case(tmp_path)
        if flaw == "old_revision":
            receipt.checkpoint = "old"
        if flaw == "failed_execution":
            receipt.execution.green = False
        if flaw == "failed_tests":
            receipt.verification.green = False
        if flaw == "unknown_objective":
            receipt.recipe.objective_id = "unrelated"
        receipts = [] if flaw == "missing" else [receipt]
        assert check_objectives(plan, observed, receipts)[-1].status != "satisfied"


def test_removed_dependency_requires_original_inventory(tmp_path):
    for detail in [None, "{}", "not-json", '{"status":"partial","tool":{"metadata":{}}}']:
        plan, observed, receipt = removed_dependency_case(tmp_path)
        if detail is None:
            plan.evidence.pop()
        else:
            plan.evidence[-1].detail = detail
        assert check_objectives(plan, observed, [receipt])[-1].status != "satisfied"


def test_removed_dependency_cannot_bypass_required_or_remaining_target(tmp_path):
    from refinery_ai.models import Dependency

    for condition in ["required", "other_module", "declared", "owner", "bom"]:
        plan, observed, receipt = removed_dependency_case(tmp_path)
        if condition == "required":
            plan.objectives[-1].required = True
        if condition == "other_module":
            observed.inventory.append(
                {
                    "group": "javax.xml.bind",
                    "artifact": "jaxb-api",
                    "version": "2.3.0",
                    "module": "child",
                }
            )
        if condition == "declared":
            observed.snapshot.dependencies.append(
                Dependency(group="javax.xml.bind", artifact="jaxb-api")
            )
        if condition in {"owner", "bom"}:
            observed.owners["javax.xml.bind:jaxb-api"] = {
                "kind": "bom" if condition == "bom" else "direct",
                "version": "2.3.0",
            }
        assert check_objectives(plan, observed, [receipt])[-1].status != "satisfied"


def advisory_case(root):
    from refinery_ai.modernization.models import (
        AnalysisAvailability,
        CompletionPredicate,
        ModernizationObjective,
    )

    plan = intent(root)
    reason = "No verified direct dependency owner and supported fix"
    prefix = "Address CVE-original in pkg:maven/g/a@1.0"
    plan.objectives.append(
        ModernizationObjective(
            id="security-1",
            category="security",
            disposition="advisory",
            rationale=f"{prefix}. {reason}",
            evidence_ids=["discovery"],
            advisory_ids=["CVE-original"],
            affected_coordinates=["pkg:maven/g/a@1.0"],
            completion=CompletionPredicate(
                kind="finding", analyzer="dependencies", finding_ids=["CVE-original"]
            ),
        )
    )
    plan.limitations = [f"{prefix}: {reason}", "Unrelated compatibility limitation"]
    observed = evidence(root)
    observed.analysis = [
        AnalysisAvailability(analyzer="dependencies", status="completed", fingerprint="build")
    ]
    observed.inventory = [{"group": "g", "artifact": "a", "version": "2.0"}]
    observed.vulnerabilities = {"pkg:maven/g/a@2.0": []}
    observed.findings = {"dependencies": []}
    return plan, observed


def test_original_advisory_clears_when_fixed_removed_or_withdrawn(tmp_path):
    for condition in ["fixed", "removed", "withdrawn", "other_package", "new_advisory"]:
        plan, observed = advisory_case(tmp_path)
        if condition == "removed":
            observed.inventory = []
            observed.vulnerabilities = {}
        if condition == "withdrawn":
            observed.vulnerabilities["pkg:maven/g/a@2.0"] = [
                {"id": "CVE-original", "withdrawn": "2026-11-23"}
            ]
        if condition == "other_package":
            observed.vulnerabilities["pkg:maven/other/a@2.0"] = [{"id": "CVE-original"}]
            observed.findings["dependencies"] = ["CVE-original"]
        if condition == "new_advisory":
            observed.vulnerabilities["pkg:maven/g/a@2.0"] = [{"id": "CVE-new"}]
        assert check_objectives(plan, observed, [])[-1].status == "satisfied"


def test_advisory_follows_package_across_versions_and_modules(tmp_path):
    plan, observed = advisory_case(tmp_path)
    observed.vulnerabilities["pkg:maven/g/a@3.0"] = [{"id": "CVE-original"}]
    progress = check_objectives(plan, observed, [])[-1]
    assert progress.status == "advisory"
    assert "pkg:maven/g/a@3.0" in progress.reason
    assert "pkg:maven/g/a@1.0" not in progress.reason


def test_advisory_scan_outage_is_unverified_not_fixed(tmp_path):
    for status, fingerprint in [
        ("partial", "build"),
        ("unavailable", "build"),
        ("off", "build"),
        ("completed", "old"),
    ]:
        plan, observed = advisory_case(tmp_path)
        observed.analysis[0].status = status
        observed.analysis[0].fingerprint = fingerprint
        progress = check_objectives(plan, observed, [])[-1]
        assert progress.status == "advisory"
        assert "unverified" in progress.reason.lower()


def test_gradle_cannot_prove_dependency_or_advisory_absence(tmp_path):
    plan, observed, receipt = removed_dependency_case(tmp_path)
    observed.snapshot.build_system = BuildSystem.GRADLE
    assert check_objectives(plan, observed, [receipt])[-1].status != "satisfied"
    plan, observed = advisory_case(tmp_path)
    observed.snapshot.build_system = BuildSystem.GRADLE
    progress = check_objectives(plan, observed, [])[-1]
    assert progress.status == "advisory"
    assert "unverified" in progress.reason.lower()


def test_declared_but_unscanned_package_cannot_clear_original_advisory(tmp_path):
    from refinery_ai.models import Dependency

    for source in ["declaration", "owner", "inventory"]:
        plan, observed = advisory_case(tmp_path)
        observed.inventory = []
        observed.vulnerabilities = {}
        if source == "declaration":
            observed.snapshot.dependencies = [Dependency(group="g", artifact="a", scope="provided")]
        elif source == "owner":
            observed.owners = {"g:a": {"kind": "direct", "version": "2.0"}}
        else:
            observed.inventory = [{"group": "g", "artifact": "a", "version": "2.0"}]
        progress = check_objectives(plan, observed, [])[-1]
        assert progress.status == "advisory"
        assert "unverified" in progress.reason.lower()
