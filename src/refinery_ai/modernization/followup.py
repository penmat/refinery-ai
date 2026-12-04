"""Finite repair planning based on complete fresh findings, not changing destinations."""

import hashlib
import json

from refinery_ai.modernization.evidence import ProjectEvidence
from refinery_ai.modernization.models import ModernizationIntentPlan
from refinery_ai.modernization.source_rules import source_objective_supported

MAX_FOLLOWUPS = 3


def findings_fingerprint(evidence: ProjectEvidence) -> str | None:
    scans = {a.analyzer: a for a in evidence.analysis}
    dependencies = scans.get("dependencies")
    if (
        not dependencies
        or dependencies.status != "completed"
        or dependencies.fingerprint != evidence.build_fingerprint
    ):
        return None
    sonar = scans.get("sonarqube")
    if not sonar or sonar.status != "completed" or sonar.fingerprint != evidence.source_fingerprint:
        return None
    security = sorted(
        (p, v["id"])
        for p, values in evidence.vulnerabilities.items()
        for v in values
        if not v.get("withdrawn")
    )
    source = []
    source_report_seen = False
    for ref in evidence.references:
        if ref.id == "sonarqube":
            try:
                report = json.loads(ref.detail)
                if (
                    report.get("analyzer") != "sonarqube"
                    or report.get("status") != "completed"
                    or report.get("completeness") != 1
                    or not isinstance(report.get("findings"), list)
                ):
                    return None
                source = sorted(f["fingerprint"] for f in report["findings"])
                source_report_seen = True
            except (ValueError, TypeError, KeyError, AttributeError):
                return None
    if not source_report_seen or (not security and not source):
        return None
    return hashlib.sha256(json.dumps([security, source], sort_keys=True).encode()).hexdigest()


def select_repairs(plan: ModernizationIntentPlan) -> ModernizationIntentPlan:
    """Keep only grounded new repairs; Java/framework work is already complete."""
    if plan.blocked_reasons:
        raise ValueError("Follow-up blocked: " + "; ".join(plan.blocked_reasons))
    candidate = plan.model_copy(deep=True)
    selected = [
        o
        for o in candidate.objectives
        if o.category in {"security", "source"}
        and o.disposition == "executable"
        and o.transformations
        and (o.category == "security" or source_objective_supported(o, plan.requested_jdk))
    ]
    by_id = {o.id: o for o in candidate.objectives}
    selected_ids = {o.id for o in selected}
    prerequisites = {parent for o in selected for parent in o.depends_on}
    for objective in selected:
        # Source repairs are opportunistic, unless another selected repair needs them.
        # Normalize only this copy; persisted destinations and receipts remain immutable.
        if objective.category == "source" and objective.id not in prerequisites:
            objective.required = False
        if any(
            parent not in selected_ids and by_id[parent].category != "compatibility"
            for parent in objective.depends_on
        ):
            raise ValueError("Follow-up repair has an unresolved prerequisite")
        objective.depends_on = [p for p in objective.depends_on if p in selected_ids]
    candidate.objectives = selected
    candidate.targets = [t for t in candidate.targets if any(o.target == t for o in selected)]
    candidate.limitations = []  # Current scans account for unfixed findings separately.
    return ModernizationIntentPlan.model_validate(candidate.model_dump())
