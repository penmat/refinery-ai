"""Bounded mode workflow with a durable journal at each child migration boundary."""

from __future__ import annotations

import re
import time
from collections.abc import Callable
from typing import Any, TypedDict
from uuid import uuid4

from langgraph.graph import END, START, StateGraph

from refinery_ai.inspectors.sonarqube.session import sonarqube_run_session
from refinery_ai.models import RecipePlan, RunStatus
from refinery_ai.modernization.batching import plan_batch
from refinery_ai.modernization.evidence import ProjectEvidence
from refinery_ai.modernization.followup import MAX_FOLLOWUPS
from refinery_ai.modernization.models import ModernizationIntentPlan
from refinery_ai.modernization.progress import (
    ModernizationProgress,
    check_advisory,
    check_objectives,
    current_limitations,
)
from refinery_ai.modernization.runner import (
    ModernizationRequest,
    ModernizationRunner,
    ModernizationRunResult,
    ModernizationRunStore,
)
from refinery_ai.modernization.stalled import (
    DEFERRED_COMPLETION,
    apply_stalled_objectives,
    blocking_message,
    describe_objectives,
    record_stalled_batch,
)
from refinery_ai.modernization.transformations import execution_identity
from refinery_ai.monitor.findings import save_run_findings
from refinery_ai.monitor.migration_details import describe_migrations
from refinery_ai.monitor.models import AnalysisSummary
from refinery_ai.monitor.recording import (
    InvocationContext,
    ProfileReporter,
    capture_usage,
    modernization_monitor_id,
    parent_invocation,
)
from refinery_ai.monitor.topology import graph_topology, save_topology
from refinery_ai.planning_artifacts import MigrationPlanStore
from refinery_ai.progress import capture_progress, report_progress


class ModeGraphState(TypedDict, total=False):
    child: str
    child_run_id: str | None
    evidence: ProjectEvidence
    route: str
    result: ModernizationRunResult
    verification_failed: bool


def run_modernization_graph(
    runner: ModernizationRunner,
    intent: ModernizationIntentPlan | None,
    progress: ModernizationProgress | None,
    store: ModernizationRunStore,
    max_cycles: int,
    *,
    request: ModernizationRequest | None = None,
) -> ModernizationRunResult:
    from refinery_ai.modernization.runner import ModernizationRunResult

    if intent is None and request is None:
        raise ValueError("A saved destination or new request is required")
    root_intent = intent
    if intent is not None and progress is not None:
        intent = runner.execution_intent(intent, progress)
    label = (
        f"{intent.mode.value} · Java {intent.requested_jdk}"
        if intent
        else f"{request.mode.value} · Java {request.target_java}"
        if request
        else ""
    )
    reporter = ProfileReporter(
        store.state_root,
        modernization_monitor_id(store.plan_id),
        label,
        kind="modernization",
    )
    fresh_limitations: list[str] = []
    latest_evidence: ProjectEvidence | None = None

    def record_coverage(evidence: ProjectEvidence) -> None:
        nonlocal latest_evidence
        latest_evidence = evidence
        fresh_limitations[:] = list(evidence.limitations)
        for purl, findings in evidence.vulnerabilities.items():
            for finding in findings:
                if not finding.get("withdrawn"):
                    fresh_limitations.append(
                        f"Unresolved advisory {finding['id']} in {purl}; regenerate a plan "
                        f"to address newly detected findings"
                    )

    def finish(message: str, status: str = "needs_review") -> ModernizationRunResult:
        reported = list(progress.objectives) if progress else []
        if intent is not None and latest_evidence is not None:
            # Pending-child failure paths can bypass check_objectives after a fresh
            # scan. Never report an advisory as fixed using only persisted progress.
            advisory = {
                o.id: check_advisory(o, latest_evidence)
                for o in intent.objectives
                if o.disposition == "advisory"
            }
            reported = [advisory.get(p.objective_id, p) for p in reported]
        from refinery_ai.modernization.sonar_coverage import sonar_coverage

        findings = (
            sonar_coverage(intent, latest_evidence, reported)
            if intent and intent.mode == "full"
            else []
        )
        if status == "completed" and any(p.status == "deferred" for p in reported):
            status = "needs_review"
            message = DEFERRED_COMPLETION
        if status == "completed" and intent is not None and intent.mode == "full":
            unresolved = any(f["status"] != "fixed" for f in findings) or bool(fresh_limitations)
            if unresolved:
                status = "needs_review"
                message = "Executable objectives verified; remaining findings require review"
        return ModernizationRunResult(
            plan_id=store.plan_id,
            status=status,
            cycles=progress.cycles if progress else 0,
            message=message,
            limitations=list(
                dict.fromkeys(
                    [
                        *(current_limitations(intent, reported) if intent else []),
                        *fresh_limitations,
                        *(
                            [progress.followup_message]
                            if progress and progress.followup_message
                            else []
                        ),
                    ]
                )
            ),
            objectives=describe_objectives(intent, progress, reported, latest_evidence),
            followup_plans=progress.supplement_ids if progress else [],
            findings=findings,
        )

    def analyze(state: ModeGraphState) -> ModeGraphState:
        if intent is None:
            assert request is not None
            evidence = runner.collect_initial(request)
            return {"evidence": evidence, "route": "plan"}
        assert progress is not None
        evidence = runner.collect(intent)
        record_coverage(evidence)
        expected = (
            progress.expected_revision,
            progress.build_fingerprint,
            progress.source_fingerprint,
        )
        observed = (evidence.revision, evidence.build_fingerprint, evidence.source_fingerprint)
        if expected != observed:
            if runner.may_reconcile_publication(progress, evidence):
                # Child recovery validates the entire receipt/ref chain and clean checkout.
                assert progress.pending_child is not None
                return {"child": progress.pending_child, "route": "migrate", "evidence": evidence}
            if not runner.accept_owned_publication(progress, evidence):
                raise ValueError("Repository inputs changed outside this run; regenerate plan")
            progress.expected_revision, progress.build_fingerprint, progress.source_fingerprint = (
                observed
            )
        if progress.pending_child is not None:
            # The child owns recovery, verified receipts and publication reconciliation.
            return {"child": progress.pending_child, "route": "migrate", "evidence": evidence}
        progress.objectives = check_objectives(
            intent, evidence, runner.receipts(progress), runner.settings.state_directory
        )
        apply_stalled_objectives(intent, progress, progress.objectives)
        store.save(progress)
        if all(p.status in {"satisfied", "advisory", "deferred"} for p in progress.objectives):
            if runner.needs_followup(intent, evidence, progress):
                if progress.cycles >= max_cycles:
                    return {
                        "result": finish("Maximum modernization cycle count reached"),
                        "evidence": evidence,
                    }
                return {"evidence": evidence, "route": "plan"}
            return {"evidence": evidence, "route": "verify"}
        if progress.cycles >= max_cycles:
            return {
                "result": finish("Maximum modernization cycle count reached"),
                "evidence": evidence,
            }
        return {"evidence": evidence, "route": "plan"}

    def verify(state: ModeGraphState) -> ModeGraphState:
        assert intent is not None and progress is not None
        evidence = state["evidence"]
        observed = (evidence.revision, evidence.build_fingerprint, evidence.source_fingerprint)
        report_progress("Verifying final build and tests")
        verified, test_coverage = runner.verify_final(intent)
        if not verified:
            return {
                "result": finish("Final build/tests did not pass"),
                "evidence": evidence,
                "verification_failed": True,
            }
        report_progress("Rechecking project after the final build and tests")
        final = runner.collect(intent)
        record_coverage(final)
        if (final.revision, final.build_fingerprint, final.source_fingerprint) != observed:
            raise ValueError("Inputs changed during final verification; regenerate plan")
        if final.assessment_score is not None:
            final.assessment_score = final.assessment_score.model_copy(
                update={"test_coverage": test_coverage}
            )
        progress.objectives = check_objectives(
            intent, final, runner.receipts(progress), runner.settings.state_directory
        )
        apply_stalled_objectives(intent, progress, progress.objectives)
        store.save(progress)
        if not all(p.status in {"satisfied", "advisory", "deferred"} for p in progress.objectives):
            return {
                "result": finish("Final objective verification is incomplete"),
                "evidence": final,
            }
        if runner.needs_followup(intent, final, progress):
            if progress.cycles >= max_cycles:
                return {
                    "result": finish("Maximum modernization cycle count reached"),
                    "evidence": final,
                }
            return {"evidence": final, "route": "plan"}
        return {
            "result": finish(
                "All executable objectives and final build/tests verified", "completed"
            ),
            "evidence": final,
        }

    def plan(state: ModeGraphState) -> ModeGraphState:
        nonlocal intent, progress, root_intent
        if intent is None:
            assert request is not None
            intent = runner.resolve_initial(request, state["evidence"], store.plan_id)
            if intent.plan_id != store.plan_id or intent.repository.resolve() != runner.repository:
                raise ValueError("Resolved destination differs from the monitored request")
            if intent.blocked_reasons:
                return {
                    "result": finish("Destination blocked: " + "; ".join(intent.blocked_reasons))
                }
            root_intent = intent
            progress = runner.prepare_execution(intent, store)
            return {"route": "analyze"}
        assert progress is not None
        if all(
            p.status in {"satisfied", "advisory", "deferred"} for p in progress.objectives
        ) and runner.needs_followup(intent, state["evidence"], progress):
            assert root_intent is not None
            report_progress("Planning follow-up repairs for remaining findings")
            intent = runner.extend_execution(root_intent, state["evidence"], progress, store)
            return {"route": "analyze"}
        report = plan_batch(
            intent, progress, state["evidence"], runner.settings, runner.receipts(progress)
        )
        assert isinstance(report.plan, RecipePlan)
        if not report.plan.recommendations:
            for stalled in progress.stalled_objectives.values():
                if not stalled.complete_attempt:
                    stalled.repeated_partial = True
            apply_stalled_objectives(intent, progress, progress.objectives)
            store.save(progress)
            return {"result": finish(blocking_message(intent, progress, state["evidence"]))}
        identity = [execution_identity(s) for s in report.plan.recommendations]
        if identity == progress.previous_batch:
            record_stalled_batch(intent, progress, report.plan.recommendations, repeated=True)
            store.save(progress)
            report_progress(
                "Repeated migrations were set aside; continuing independent work. "
                "Open Findings after the run for unresolved objectives."
            )
            return {"route": "analyze"}
        progress.child_ids.append(report.run_id)
        progress.cycles += 1
        progress.pending_child = report.run_id
        progress.previous_batch = identity
        store.save(progress)
        return {"child": report.run_id, "route": "migrate"}

    def migrate(state: ModeGraphState) -> ModeGraphState:
        assert intent is not None and progress is not None
        runner.validate_pending_child(progress, state["child"], intent)
        result = runner.migrate(state["child"])
        if result.status != RunStatus.COMPLETED:
            message = "Migration failed or requires review"
            failed = next(
                (step for step in reversed(result.steps) if step.status != RunStatus.COMPLETED),
                None,
            )
            if failed is not None:
                message += f": {failed.step_id}: {failed.message}"
                check = failed.verification or failed.execution
                if check is not None and not check.green:
                    output = re.sub(
                        r"\x1b\[[0-?]*[ -/]*[@-~]", "", check.stdout + "\n" + check.stderr
                    )
                    errors = [
                        line.strip()
                        for line in output.splitlines()
                        if line.strip().startswith("[ERROR]")
                    ]
                    if errors:
                        message += "; " + " | ".join(errors[:3])[:1200]
            return {
                "result": finish(message),
                "child_run_id": result.run_id,
            }
        evidence = runner.collect(intent)
        record_coverage(evidence)
        if result.published_revision:
            if (
                result.published_revision != evidence.revision
                or not runner.accept_owned_publication(progress, evidence)
            ):
                raise ValueError("Unexpected inputs after migration; regenerate plan")
            progress.expected_revision = evidence.revision
            progress.build_fingerprint = evidence.build_fingerprint
            progress.source_fingerprint = evidence.source_fingerprint
        progress.pending_child = None
        progress.last_completed_child_run_id = result.run_id
        completed = MigrationPlanStore(runner.repository, runner.settings.state_directory).load(
            state["child"]
        )
        record_stalled_batch(intent, progress, completed.steps)
        store.save(progress)
        return {"child_run_id": result.run_id}

    def observed(
        name: str, operation: Callable[[ModeGraphState], ModeGraphState]
    ) -> Callable[[ModeGraphState], ModeGraphState]:
        def invoke(state: ModeGraphState) -> ModeGraphState:
            execution_id = uuid4().hex
            started = time.monotonic()
            reporter.emit(name, "started", execution_id)
            try:
                with (
                    parent_invocation(InvocationContext(reporter.run_id, execution_id)),
                    capture_progress(
                        lambda message: reporter.emit(
                            name, "progress", execution_id, progress_message=message
                        )
                    ),
                    capture_usage(
                        lambda inputs, outputs, model, cost: reporter.emit(
                            name,
                            "usage",
                            execution_id,
                            input_tokens=inputs,
                            output_tokens=outputs,
                            model=model,
                            estimated_cost_usd=cost,
                        )
                    ),
                ):
                    update = operation(state)
                migrations = None
                if name == "plan" and update.get("child"):
                    from refinery_ai.planning_artifacts import MigrationPlanStore

                    batch = MigrationPlanStore(
                        runner.repository, runner.settings.state_directory
                    ).load(update["child"])
                    migrations = describe_migrations(batch.steps)
                evidence = update.get("evidence")
                analysis = (
                    AnalysisSummary.from_snapshot(
                        evidence.snapshot,
                        assessment_score=evidence.assessment_score,
                        module_versions=evidence.module_versions,
                    )
                    if evidence is not None
                    else None
                )
                if "result" in update:
                    save_run_findings(
                        store.state_root, reporter.run_id, reporter.generation, update["result"]
                    )
                reporter.emit(
                    name,
                    "failed" if update.get("verification_failed") else "completed",
                    execution_id,
                    outcome=update["result"].status if "result" in update else None,
                    failure_reason=(
                        update["result"].message
                        if "result" in update and update["result"].status != "completed"
                        else None
                    ),
                    child_run_id=update.get("child_run_id") if name == "migrate" else None,
                    migrations=migrations,
                    analysis=analysis,
                    duration_seconds=time.monotonic() - started,
                )
                return update
            except BaseException as error:
                reporter.emit(
                    name,
                    "cancelled" if isinstance(error, (KeyboardInterrupt, SystemExit)) else "failed",
                    execution_id,
                    failure_reason=str(error),
                    duration_seconds=time.monotonic() - started,
                )
                raise

        return invoke

    graph = build_modernization_graph(
        observed("analyze", analyze),
        observed("plan", plan),
        observed("migrate", migrate),
        observed("verify", verify),
    )
    try:
        save_topology(store.state_root, reporter.run_id, graph_topology(graph, "modernization"))
        pending = {e.execution_id: e for e in reporter.history if e.lifecycle == "started"}
        for event in reporter.history:
            if event.lifecycle not in ("started", "usage", "progress"):
                pending.pop(event.execution_id, None)
        for event in pending.values():
            reporter.emit(
                event.phase, "interrupted", event.execution_id, generation=event.generation
            )
        graph_completed = False
        try:
            with sonarqube_run_session():
                # A final check can send us back to planning for each supported follow-up.
                result = graph.invoke(
                    {}, config={"recursion_limit": max_cycles * 4 + 11 + MAX_FOLLOWUPS}
                )
                graph_completed = True
        except BaseException as error:
            if graph_completed:
                # Teardown happens outside node observers, but must not look successful.
                reporter.emit(
                    "run",
                    "cancelled" if isinstance(error, (KeyboardInterrupt, SystemExit)) else "failed",
                    uuid4().hex,
                )
            raise
        outcome = ModernizationRunResult.model_validate(result["result"])
        reporter.emit(
            "run",
            "completed",
            uuid4().hex,
            outcome=outcome.status,
            failure_reason=outcome.message if outcome.status != "completed" else None,
        )
        return outcome
    finally:
        reporter.close()


def build_modernization_graph(
    analyze: Any = None, plan: Any = None, migrate: Any = None, verify: Any = None
) -> Any:
    """Build execution and fallback monitor topology from the same graph definition."""
    graph = StateGraph(ModeGraphState)
    graph.add_node("analyze", analyze or (lambda state: {}))
    graph.add_node("plan", plan or (lambda state: {}))
    graph.add_node("migrate", migrate or (lambda state: {}))
    graph.add_node("verify", verify or (lambda state: {}))
    graph.add_edge(START, "analyze")
    graph.add_conditional_edges(
        "analyze",
        lambda s: END if "result" in s else s["route"],
        [END, "migrate", "plan", "verify"],
    )
    graph.add_conditional_edges(
        "plan",
        lambda s: END if "result" in s else s.get("route", "migrate"),
        [END, "analyze", "migrate"],
    )
    graph.add_conditional_edges(
        "migrate", lambda s: END if "result" in s else "analyze", [END, "analyze"]
    )
    graph.add_conditional_edges("verify", lambda s: END if "result" in s else "plan", [END, "plan"])
    return graph.compile()
