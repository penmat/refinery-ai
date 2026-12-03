"""Keep verified but ineffective work out of future batches without hiding blockers."""

import hashlib
import json
from collections import Counter
from typing import Any

from refinery_ai.models import RecipeRecommendation
from refinery_ai.modernization.evidence import ProjectEvidence
from refinery_ai.modernization.models import ModernizationIntentPlan, ModernizationObjective
from refinery_ai.modernization.progress import (
    ModernizationProgress,
    ObjectiveProgress,
    StalledObjective,
    prerequisites,
)

DEFERRED_COMPLETION = (
    "Required objectives and final build/tests verified; optional work deferred to findings"
)


def definition(objective: ModernizationObjective) -> str:
    return hashlib.sha256(
        json.dumps(objective.model_dump(mode="json"), sort_keys=True).encode()
    ).hexdigest()


def apply_stalled_objectives(
    intent: ModernizationIntentPlan,
    progress: ModernizationProgress,
    checked: list[ObjectiveProgress],
) -> None:
    by_id = {o.id: o for o in intent.objectives}
    statuses = {p.objective_id: p.status for p in checked}
    ancestors = prerequisites(intent)
    for identifier, stalled in list(progress.stalled_objectives.items()):
        objective = by_id.get(identifier)
        if (
            objective is None
            or definition(objective) != stalled.definition
            or statuses.get(identifier) == "satisfied"
        ):
            del progress.stalled_objectives[identifier]
            progress.previous_batch = []

    # Follow-up plans namespace IDs, but an identical repair is still the same
    # verified attempt. Keep the new objective and its prerequisite relationships.
    previous = {
        repair_identity(by_id[identifier]): stalled
        for identifier, stalled in progress.stalled_objectives.items()
    }
    for objective in intent.objectives:
        if (
            objective.id not in progress.stalled_objectives
            and statuses.get(objective.id) != "satisfied"
        ):
            matching = previous.get(repair_identity(objective))
            if matching:
                progress.stalled_objectives[objective.id] = matching.model_copy(
                    update={"definition": definition(objective)}, deep=True
                )

    for identifier, stalled in progress.stalled_objectives.items():
        objective = by_id[identifier]
        item = next(p for p in checked if p.objective_id == identifier)
        if item.status in {"blocked", "advisory"}:
            # A saved deferral cannot replace missing fresh analyzer evidence.
            continue
        if not stalled.complete_attempt and not stalled.repeated_partial:
            continue
        dependents = [
            o.id
            for o in intent.objectives
            if identifier in ancestors[o.id]
            and o.disposition == "executable"
            and statuses.get(o.id) != "satisfied"
        ]
        if objective.required or objective.category == "compatibility":
            item.status = "blocked"
            item.reason = (
                "This required or compatibility objective is still unmet after a verified "
                "attempt; it cannot be skipped."
            )
        elif dependents:
            item.status = "blocked"
            item.reason = (
                "This objective is still needed by: "
                + ", ".join(dependents)
                + ". Dependent migrations cannot proceed until it is resolved."
            )
        elif not stalled.complete_attempt:
            item.status = "blocked"
            item.reason = (
                "The planner repeated only part of this objective's transformations. "
                "Completion of the whole objective is unverified."
            )
        else:
            item.status = "deferred"
            item.reason = (
                "The previous migration passed build/tests but did not satisfy this objective. "
                "Deferred because it is optional and no remaining migration depends on it."
            )


def repair_identity(objective: ModernizationObjective) -> str:
    """Match substantive work across follow-up IDs without relaxing targets."""
    target = (
        objective.target.model_dump(mode="json", exclude={"evidence_ids"})
        if objective.target
        else None
    )
    return json.dumps(
        {
            "category": objective.category,
            "target": target,
            "completion": objective.completion.model_dump(mode="json"),
            "transformations": [t.model_dump(mode="json") for t in objective.transformations],
            "advisories": sorted(objective.advisory_ids),
            "coordinates": sorted(objective.affected_coordinates),
        },
        sort_keys=True,
    )


def record_stalled_batch(
    intent: ModernizationIntentPlan,
    progress: ModernizationProgress,
    steps: list[RecipeRecommendation],
    *,
    repeated: bool = False,
) -> None:
    """Record each successful attempt before rechecking its actual outcome."""

    def key(
        recipe: str,
        artifact: str | None,
        options: dict[str, str | int | bool],
        lock: dict[str, Any] | None,
        documentation: dict[str, Any] | None,
    ) -> str:
        return json.dumps([recipe, artifact, options, lock, documentation], sort_keys=True)

    for objective in intent.objectives:
        attempted = [s for s in steps if s.objective_id == objective.id]
        if not attempted:
            continue
        old = progress.stalled_objectives.get(objective.id)
        if old and old.definition != definition(objective):
            old = None
        actual = list(old.attempted_steps) if old else []
        if not repeated or not old:
            actual.extend(
                key(s.recipe, s.recipe_artifact, s.options, s.recipe_lock, s.documentation)
                for s in attempted
            )
        expected = Counter(
            key(t.recipe, t.artifact, t.options, t.recipe_lock, t.documentation)
            for t in objective.transformations
        )
        progress.stalled_objectives[objective.id] = StalledObjective(
            definition=definition(objective),
            complete_attempt=bool(expected) and expected <= Counter(actual),
            previous_run_id=progress.last_completed_child_run_id,
            attempted_steps=actual,
            repeated_partial=repeated,
        )


def objective_details(
    objective: ModernizationObjective, evidence: ProjectEvidence | None
) -> dict[str, str]:
    target = objective.target
    planned = "Verified transformations and completion evidence"
    observed = "Not recorded"
    title = objective.rationale or objective.id
    if target:
        component = (
            f"{target.group}:{target.artifact}"
            if target.component == "dependency"
            else target.component.replace("_", " ")
        )
        title = f"{component} → {target.version}"
        planned = f"{component} {target.version} (module {target.module})"
        if evidence:
            if target.component == "dependency":
                versions = {
                    d["version"]
                    for d in evidence.inventory
                    if d["group"] == target.group
                    and d["artifact"] == target.artifact
                    and d.get("version")
                }
                owner = evidence.owners.get(f"{target.group}:{target.artifact}", {})
                if not versions and owner.get("kind") in {"bom", "parent"} and owner.get("version"):
                    versions.add(owner["version"])
                observed = (
                    ", ".join(sorted(versions)) if versions else "Resolved version unavailable"
                )
            else:
                versions = {
                    str(v[target.component])
                    for v in evidence.module_versions.values()
                    if v.get(target.component)
                }
                observed = ", ".join(sorted(versions)) if versions else "Version unavailable"
    next_action = (
        "Compare the planned target with the current dependency or source evidence and "
        "the previous migration attempt. Correct the plan or apply a manual fix, then "
        "regenerate the plan and rerun verification."
    )
    predicate = objective.completion
    if predicate.kind == "finding":
        analyzer = predicate.analyzer or "analyzer"
        identifiers = ", ".join(predicate.finding_ids)
        finding_target = f"{analyzer}: resolve {identifiers}"
        available = evidence is not None and any(
            a.analyzer == analyzer and a.status == "completed" for a in evidence.analysis
        )
        remaining = (
            sorted(set(predicate.finding_ids) & set(evidence.findings.get(analyzer, [])))
            if evidence
            else []
        )
        finding_observed = (
            f"{analyzer}: still reported: {', '.join(remaining)}"
            if remaining and available
            else f"{analyzer}: targeted findings absent"
            if available
            else f"{analyzer}: fresh complete evidence unavailable"
        )
        planned = f"{planned}; {finding_target}" if target else finding_target
        observed = f"{observed}; {finding_observed}" if target else finding_observed
        next_action = (
            f"Review {identifiers} in {analyzer} and inspect the previous migration attempt. "
            "Apply a supported recipe or manual fix for the remaining findings, then regenerate "
            "the plan and rerun the analyzer and build/tests."
        )
    return {
        "title": title,
        "target": planned,
        "observed": observed,
        "next_action": next_action,
    }


def blocking_message(
    intent: ModernizationIntentPlan, progress: ModernizationProgress, evidence: ProjectEvidence
) -> str:
    by_id = {o.id: o for o in intent.objectives}
    blocked = [
        p for p in progress.objectives if p.status not in {"satisfied", "advisory", "deferred"}
    ]
    details = [
        f"{objective_details(by_id[p.objective_id], evidence)['title']}: {p.reason}"
        for p in blocked
    ]
    return (
        "Automation stopped: no independent migrations remain. "
        + "; ".join(details)
        + " Open Findings for target details and next actions."
    )


def describe_objectives(
    intent: ModernizationIntentPlan | None,
    progress: ModernizationProgress | None,
    reported: list[ObjectiveProgress],
    evidence: ProjectEvidence | None,
) -> list[dict[str, str]]:
    by_id = {o.id: o for o in intent.objectives} if intent else {}
    result: list[dict[str, str]] = []
    shown: set[tuple[str, str]] = set()
    for item in reported:
        row = {"id": item.objective_id, "status": item.status, "reason": item.reason}
        if item.objective_id in by_id and item.status in {"deferred", "blocked", "pending"}:
            row.update(objective_details(by_id[item.objective_id], evidence))
        stalled = progress.stalled_objectives.get(item.objective_id) if progress else None
        if stalled and item.status in {"deferred", "blocked"}:
            identity = (repair_identity(by_id[item.objective_id]), item.status)
            if item.status == "deferred" and identity in shown:
                continue
            shown.add(identity)
            row["next_action"] += " Retrying the unchanged plan will not retry this item."
            if stalled.previous_run_id:
                row["previous_run_id"] = stalled.previous_run_id
        result.append(row)
    return result
