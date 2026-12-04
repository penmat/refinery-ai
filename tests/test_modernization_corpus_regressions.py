"""Regressions observed in the December full-mode corpus run."""

import json
from pathlib import Path

import pytest
from test_modernization_followups import case
from test_modernization_models import intent
from test_modernization_resolver import evidence
from test_modernization_sonar_coverage import objective as source_objective
from test_modernization_supplements import repair_plan

from refinery_ai.config import Settings
from refinery_ai.inspectors.dependencies.osv import OsvClient
from refinery_ai.models import Dependency, MigrationRun, RunStatus
from refinery_ai.modernization.followup import select_repairs
from refinery_ai.modernization.models import (
    CompletionPredicate,
    ModernizationObjective,
    TargetSelection,
)
from refinery_ai.modernization.progress import check_objectives
from refinery_ai.modernization.resolver import DestinationChoices, resolve_intent
from refinery_ai.modernization.runner import ModernizationRunner
from refinery_ai.modernization.store import IntentPlanStore, intent_digest
from refinery_ai.modernization.versions import VersionCandidateProvider
from refinery_ai.recipes.catalog import RecipeCatalogSession
from refinery_ai.recipes.sources import RecipeSource


def core_catalog():
    rows = json.loads(
        (
            Path(__file__).parents[1] / "src/refinery_ai/modernization/data/core-recipes.json"
        ).read_text()
    )
    return RecipeCatalogSession(
        [
            RecipeSource.model_validate(
                {k: v for k, v in row.items() if k not in {"options_metadata", "descriptor_digest"}}
            )
            for row in rows
        ]
    )


@pytest.mark.parametrize(
    "override",
    [
        None,
        {"kind": "managed", "version": "8.0.31"},
        {
            "kind": "direct",
            "version": None,
            "managed_override": {"kind": "managed", "version": "8.0.31"},
        },
        {"kind": "direct", "version": None, "property": "mysql.version"},
        {"kind": "ambiguous", "version": None},
    ],
)
@pytest.mark.parametrize("relocated", [False, True])
def test_framework_fix_requires_unshadowed_dependency_ownership(
    tmp_path, monkeypatch, override, relocated
):
    observed = evidence(tmp_path)
    group, artifact = (
        ("com.mysql", "mysql-connector-j") if relocated else ("mysql", "mysql-connector-java")
    )
    observed.snapshot.spring_boot_version = "2.7.18"
    observed.module_versions["."]["spring_boot"] = "2.7.18"
    observed.snapshot.dependencies = [Dependency(group="mysql", artifact="mysql-connector-java")]
    observed.inventory = [dict(group=group, artifact=artifact, version="8.0.31", direct=True)]
    observed.vulnerabilities = {f"pkg:maven/{group}/{artifact}@8.0.31": [{"id": "CVE-mysql"}]}
    observed.owners = {
        "org.springframework.boot:spring-boot-starter-parent": {
            "kind": "parent",
            "version": "2.7.18",
        }
    }
    if override:
        observed.owners["mysql:mysql-connector-java"] = override
    monkeypatch.setattr(VersionCandidateProvider, "candidates", lambda *args: [])
    monkeypatch.setattr(
        VersionCandidateProvider,
        "managed_versions",
        lambda self, g, a, v, **kwargs: {(group, artifact): "8.0.31" if v == "2.7.18" else "9.7.0"},
    )
    monkeypatch.setattr(OsvClient, "query", lambda self, purls: {p: [] for p in purls})

    class Planner:
        def resolve(self, request):
            return DestinationChoices(spring_boot_version="3.5.16", rationale="Upgrade framework")

    plan = resolve_intent(
        tmp_path,
        17,
        "recommended",
        Settings(),
        planner=Planner(),
        evidence=observed,
        catalog=core_catalog(),
    )
    security = next(o for o in plan.objectives if o.category == "security")
    assert not plan.blocked_reasons
    assert security.disposition == ("advisory" if override else "executable")
    assert bool(security.depends_on) is (override is None)


def target_only_plan(root):
    plan, current = case(root)
    plan.plan_id = "targetonly"
    target = TargetSelection(component="spring_boot", version="3.5.16", evidence_ids=["discovery"])
    plan.targets.append(target)
    plan.objectives.extend(
        [
            ModernizationObjective(
                id="spring-boot",
                category="compatibility",
                required=True,
                rationale="Framework",
                evidence_ids=["discovery"],
                target=target,
                completion=CompletionPredicate(
                    kind="version", component="spring_boot", version="3.5.16"
                ),
            ),
            ModernizationObjective(
                id="security",
                category="security",
                rationale="BOM remediation",
                evidence_ids=["discovery"],
                target=target,
                depends_on=["spring-boot"],
                affected_coordinates=["pkg:maven/g/a@1.0"],
                advisory_ids=["CVE-test"],
                completion=CompletionPredicate(
                    kind="finding", analyzer="dependencies", finding_ids=["CVE-test"]
                ),
            ),
        ]
    )
    current.module_versions["."]["spring_boot"] = "3.5.16"
    IntentPlanStore(root).save(plan)
    return plan, current


def test_target_only_security_enters_followup_and_preserves_saved_plan(tmp_path, monkeypatch):
    plan, current = target_only_plan(tmp_path)
    original = intent_digest(plan)
    planned = []

    def resolve(original, observed, plan_id):
        planned.append(plan_id)
        return repair_plan(tmp_path).model_copy(update={"plan_id": plan_id})

    def migrate(child):
        current.inventory[0]["version"] = "2.0"
        current.vulnerabilities = {"pkg:maven/g/a@2.0": []}
        current.findings["dependencies"] = []
        return MigrationRun(run_id="a" * 32, plan_id=child, status=RunStatus.COMPLETED)

    runner = ModernizationRunner(
        tmp_path, Settings(), collect=lambda: current, migrate=migrate, verify_final=lambda: True
    )
    monkeypatch.setattr(runner, "resolve_followup", resolve)
    result = runner.run(plan.plan_id, apply=True)
    assert result.status == "completed"
    assert len(planned) == 1
    assert result.cycles == 1
    assert intent_digest(IntentPlanStore(tmp_path).load(plan.plan_id)) == original


@pytest.mark.parametrize(
    "blocker", ["required", "prerequisite", "framework", "partial", "stale", "unscanned"]
)
def test_target_only_security_is_not_deferred_without_safe_completion(tmp_path, blocker):
    plan, current = target_only_plan(tmp_path)
    if blocker == "required":
        plan.objectives[-1].required = True
    elif blocker == "prerequisite":
        plan.objectives.append(source_objective(depends_on=["security"]))
    elif blocker == "framework":
        current.module_versions["."]["spring_boot"] = "2.7.18"
    elif blocker == "partial":
        current.analysis[0].status = "partial"
    elif blocker == "unscanned":
        current.vulnerabilities = {}
    else:
        current.analysis[0].fingerprint = "old"
    checked = check_objectives(plan, current, [])
    assert next(p for p in checked if p.objective_id == "security").status not in {
        "satisfied",
        "deferred",
    }


def test_target_only_security_keeps_unresolved_package_visible(tmp_path):
    plan, current = target_only_plan(tmp_path)
    checked = check_objectives(plan, current, [])
    security = next(p for p in checked if p.objective_id == "security")
    assert security.status == "deferred"
    assert current.vulnerabilities["pkg:maven/g/a@1.0"] == [{"id": "CVE-test"}]


def test_target_only_security_uses_package_scoped_fresh_evidence(tmp_path):
    plan, current = target_only_plan(tmp_path)
    current.vulnerabilities = {
        "pkg:maven/g/a@1.0": [],
        "pkg:maven/other/lib@1.0": [{"id": "CVE-test"}],
    }
    checked = check_objectives(plan, current, [])
    assert next(p for p in checked if p.objective_id == "security").status == "satisfied"


def test_followup_source_cleanup_is_optional_without_mutating_candidate(tmp_path):
    source = source_objective(required=True)
    plan = intent(tmp_path, mode="full", objectives=[source], targets=[])
    selected = select_repairs(plan)
    assert selected.objectives[0].required is False
    assert plan.objectives[0].required is True


def test_followup_preserves_required_source_prerequisite(tmp_path):
    prerequisite = source_objective(required=True)
    dependent = source_objective(id="dependent", required=True, depends_on=["source"])
    plan = intent(tmp_path, mode="full", objectives=[prerequisite, dependent], targets=[])
    selected = select_repairs(plan)
    assert selected.objectives[0].required is True
    assert selected.objectives[1].required is False


def test_followup_repairs_legacy_mysql_pin_after_maven_relocates_resolved_coordinate(
    tmp_path, monkeypatch
):
    from refinery_ai.modernization.versions import VersionCandidate

    observed = evidence(tmp_path)
    observed.snapshot.spring_boot_version = "3.5.16"
    observed.snapshot.dependencies = [Dependency(group="mysql", artifact="mysql-connector-java")]
    observed.owners = {"mysql:mysql-connector-java": {"kind": "managed", "version": "8.0.31"}}
    observed.inventory = [
        dict(group="com.mysql", artifact="mysql-connector-j", version="8.0.31", direct=True)
    ]
    observed.vulnerabilities = {
        "pkg:maven/com.mysql/mysql-connector-j@8.0.31": [{"id": "CVE-mysql"}]
    }
    monkeypatch.setattr(
        VersionCandidateProvider,
        "candidates",
        lambda self, g, a: (
            [VersionCandidate(version="8.4.1", source="metadata", retrieved_at="today")]
            if (g, a) == ("com.mysql", "mysql-connector-j")
            else []
        ),
    )
    monkeypatch.setattr(OsvClient, "query", lambda self, purls: {p: [] for p in purls})

    class Planner:
        def resolve(self, request):
            return DestinationChoices(rationale="Repair remaining findings")

    plan = resolve_intent(
        tmp_path,
        17,
        "full",
        Settings(),
        planner=Planner(),
        evidence=observed,
        catalog=core_catalog(),
        followup=True,
    )
    repair = next(o for o in plan.objectives if o.category == "security")
    assert repair.disposition == "executable"
    assert repair.target.group == "com.mysql"
    assert repair.target.version == "8.4.1"
    assert repair.transformations[0].recipe == "refinery.RelocateMySql"


def test_mysql_relocation_does_not_hide_remaining_original_advisory(tmp_path):
    plan, current = target_only_plan(tmp_path)
    plan.objectives[-1].affected_coordinates = ["pkg:maven/mysql/mysql-connector-java@8.0.31"]
    current.inventory = [dict(group="com.mysql", artifact="mysql-connector-j", version="8.0.31")]
    current.vulnerabilities = {"pkg:maven/com.mysql/mysql-connector-j@8.0.31": [{"id": "CVE-test"}]}
    checked = check_objectives(plan, current, [])
    assert next(p for p in checked if p.objective_id == "security").status == "deferred"
