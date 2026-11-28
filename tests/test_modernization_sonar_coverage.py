"""Every observed source finding must have an honest final disposition."""

import json
from pathlib import Path

import pytest

from refinery_ai.models import BuildSystem, DiscoverySnapshot
from refinery_ai.modernization.evidence import ProjectEvidence
from refinery_ai.modernization.models import (
    AnalysisAvailability,
    CompletionPredicate,
    EvidenceReference,
    ModernizationIntentPlan,
    ModernizationObjective,
    TransformationSpec,
)
from refinery_ai.modernization.progress import ObjectiveProgress


def finding(identity="one", **overrides):
    return dict(
        fingerprint=identity,
        analyzer="sonarqube",
        rule="java:S6126",
        category="maintainability",
        severity="medium",
        path="A.java",
        line=3,
        message="Use text blocks",
        **overrides,
    )


def reference(findings, status="completed", completeness=1, identity="sonarqube"):
    return EvidenceReference(
        id=identity,
        source="sonarqube",
        detail=json.dumps(
            dict(analyzer="sonarqube", status=status, completeness=completeness, findings=findings)
        ),
    )


def plan(refs=None, objectives=None):
    return ModernizationIntentPlan(
        repository=Path("/project"),
        source_revision="old",
        build_fingerprint="build",
        source_fingerprint="old",
        requested_jdk=21,
        evidence=refs or [],
        objectives=objectives or [],
    )


def current(findings, status="completed", fingerprint="current", completeness=1):
    return ProjectEvidence(
        snapshot=DiscoverySnapshot(repository=Path("/project"), build_system=BuildSystem.MAVEN),
        revision="new",
        build_fingerprint="build",
        source_fingerprint="current",
        references=[reference(findings, status, completeness)],
        analysis=[
            AnalysisAvailability(analyzer="sonarqube", status=status, fingerprint=fingerprint)
        ],
    )


def coverage(*args):
    from refinery_ai.modernization.sonar_coverage import sonar_coverage

    return sonar_coverage(*args)


def objective(**overrides):
    values = dict(
        id="source",
        category="source",
        rationale="Use text blocks",
        evidence_ids=[],
        completion=CompletionPredicate(
            kind="finding", analyzer="sonarqube", finding_ids=["java:S6126"]
        ),
        transformations=[
            TransformationSpec(
                recipe="org.openrewrite.java.migrate.lang.UseTextBlocks",
                artifact="org.openrewrite.recipe:rewrite-migrate-java:3.0.0",
                effects=["source"],
            )
        ],
    )
    values.update(overrides)
    return ModernizationObjective(**values)


def test_complete_scan_reports_removed_supported_and_unplanned_findings():
    baseline = [finding(), {**finding("gone"), "path": "Gone.java"}]
    observed = [finding(), {**finding("new"), "rule": "java:S999", "line": 12}]
    rows = coverage(plan([reference(baseline)], [objective()]), current(observed), [])
    by_id = {r["fingerprint"]: r for r in rows}
    assert {key: row["status"] for key, row in by_id.items()} == {
        "one": "actionable",
        "gone": "fixed",
        "new": "unsupported",
    }
    assert by_id["new"]["line"] == "12"
    assert all(r["reason"] for r in rows)


@pytest.mark.parametrize(
    "status,fingerprint,completeness",
    [
        ("partial", "current", 0.5),
        ("unavailable", "current", 0),
        ("completed", "stale", 1),
        ("completed", "current", 0.5),
    ],
)
def test_incomplete_or_stale_scan_never_clears_baseline(status, fingerprint, completeness):
    rows = coverage(
        plan([reference([finding()])]), current([], status, fingerprint, completeness), []
    )
    assert next(r for r in rows if r["fingerprint"] == "one")["status"] == "needs_review"


def test_rule_completion_does_not_fix_a_present_individual_finding():
    rows = coverage(
        plan([reference([finding()])], [objective()]),
        current([finding()]),
        [ObjectiveProgress(objective_id="source", status="satisfied")],
    )
    assert rows[0]["status"] == "needs_review"


@pytest.mark.parametrize(
    "changes",
    [
        dict(disposition="advisory"),
        dict(transformations=[]),
        dict(transformations=[TransformationSpec(recipe="made.up.Recipe", artifact="x:y:1")]),
    ],
)
def test_unexecutable_or_unsupported_objective_is_not_actionable(changes):
    rows = coverage(
        plan([reference([finding()])], [objective(**changes)]), current([finding()]), []
    )
    assert rows[0]["status"] == "unsupported"


def test_risk_finding_requires_human_review():
    risk = {**finding(), "category": "risk", "severity": "high"}
    rows = coverage(plan([reference([risk])], [objective()]), current([risk]), [])
    assert rows[0]["status"] == "needs_review"
    assert "human" in rows[0]["reason"].lower()


def test_supplement_baselines_and_current_locations_are_retained():
    refs = [
        reference([finding()]),
        reference([finding("later")], identity="supplement:1:sonarqube"),
    ]
    observed = [{**finding(), "line": 20}]
    rows = coverage(plan(refs), current(observed), [])
    assert {r["fingerprint"] for r in rows} == {"one", "later"}
    assert next(r for r in rows if r["fingerprint"] == "one")["line"] == "20"


@pytest.mark.parametrize(
    "refs",
    [
        [],
        [EvidenceReference(id="sonarqube", source="sonarqube", detail="oops")],
        [EvidenceReference(id="sonarqube", source="sonarqube", detail='{"status":"completed"}')],
    ],
)
def test_missing_baseline_detail_has_explicit_coverage_row(refs):
    rows = coverage(plan(refs), current([]), [])
    assert any(r["status"] == "needs_review" and r["rule"] == "" for r in rows)


def test_missing_current_evidence_retains_findings():
    rows = coverage(plan([reference([finding()])]), None, [])
    assert next(r for r in rows if r["fingerprint"] == "one")["status"] == "needs_review"


def test_shifted_finding_retains_original_identity_and_current_location():
    before = {**finding("old"), "line": 10}
    after = {**finding("new"), "line": 11}
    rows = coverage(plan([reference([before])], [objective()]), current([after]), [])
    assert len(rows) == 1
    assert rows[0]["fingerprint"] == "old"
    assert rows[0]["current_fingerprint"] == "new"
    assert rows[0]["line"] == "11"
    assert rows[0]["status"] == "actionable"


def test_ambiguous_shifted_duplicates_require_review_instead_of_fixed():
    before = [{**finding("old1"), "line": 10}, {**finding("old2"), "line": 20}]
    after = [{**finding("new"), "line": 11}]
    rows = coverage(plan([reference(before)], [objective()]), current(after), [])
    assert {r["fingerprint"] for r in rows} == {"old1", "old2", "new"}
    assert all(r["status"] == "needs_review" for r in rows)


def test_arbitrary_rule_claim_cannot_make_a_finding_actionable():
    unrelated = {**finding(), "rule": "java:S999"}
    claimed = objective(
        completion=CompletionPredicate(
            kind="finding", analyzer="sonarqube", finding_ids=["java:S999"]
        )
    )
    rows = coverage(plan([reference([unrelated])], [claimed]), current([unrelated]), [])
    assert rows[0]["status"] == "unsupported"


@pytest.mark.parametrize(
    "change",
    [
        "none",
        "unknown_rule",
        "wrong_recipe",
        "options",
        "lock",
        "docs",
        "effects",
        "jdk",
        "analyzer",
        "receipt",
        "advisory",
        "target",
        "extra_recipe",
    ],
)
def test_source_rule_support_requires_audited_rule_recipe_binding(change):
    from refinery_ai.modernization.source_rules import source_objective_supported

    obj = objective()
    java = 21
    if change == "unknown_rule":
        obj.completion.finding_ids.append("java:S999")
    elif change == "wrong_recipe":
        obj.transformations[0].recipe = "org.openrewrite.java.migrate.util.UseListOf"
    elif change == "options":
        obj.transformations[0].options = {"unexpected": True}
    elif change == "lock":
        obj.transformations[0].recipe_lock = {}
    elif change == "docs":
        obj.transformations[0].documentation = {}
    elif change == "effects":
        obj.transformations[0].effects = ["compatibility"]
    elif change == "jdk":
        java = 11
    elif change == "analyzer":
        obj.completion.analyzer = "dependencies"
    elif change == "receipt":
        obj.completion = CompletionPredicate(kind="receipt")
    elif change == "advisory":
        obj.disposition = "advisory"
    elif change == "target":
        from refinery_ai.modernization.models import TargetSelection

        obj.target = TargetSelection(component="java", version="21")
    elif change == "extra_recipe":
        obj.transformations.append(
            TransformationSpec(
                recipe="org.openrewrite.java.migrate.util.UseListOf",
                artifact="org.openrewrite.recipe:rewrite-migrate-java:3.0.0",
                effects=["source"],
            )
        )
    assert source_objective_supported(obj, java) is (change == "none")
