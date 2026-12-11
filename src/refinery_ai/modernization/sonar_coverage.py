"""Account for individual Sonar findings independently of rule-level progress."""

import json
from typing import Any

from refinery_ai.modernization.evidence import ProjectEvidence
from refinery_ai.modernization.models import EvidenceReference, ModernizationIntentPlan
from refinery_ai.modernization.progress import ObjectiveProgress
from refinery_ai.modernization.source_rules import source_objective_supported


def _read(
    references: list[EvidenceReference], *, historical: bool = False
) -> tuple[dict[str, dict[str, Any]], bool, bool]:
    findings: dict[str, dict[str, Any]] = {}
    selected = [
        ref
        for ref in references
        if ref.id == "sonarqube" or (historical and ref.id.endswith(":sonarqube"))
    ]
    valid = bool(selected)
    complete = bool(selected)
    for ref in selected:
        try:
            payload = json.loads(ref.detail)
            items = payload["findings"]
            if not isinstance(items, list) or payload.get("analyzer") != "sonarqube":
                raise ValueError("Missing Sonar finding detail")
            complete = (
                complete
                and payload.get("status") == "completed"
                and payload.get("completeness") == 1
            )
            for item in items:
                if (
                    not isinstance(item, dict)
                    or not all(
                        isinstance(item.get(key), str) and item[key]
                        for key in ("fingerprint", "rule", "message")
                    )
                    or item.get("analyzer") != "sonarqube"
                ):
                    valid = False
                    continue
                findings[item["fingerprint"]] = item
        except (ValueError, TypeError, KeyError, AttributeError):
            valid = False
            complete = False
    return findings, valid, complete and valid


def sonar_coverage(
    intent: ModernizationIntentPlan,
    evidence: ProjectEvidence | None,
    progress: list[ObjectiveProgress],
) -> list[dict[str, str]]:
    """Return one disposition per fingerprint, plus explicit gaps in scan coverage.

    Only a complete scan bound to the currently observed source proves absence.
    Saved executable recipes establish actionability, never individual resolution.
    """
    from refinery_ai.modernization.source_cleanup import MANAGED_RULES, finding_supported

    baseline, baseline_valid, baseline_complete = _read(intent.evidence, historical=True)
    current, current_valid, current_complete = _read(evidence.references if evidence else [])
    fresh = bool(
        evidence
        and evidence.source_fingerprint
        and current_complete
        and any(
            a.analyzer == "sonarqube"
            and a.status == "completed"
            and a.fingerprint == evidence.source_fingerprint
            for a in evidence.analysis
        )
    )
    by_objective = {p.objective_id: p for p in progress}
    supported = [
        objective
        for objective in intent.objectives
        if source_objective_supported(objective, intent.requested_jdk)
    ]

    # Fingerprints contain line numbers. A unique semantic match is still the
    # same finding after surrounding edits; duplicates cannot prove identity.
    def semantic_key(item: dict[str, Any]) -> tuple[str, str, str]:
        return (item["rule"], str(item.get("path") or ""), " ".join(item["message"].split()))

    old_groups: dict[tuple[str, str, str], list[str]] = {}
    new_groups: dict[tuple[str, str, str], list[str]] = {}
    for identity, item in baseline.items():
        old_groups.setdefault(semantic_key(item), []).append(identity)
    for identity, item in current.items():
        new_groups.setdefault(semantic_key(item), []).append(identity)
    moved: dict[str, str] = {}
    ambiguous: set[str] = set()
    for key, old_ids in old_groups.items():
        new_ids = new_groups.get(key, [])
        if not new_ids or all(identity in current for identity in old_ids):
            continue
        if len(old_ids) == len(new_ids) == 1 and key[1]:
            moved[old_ids[0]] = new_ids[0]
        else:
            ambiguous.update(old_ids)
            ambiguous.update(new_ids)
    rows: list[dict[str, str]] = []
    matched_current = set(moved.values())
    for fingerprint, historical_finding in (baseline | current).items():
        if fingerprint in matched_current:
            continue
        current_id = moved.get(fingerprint, fingerprint)
        finding = current.get(current_id, historical_finding)
        row = {
            key: str(finding.get(key) if finding.get(key) is not None else "")
            for key in ("fingerprint", "analyzer", "rule", "path", "line", "message", "severity")
        }
        row["fingerprint"] = fingerprint
        if fingerprint in moved:
            row["current_fingerprint"] = current_id
        matches = [o for o in supported if finding["rule"] in o.completion.finding_ids]
        if not fresh:
            status, reason = "needs_review", "Fresh complete source-bound Sonar scan is unavailable"
        elif fingerprint in ambiguous:
            status, reason = (
                "needs_review",
                "Duplicate moved findings cannot be individually reconciled",
            )
        elif current_id not in current:
            if (
                finding["rule"] in MANAGED_RULES
                and matches
                and not any(
                    o.id in by_objective and by_objective[o.id].status == "satisfied"
                    for o in matches
                )
            ):
                status, reason = (
                    "needs_review",
                    "Finding absent, but the saved source objective lacks verified completion",
                )
            else:
                status, reason = "fixed", "Absent from the complete current source-bound Sonar scan"
        elif (
            finding.get("category") == "risk"
            or str(finding.get("severity", "")).lower() in {"high", "critical", "blocker"}
            or any(
                token in str(finding.get("message", "")).lower()
                for token in ("hotspot", "manual review", "human review")
            )
        ):
            status, reason = (
                "needs_review",
                "Security or high-risk finding requires explicit human review",
            )
        elif finding["rule"] in MANAGED_RULES and not finding_supported(
            finding, evidence.snapshot.repository if evidence else None
        ):
            status, reason = "unsupported", "Finding is outside the supported source recipe scope"
        elif matches:
            pending = [
                o
                for o in matches
                if o.id not in by_objective or by_objective[o.id].status == "pending"
            ]
            if pending:
                status, reason = (
                    "actionable",
                    "Supported saved source objective: " + ", ".join(o.id for o in pending),
                )
            else:
                status, reason = (
                    "needs_review",
                    (
                        "Finding remains despite satisfied or blocked rule-level objective: "
                        + ", ".join(o.id for o in matches)
                    ),
                )
        else:
            status, reason = "unsupported", "No executable supported source recipe covers this rule"
        row.update(status=status, reason=reason)
        rows.append(row)
    gaps = []
    if not baseline_valid or not baseline_complete:
        gaps.append("Original or supplemental Sonar findings detail is missing or incomplete")
    if not current_valid or not fresh:
        gaps.append("Current complete source-bound Sonar findings detail is unavailable")
    if gaps:
        rows.append(
            dict(
                fingerprint="sonarqube:coverage",
                analyzer="sonarqube",
                rule="",
                path="",
                line="",
                message="Sonar analyzer coverage",
                severity="",
                status="needs_review",
                reason="; ".join(gaps),
            )
        )
    return rows
