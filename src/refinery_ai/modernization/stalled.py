"""Keep verified but ineffective work out of future batches without hiding blockers."""

import hashlib
import json
from typing import Any

from refinery_ai.models import RecipeRecommendation
from refinery_ai.modernization.evidence import ProjectEvidence
from refinery_ai.modernization.models import ModernizationIntentPlan, ModernizationObjective
from refinery_ai.modernization.progress import (
    ModernizationProgress,
    ObjectiveProgress,
    StalledObjective,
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
    for identifier, stalled in list(progress.stalled_objectives.items()):
        objective = by_id.get(identifier)
        if (
            objective is None
            or definition(objective) != stalled.definition
            or statuses.get(identifier) == "satisfied"
        ):
            del progress.stalled_objectives[identifier]
            continue
        item = next(p for p in checked if p.objective_id == identifier)
        if item.status == "blocked":
            # A saved deferral cannot replace missing fresh analyzer evidence.
            continue
        dependents = [
            o.id
            for o in intent.objectives
            if identifier in o.depends_on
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


def record_stalled_batch(
    intent: ModernizationIntentPlan,
    progress: ModernizationProgress,
    steps: list[RecipeRecommendation],
) -> None:
    for objective in intent.objectives:
        attempted = [s for s in steps if s.objective_id == objective.id]
        if not attempted:
            continue

        def key(
            recipe: str,
            artifact: str | None,
            options: dict[str, str | int | bool],
            lock: dict[str, Any] | None,
            documentation: dict[str, Any] | None,
        ) -> str:
            return json.dumps([recipe, artifact, options, lock, documentation], sort_keys=True)

        expected = {
            key(t.recipe, t.artifact, t.options, t.recipe_lock, t.documentation)
            for t in objective.transformations
        }
        actual = {
            key(s.recipe, s.recipe_artifact, s.options, s.recipe_lock, s.documentation)
            for s in attempted
        }
        progress.stalled_objectives[objective.id] = StalledObjective(
            definition=definition(objective),
            complete_attempt=bool(expected) and expected <= actual,
            previous_run_id=progress.last_completed_child_run_id,
        )
    apply_stalled_objectives(intent, progress, progress.objectives)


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
    return {
        "title": title,
        "target": planned,
        "observed": observed,
        "next_action": (
            "Compare the planned target with the current dependency or source evidence and "
            "the previous migration attempt. Correct the plan or apply a manual fix, then "
            "regenerate the plan and rerun verification."
        ),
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
    for item in reported:
        row = {"id": item.objective_id, "status": item.status, "reason": item.reason}
        if item.objective_id in by_id and item.status in {"deferred", "blocked", "pending"}:
            row.update(objective_details(by_id[item.objective_id], evidence))
        stalled = progress.stalled_objectives.get(item.objective_id) if progress else None
        if stalled:
            row["next_action"] += " Retrying the unchanged plan will not retry this item."
            if stalled.previous_run_id:
                row["previous_run_id"] = stalled.previous_run_id
        result.append(row)
    return result
