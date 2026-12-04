"""Bind explicit runtime obligations after required compatibility prerequisites."""

from refinery_ai.config import Settings
from refinery_ai.migration_contracts import MigrationCheck
from refinery_ai.modernization.models import ModernizationIntentPlan
from refinery_ai.verification_manifest import bind_verification_checks, load_verification_manifest


def bind_intent_verification(
    plan: ModernizationIntentPlan, settings: Settings, *, followup: bool = False
) -> None:
    # Follow-ups inherit the root's immutable definitions through the runner. Never
    # repin a live manifest after candidate execution has started.
    if followup or settings.migration_verification_manifest is None:
        return
    checks = load_verification_manifest(settings.migration_verification_manifest, plan.repository)
    if not checks:
        return
    anchor = next(
        (o for o in plan.objectives if o.id == "spring-boot" and o.transformations),
        next((o for o in plan.objectives if o.id == "java" and o.transformations), None),
    )
    if anchor is None:
        plan.blocked_reasons.append(
            "Independent checks require an executable compatibility migration; "
            "this plan contains no compatibility step to verify"
        )
        return
    active = False
    for objective in plan.objectives:
        if objective is anchor:
            active = True
            step = objective.transformations[-1]
            step.migration_contract = bind_verification_checks(step.migration_contract, checks)
        elif active and objective.transformations:
            if anchor.id not in objective.depends_on:
                objective.depends_on.append(anchor.id)
            for step in objective.transformations:
                step.migration_contract = bind_verification_checks(step.migration_contract, checks)


def _root_checks(root: ModernizationIntentPlan) -> dict[str, MigrationCheck]:
    checks: dict[str, MigrationCheck] = {}
    for objective in root.objectives:
        for step in objective.transformations:
            for check in step.migration_contract.checks if step.migration_contract else []:
                if check.id in checks and checks[check.id] != check:
                    raise ValueError("Conflicting frozen root verification checks")
                checks[check.id] = check
    return checks


def bind_followup_verification(
    plan: ModernizationIntentPlan, root: ModernizationIntentPlan
) -> None:
    """Carry frozen root checks to every follow-up transformation without repinning."""
    checks = _root_checks(root)
    for objective in plan.objectives:
        for step in objective.transformations:
            step.migration_contract = bind_verification_checks(
                step.migration_contract, [check.model_copy(deep=True) for check in checks.values()]
            )
    validate_followup_verification(plan, root)


def validate_followup_verification(
    plan: ModernizationIntentPlan, root: ModernizationIntentPlan
) -> None:
    """Validate persisted supplements against the authoritative root checks."""
    expected = _root_checks(root)
    for objective in plan.objectives:
        for step in objective.transformations:
            actual = (
                {check.id: check for check in step.migration_contract.checks}
                if step.migration_contract
                else {}
            )
            if actual != expected:
                raise ValueError("Follow-up verification checks differ from the frozen root plan")
