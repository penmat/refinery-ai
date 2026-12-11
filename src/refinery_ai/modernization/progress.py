"""Mutable objective progress, never part of the saved destination digest."""

import json
from pathlib import Path
from typing import Literal
from urllib.parse import unquote

from pydantic import Field

from refinery_ai.migrations.contract_verification import verification_satisfies
from refinery_ai.migrations.execution_state import StepReceipt
from refinery_ai.models import BuildSystem
from refinery_ai.modernization.evidence import ProjectEvidence
from refinery_ai.modernization.models import (
    Contract,
    ModernizationIntentPlan,
    ModernizationObjective,
)


class ObjectiveProgress(Contract):
    objective_id: str
    status: Literal["pending", "satisfied", "blocked", "advisory", "deferred"] = "pending"
    reason: str = ""
    evidence: list[str] = Field(default_factory=list)


class StalledObjective(Contract):
    definition: str
    complete_attempt: bool
    previous_run_id: str | None = None
    attempted_steps: list[str] = Field(default_factory=list)
    repeated_partial: bool = False


class ModernizationProgress(Contract):
    plan_id: str
    plan_digest: str
    expected_revision: str
    build_fingerprint: str
    source_fingerprint: str
    settings_digest: str
    cycles: int = 0
    pending_child: str | None = None
    previous_batch: list[str] = Field(default_factory=list)
    stalled_objectives: dict[str, StalledObjective] = Field(default_factory=dict)
    last_completed_child_run_id: str | None = None
    supplement_ids: list[str] = Field(default_factory=list)
    followup_attempts: list[str] = Field(default_factory=list)
    followup_pending: str | None = None
    followup_message: str = ""
    child_ids: list[str] = Field(default_factory=list)
    objectives: list[ObjectiveProgress] = Field(default_factory=list)


def check_objectives(
    intent: ModernizationIntentPlan,
    evidence: ProjectEvidence,
    receipts: list[StepReceipt],
    state_directory: Path = Path(".refinery"),
) -> list[ObjectiveProgress]:
    """Recheck versions/findings; only verified, parent-bound receipts prove source work."""
    from refinery_ai.modernization.resolver import java_major

    availability = {a.analyzer: a.status for a in evidence.analysis}
    result = []
    target_only = set()
    for objective in intent.objectives:
        status: Literal["pending", "satisfied", "blocked", "advisory", "deferred"] = "pending"
        reason = "Completion predicate is not satisfied"
        predicate = objective.completion
        if objective.disposition == "advisory":
            result.append(check_advisory(objective, evidence))
            continue
        target = objective.target
        target_ok = True
        if target:
            if target.component in {"java", "spring_boot"}:
                values = [v.get(target.component) for v in evidence.module_versions.values()]
                if target.component == "spring_boot":
                    values = [v for v in values if v is not None]
                target_ok = bool(values) and all(
                    str(java_major(v)) == target.version
                    if target.component == "java"
                    else v == target.version
                    for v in values
                )
            elif target.component == "dependency":
                values = [
                    d["version"]
                    for d in evidence.inventory
                    if d["group"] == target.group and d["artifact"] == target.artifact
                ]
                owner = evidence.owners.get(f"{target.group}:{target.artifact}", {})
                if not values and owner.get("kind") in {"bom", "parent"}:
                    values = [owner.get("version")]
                target_ok = bool(values) and all(v == target.version for v in values)
        if _verified_dependency_absence(intent, objective, evidence, receipts):
            result.append(
                ObjectiveProgress(
                    objective_id=objective.id,
                    status="satisfied",
                    reason="Dependency is absent from declarations and complete resolved graph; "
                    "the current migration revision passed build/tests",
                )
            )
            continue
        verified = [
            r
            for r in receipts
            if r.recipe.objective_id == objective.id
            and verification_satisfies(
                getattr(r.recipe, "migration_contract", None), r.verification
            )
            and r.execution.green
        ]

        def documentation_identity(
            receipt: StepReceipt, objective: ModernizationObjective = objective
        ) -> str:
            from refinery_ai.modernization.documentation_revalidation import documentation_matches

            actual = getattr(receipt.recipe, "documentation", None)
            for transformation in objective.transformations:
                if documentation_matches(
                    intent, objective.id, transformation.documentation, actual, state_directory
                ):
                    return json.dumps(transformation.documentation, sort_keys=True)
            return json.dumps(actual, sort_keys=True)

        identities = {
            (
                r.recipe.recipe,
                r.recipe.recipe_artifact,
                tuple(sorted(r.recipe.options.items())),
                json.dumps(r.recipe.recipe_lock, sort_keys=True),
                documentation_identity(r),
                contract.model_dump_json()
                if (contract := getattr(r.recipe, "migration_contract", None)) is not None
                else None,
            )
            for r in verified
        }
        expected = {
            (
                t.recipe,
                t.artifact,
                tuple(sorted(t.options.items())),
                json.dumps(t.recipe_lock, sort_keys=True),
                json.dumps(t.documentation, sort_keys=True),
                t.migration_contract.model_dump_json() if t.migration_contract else None,
            )
            for t in objective.transformations
        }
        if (
            predicate.kind == "version"
            and target_ok
            and (
                not any(
                    t.recipe_lock is not None
                    or t.documentation is not None
                    or t.migration_contract is not None
                    for t in objective.transformations
                )
                or expected <= identities
            )
        ):
            status, reason = "satisfied", "Exact target verified in discovered modules"
        elif predicate.kind == "finding":
            from refinery_ai.modernization.source_cleanup import (
                MANAGED_RULES,
                MODERNIZATION_RULES,
                fresh_findings,
                modernization_findings_supported,
            )

            managed_source = predicate.analyzer == "sonarqube" and MANAGED_RULES.intersection(
                predicate.finding_ids
            )
            sonar_findings = fresh_findings(evidence) if managed_source else None
            if availability.get(predicate.analyzer or "") != "completed" or (
                managed_source and sonar_findings is None
            ):
                status, reason = "blocked", "Fresh complete analyzer evidence is unavailable"
            else:
                findings = set(evidence.findings.get(predicate.analyzer or "", []))
                if sonar_findings is not None:
                    findings |= {str(f["rule"]) for f in sonar_findings.values()}
                if (
                    sonar_findings is not None
                    and set(predicate.finding_ids) & MODERNIZATION_RULES.keys()
                ):
                    matching = [
                        item
                        for item in sonar_findings.values()
                        if item["rule"] in predicate.finding_ids
                    ]
                    if not modernization_findings_supported(matching, evidence.snapshot.repository):
                        result.append(
                            ObjectiveProgress(
                                objective_id=objective.id,
                                status="blocked",
                                reason="Current Sonar findings fall outside the recipe scope",
                            )
                        )
                        continue
                    if not matching:
                        result.append(
                            ObjectiveProgress(
                                objective_id=objective.id,
                                status="satisfied",
                                reason="Current complete Sonar scan has no targeted findings",
                            )
                        )
                        continue
                scoped = (
                    check_advisory(objective, evidence)
                    if objective.category == "security"
                    and predicate.analyzer == "dependencies"
                    and objective.affected_coordinates
                    else None
                )
                if scoped is not None and scoped.reason.startswith("Unverified:"):
                    result.append(
                        ObjectiveProgress(
                            objective_id=objective.id, status="blocked", reason=scoped.reason
                        )
                    )
                    continue
                absent = (
                    scoped.status == "satisfied"
                    if scoped is not None
                    else not findings.intersection(predicate.finding_ids)
                )
                if (
                    absent
                    and target_ok
                    and (
                        (
                            objective.category != "source"
                            and not any(
                                t.migration_contract is not None for t in objective.transformations
                            )
                        )
                        or (bool(expected) and expected <= identities)
                    )
                ):
                    status, reason = "satisfied", "Target reached and targeted findings absent"
                elif (
                    target_ok
                    and target is not None
                    and not objective.required
                    and objective.category == "security"
                    and not objective.transformations
                    and objective.depends_on
                    and _complete_dependencies(evidence)
                    and scoped is not None
                ):
                    target_only.add(objective.id)
        elif (
            predicate.kind == "receipt"
            and expected
            and expected <= identities
            and predicate.no_change_proves_satisfied
            and (
                predicate.component != "spring_boot"
                or (
                    bool(predicate.modules)
                    and all(
                        evidence.module_versions.get(module, {}).get("spring_boot")
                        in {
                            predicate.version,
                            *(t.version for t in intent.targets if t.component == "spring_boot"),
                        }
                        for module in set(predicate.modules)
                        | {
                            name
                            for name, values in evidence.module_versions.items()
                            if values.get("spring_boot")
                        }
                    )
                )
            )
        ):
            status, reason = "satisfied", "Verified transformation receipts prove predicate"
        result.append(ObjectiveProgress(objective_id=objective.id, status=status, reason=reason))
    # A prerequisite-only repair has no recipe of its own to record as stalled.
    # Once its exact target and prerequisites are verified, retain the finding but
    # release optional leaves so full mode can plan a finite fresh repair.
    statuses = {p.objective_id: p.status for p in result}
    ancestors = prerequisites(intent)
    for item in result:
        if item.objective_id not in target_only:
            continue
        if any(statuses.get(parent) != "satisfied" for parent in ancestors[item.objective_id]):
            continue
        if any(
            item.objective_id in ancestors[o.id]
            and o.disposition == "executable"
            and statuses.get(o.id) != "satisfied"
            for o in intent.objectives
        ):
            continue
        item.status = "deferred"
        item.reason = (
            "The target and prerequisites are verified, but affected package findings remain. "
            "No independent transformation was planned; deferred for follow-up repair or review."
        )
    return result


def _complete_dependencies(evidence: ProjectEvidence) -> bool:
    # Gradle does not yet prove unresolved-edge or declaration coverage.
    return evidence.snapshot.build_system == BuildSystem.MAVEN and any(
        a.analyzer == "dependencies"
        and a.status == "completed"
        and a.fingerprint == evidence.build_fingerprint
        for a in evidence.analysis
    )


def _verified_dependency_absence(
    intent: ModernizationIntentPlan,
    objective: ModernizationObjective,
    evidence: ProjectEvidence,
    receipts: list[StepReceipt],
) -> bool:
    """Only retire optional upgrades after a verified migration removes their target."""
    target = objective.target
    if (
        objective.required
        or objective.category != "dependency"
        or objective.completion.kind != "version"
        or target is None
        or target.component != "dependency"
        or not objective.transformations
        or any(
            t.recipe
            not in {
                "org.openrewrite.maven.UpgradeDependencyVersion",
                "org.openrewrite.gradle.UpgradeDependencyVersion",
            }
            or t.recipe_lock is not None
            or t.documentation is not None
            or t.migration_contract is not None
            for t in objective.transformations
        )
        or not _complete_dependencies(evidence)
    ):
        return False
    key = (target.group, target.artifact)
    if (
        any((d.get("group"), d.get("artifact")) == key for d in evidence.inventory)
        or any((d.group, d.artifact) == key for d in evidence.snapshot.dependencies)
        or f"{target.group}:{target.artifact}" in evidence.owners
    ):
        return False
    baseline = next((r for r in intent.evidence if r.id == "dependencies"), None)
    try:
        analyzed = json.loads(baseline.detail) if baseline else {}
        originally_present = analyzed.get("status") == "completed" and any(
            (d.get("group"), d.get("artifact")) == key
            for d in analyzed.get("tool", {}).get("metadata", {}).get("resolvedDependencies", [])
        )
    except (ValueError, TypeError, AttributeError):
        return False
    objective_ids = {o.id for o in intent.objectives}
    return originally_present and any(
        r.checkpoint == evidence.revision
        and r.recipe.objective_id in objective_ids
        and r.execution.green
        and r.verification.green
        for r in receipts
    )


def _package(purl: str) -> str:
    # The dependency inspector emits versioned Maven purls, with escaped coordinates.
    package = unquote(purl.rsplit("@", 1)[0])
    # Maven relocates this artifact without necessarily changing its vulnerable version.
    if package == "pkg:maven/mysql/mysql-connector-java":
        return "pkg:maven/com.mysql/mysql-connector-j"
    return package


def check_advisory(
    objective: ModernizationObjective,
    evidence: ProjectEvidence,
) -> ObjectiveProgress:
    """Recheck advisory findings without requiring an executable repair recipe."""
    progress = ObjectiveProgress(
        objective_id=objective.id, status="advisory", reason=objective.rationale
    )
    if (
        objective.category != "security"
        or objective.completion.kind != "finding"
        or objective.completion.analyzer != "dependencies"
        or not objective.affected_coordinates
        or not objective.completion.finding_ids
    ):
        return progress
    if not _complete_dependencies(evidence):
        progress.reason = (
            "Unverified: fresh complete dependency analysis is unavailable. " + objective.rationale
        )
        return progress
    packages = {_package(p) for p in objective.affected_coordinates}
    scanned = {_package(p) for p in evidence.vulnerabilities}
    declared = (
        {f"pkg:maven/{d.group}/{d.artifact}" for d in evidence.snapshot.dependencies}
        | {"pkg:maven/" + coordinate.replace(":", "/", 1) for coordinate in evidence.owners}
        | {f"pkg:maven/{d['group']}/{d['artifact']}" for d in evidence.inventory}
    )
    declared = {_package(p) for p in declared}
    if packages.intersection(declared) - scanned:
        progress.reason = (
            "Unverified: affected dependencies remain declared or resolved but are not "
            "covered by the current vulnerability scan. " + objective.rationale
        )
        return progress
    ids = set(objective.completion.finding_ids)
    remaining = [
        f"{v['id']} in {purl}"
        for purl, vulnerabilities in sorted(evidence.vulnerabilities.items())
        if _package(purl) in packages
        for v in vulnerabilities
        if v.get("id") in ids and not v.get("withdrawn")
    ]
    if remaining:
        progress.reason = "Unresolved original advisories: " + "; ".join(sorted(set(remaining)))
    else:
        progress.status = "satisfied"
        progress.reason = (
            "Original advisories absent for the affected packages in fresh dependency analysis"
        )
    return progress


def current_limitations(
    intent: ModernizationIntentPlan,
    progress: list[ObjectiveProgress],
) -> list[str]:
    """Reconcile legacy resolver messages without rewriting the immutable destination."""
    by_id = {p.objective_id: p for p in progress}
    historical: set[str] = set()
    current: list[str] = []
    for objective in intent.objectives:
        checked = by_id.get(objective.id)
        if (
            objective.disposition != "advisory"
            or objective.category != "security"
            or checked is None
            or checked.reason == objective.rationale
        ):
            continue
        # Persisted plans predate structured limitation ownership. Match only the
        # exact resolver format tied to this objective, never arbitrary CVE text.
        for purl in objective.affected_coordinates:
            prefix = f"Address {', '.join(objective.advisory_ids)} in {purl}"
            if objective.rationale.startswith(prefix + ". "):
                historical.add(prefix + ": " + objective.rationale[len(prefix) + 2 :])
        if checked.status == "advisory":
            current.append(checked.reason)
    return [item for item in intent.limitations if item not in historical] + current


def prerequisites(intent: ModernizationIntentPlan) -> dict[str, set[str]]:
    """Include ancestors even when an intermediate target is already satisfied."""
    ancestors: dict[str, set[str]] = {}
    for objective in intent.objectives:
        ancestors[objective.id] = set(objective.depends_on)
        for parent in objective.depends_on:
            ancestors[objective.id].update(ancestors[parent])
    return ancestors
