"""Recoverable destination execution using the existing verified migration engine."""

import hashlib
import json
import subprocess
from collections.abc import Callable
from pathlib import Path

from pydantic import Field

from refinery_ai.config import Settings
from refinery_ai.migrations.execution_state import StepReceipt
from refinery_ai.migrations.run_store import (
    MigrationRunStore,
    atomic_json,
    safe_owned_path,
    safe_state_root,
)
from refinery_ai.models import MigrationRun
from refinery_ai.modernization.evidence import ProjectEvidence, collect_evidence
from refinery_ai.modernization.models import Contract, ModernizationIntentPlan, ModernizationMode
from refinery_ai.modernization.policy import mode_policy
from refinery_ai.modernization.progress import ModernizationProgress, ObjectiveProgress
from refinery_ai.modernization.store import IntentPlanStore, intent_digest
from refinery_ai.repair_review import ReviewAfter


class ModernizationRunResult(Contract):
    plan_id: str
    status: str
    cycles: int
    message: str
    limitations: list[str] = Field(default_factory=list)
    objectives: list[dict[str, str]] = Field(default_factory=list)
    followup_plans: list[str] = Field(default_factory=list)
    findings: list[dict[str, str]] = Field(default_factory=list)


class ModernizationRunStore:
    def __init__(self, root: Path, state_directory: Path, plan_id: str) -> None:
        if not plan_id.isascii() or not plan_id.isalnum() or len(plan_id) > 128:
            raise ValueError("Invalid modernization plan ID")
        self.plan_id = plan_id
        self.state_root = safe_state_root(root, state_directory)
        self.relative = f"modernization-runs/{plan_id}.json"
        self.path = safe_owned_path(self.state_root, self.relative)

    def load(self) -> ModernizationProgress | None:
        safe_owned_path(self.state_root, self.relative)
        return (
            ModernizationProgress.model_validate_json(self.path.read_text())
            if self.path.exists()
            else None
        )

    def save(self, state: ModernizationProgress) -> None:
        safe_owned_path(self.state_root, self.relative)
        safe_owned_path(self.state_root, self.relative + ".tmp")
        atomic_json(self.path, state)


class ModernizationRequest(Contract):
    target_java: int = Field(ge=8)
    mode: ModernizationMode
    refresh_recipe_catalog: bool = False
    goal: str | None = None


class ModernizationRunner:
    def __init__(
        self,
        repository: Path,
        settings: Settings,
        *,
        collect: Callable[[], ProjectEvidence] | None = None,
        verify_final: Callable[[], bool] | None = None,
        migrate: Callable[[str], MigrationRun] | None = None,
    ) -> None:
        self.repository = repository.expanduser().resolve()
        self.settings = settings
        self.collect_override, self.verify_override, self.migrate_override = (
            collect,
            verify_final,
            migrate,
        )

    def collect(
        self, intent: ModernizationIntentPlan, *, summary_run_id: str | None = None
    ) -> ProjectEvidence:
        return (
            self.collect_override()
            if self.collect_override
            else collect_evidence(
                self.repository,
                mode_policy(intent.mode),
                self.settings,
                summary_run_id=summary_run_id,
            )
        )

    def verify_final(self, intent: ModernizationIntentPlan) -> bool:
        if self.verify_override:
            return self.verify_override()
        from refinery_ai.discovery import discover
        from refinery_ai.jdks import JdkResolver
        from refinery_ai.verification import verification_command, verify

        snapshot = discover(self.repository)
        command = verification_command(snapshot)
        if command is None:
            return False
        return verify(
            snapshot.repository,
            command,
            timeout=self.settings.command_timeout_seconds,
            environment=JdkResolver().environment(intent.requested_jdk),
        ).green

    def migrate(self, plan_id: str) -> MigrationRun:
        if self.migrate_override:
            return self.migrate_override(plan_id)
        from refinery_ai.agents.repair_backend import build_repair_stages, migration_policy
        from refinery_ai.jdks import JdkResolver
        from refinery_ai.migrations.runner import MigrationRunner
        from refinery_ai.planning_artifacts import MigrationPlanStore

        return MigrationRunner(
            MigrationPlanStore(self.repository, self.settings.state_directory),
            timeout=self.settings.command_timeout_seconds,
            output_limit=self.settings.max_output_characters,
            jdk_resolver=JdkResolver(),
            repair_stages=build_repair_stages(self.settings),
            policy=migration_policy(self.settings),
        ).run(plan_id, apply=True, publish=True, resume_bound_run=True)

    def run_new(
        self,
        *,
        target_java: int,
        mode: ModernizationMode | str,
        apply: bool,
        max_cycles: int = 20,
        refresh_recipe_catalog: bool = False,
        goal: str | None = None,
    ) -> ModernizationRunResult:
        """Start monitoring before collecting evidence or resolving a destination."""
        from uuid import uuid4

        from refinery_ai.monitor.recording import modernization_ownership
        from refinery_ai.workflows.modernization import run_modernization_graph

        if not apply:
            raise ValueError("Mode runs change sources; pass --apply")
        if max_cycles < 1:
            raise ValueError("max_cycles must be positive")
        request = ModernizationRequest(
            target_java=target_java,
            mode=ModernizationMode(mode),
            refresh_recipe_catalog=refresh_recipe_catalog,
            goal=goal,
        )
        if not self.repository.is_dir():
            raise ValueError(f"Repository directory does not exist: {self.repository}")
        store = ModernizationRunStore(self.repository, self.settings.state_directory, uuid4().hex)
        with modernization_ownership(store.state_root, store.plan_id):
            return run_modernization_graph(self, None, None, store, max_cycles, request=request)

    def collect_initial(self, request: ModernizationRequest, run_id: str) -> ProjectEvidence:
        return (
            self.collect_override()
            if self.collect_override
            else collect_evidence(
                self.repository, mode_policy(request.mode), self.settings, summary_run_id=run_id
            )
        )

    def resolve_initial(
        self,
        request: ModernizationRequest,
        evidence: ProjectEvidence,
        plan_id: str,
    ) -> ModernizationIntentPlan:
        from refinery_ai.modernization.resolver import resolve_intent

        return resolve_intent(
            self.repository,
            request.target_java,
            request.mode,
            self.settings,
            evidence=evidence,
            plan_id=plan_id,
            refresh_recipe_catalog=request.refresh_recipe_catalog,
            goal=request.goal,
        )

    def run(self, plan_id: str, *, apply: bool, max_cycles: int = 20) -> ModernizationRunResult:
        from refinery_ai.monitor.recording import modernization_ownership

        if not apply:
            raise ValueError("Mode runs change sources; pass --apply")
        if max_cycles < 1:
            raise ValueError("max_cycles must be positive")
        state_root = safe_state_root(self.repository, self.settings.state_directory)
        with modernization_ownership(state_root, plan_id):
            return self._run(plan_id, apply=apply, max_cycles=max_cycles)

    def _run(self, plan_id: str, *, apply: bool, max_cycles: int) -> ModernizationRunResult:
        if not apply:
            raise ValueError("Mode runs change sources; pass --apply")
        if max_cycles < 1:
            raise ValueError("max_cycles must be positive")
        intent = IntentPlanStore(self.repository, self.settings.state_directory).load(plan_id)
        if intent.repository.resolve() != self.repository:
            raise ValueError("Saved plan belongs to another repository; regenerate plan")
        if intent.blocked_reasons:
            from uuid import uuid4

            from refinery_ai.monitor.recording import ProfileReporter, modernization_monitor_id
            from refinery_ai.monitor.topology import graph_topology, save_topology
            from refinery_ai.workflows.modernization import build_modernization_graph

            state_root = safe_state_root(self.repository, self.settings.state_directory)
            reporter = ProfileReporter(
                state_root,
                modernization_monitor_id(intent.plan_id),
                f"{intent.mode.value} · Java {intent.requested_jdk}",
                kind="modernization",
            )
            from refinery_ai.monitor.findings import save_run_findings

            result = ModernizationRunResult(
                plan_id=plan_id,
                status="needs_review",
                cycles=0,
                message="Destination blocked: " + "; ".join(intent.blocked_reasons),
                limitations=intent.limitations,
                findings=self.source_findings(intent, None, []),
            )
            try:
                save_run_findings(state_root, reporter.run_id, reporter.generation, result)
                save_topology(
                    state_root,
                    modernization_monitor_id(intent.plan_id),
                    graph_topology(build_modernization_graph(), "modernization"),
                )
                reporter.emit(
                    "run",
                    "completed",
                    uuid4().hex,
                    outcome="needs_review",
                    failure_reason="Destination blocked: " + "; ".join(intent.blocked_reasons),
                )
            finally:
                reporter.close()
            return result
        store = ModernizationRunStore(self.repository, self.settings.state_directory, plan_id)
        progress = self.prepare_execution(intent, store)
        from refinery_ai.workflows.modernization import run_modernization_graph

        return run_modernization_graph(self, intent, progress, store, max_cycles)

    def prepare_execution(
        self,
        intent: ModernizationIntentPlan,
        store: ModernizationRunStore,
    ) -> ModernizationProgress:
        # Pin execution settings without storing credentials or environment secrets.
        from refinery_ai.agents.repair_backend import migration_policy

        policy = migration_policy(self.settings)
        # Preserve the execution digest for runs created before review existed.
        excluded = (
            {"review_after", "review_agent", "review_timeout_seconds"}
            if policy.review_after is ReviewAfter.OFF
            else set()
        )
        if not policy.review_repair_attempts:
            excluded.add("review_repair_attempts")
        settings_digest = hashlib.sha256(
            json.dumps(
                {
                    "policy": policy.model_dump(mode="json", exclude=excluded),
                    "state_directory": str(self.settings.state_directory),
                },
                sort_keys=True,
            ).encode()
        ).hexdigest()
        progress = store.load() or ModernizationProgress(
            plan_id=intent.plan_id,
            plan_digest=intent_digest(intent),
            expected_revision=intent.source_revision,
            build_fingerprint=intent.build_fingerprint,
            source_fingerprint=intent.source_fingerprint,
            settings_digest=settings_digest,
        )
        if (
            progress.plan_digest != intent_digest(intent)
            or progress.settings_digest != settings_digest
        ):
            raise ValueError("Saved destination or execution settings changed; regenerate plan")
        return progress

    @staticmethod
    def source_findings(
        intent: ModernizationIntentPlan,
        evidence: ProjectEvidence | None,
        progress: list[ObjectiveProgress],
    ) -> list[dict[str, str]]:
        from refinery_ai.modernization.sonar_coverage import sonar_coverage

        return sonar_coverage(intent, evidence, progress) if intent.mode == "full" else []

    def execution_intent(
        self, root: ModernizationIntentPlan, progress: ModernizationProgress
    ) -> ModernizationIntentPlan:
        from refinery_ai.modernization.supplements import SupplementStore

        return SupplementStore(self.repository, self.settings.state_directory).compose(
            root, progress.supplement_ids
        )[0]

    def accepted_digests(self, progress: ModernizationProgress) -> set[str]:
        from refinery_ai.modernization.supplements import SupplementStore

        root = IntentPlanStore(self.repository, self.settings.state_directory).load(
            progress.plan_id
        )
        if intent_digest(root) != progress.plan_digest:
            raise ValueError("Saved root destination changed")
        return SupplementStore(self.repository, self.settings.state_directory).compose(
            root, progress.supplement_ids
        )[1]

    def needs_followup(
        self,
        intent: ModernizationIntentPlan,
        evidence: ProjectEvidence,
        progress: ModernizationProgress,
    ) -> bool:
        from refinery_ai.modernization.followup import MAX_FOLLOWUPS, findings_fingerprint

        if intent.mode != ModernizationMode.FULL:
            return False
        if progress.followup_pending:
            return True
        fingerprint = findings_fingerprint(evidence)
        return bool(
            fingerprint
            and fingerprint not in progress.followup_attempts
            and len(progress.followup_attempts) < MAX_FOLLOWUPS
        )

    def resolve_followup(
        self, intent: ModernizationIntentPlan, evidence: ProjectEvidence, plan_id: str
    ) -> ModernizationIntentPlan:
        from refinery_ai.modernization.resolver import resolve_intent
        from refinery_ai.modernization.verification import bind_followup_verification

        planning_settings = self.settings.model_copy(
            update={"migration_verification_manifest": None}
        )
        plan = resolve_intent(
            self.repository,
            intent.requested_jdk,
            intent.mode,
            planning_settings,
            evidence=evidence,
            plan_id=plan_id,
            followup=True,
            goal=(
                "Repair remaining security and supported source findings. Preserve current Java "
                "and Spring Boot destinations; all repair versions must be exact."
            ),
        )
        bind_followup_verification(plan, intent)
        return plan

    def extend_execution(
        self,
        root: ModernizationIntentPlan,
        evidence: ProjectEvidence,
        progress: ModernizationProgress,
        store: ModernizationRunStore,
    ) -> ModernizationIntentPlan:
        from uuid import uuid4

        from refinery_ai.modernization.followup import findings_fingerprint, select_repairs
        from refinery_ai.modernization.supplements import SupplementStore

        fingerprint = findings_fingerprint(evidence)
        if fingerprint is None:
            progress.followup_pending = None
            progress.followup_message = "Follow-up requires complete fresh analyzer evidence"
            store.save(progress)
            return self.execution_intent(root, progress)
        if progress.followup_pending is None:
            progress.followup_pending = uuid4().hex
            progress.followup_attempts.append(fingerprint)
            progress.followup_message = (
                "Follow-up planning interrupted; resume this run to continue"
            )
            store.save(progress)
        identifier = progress.followup_pending
        plans = IntentPlanStore(self.repository, self.settings.state_directory)
        try:
            try:
                candidate = plans.load(identifier)
            except FileNotFoundError:
                candidate = self.resolve_followup(root, evidence, identifier)
                plans.save(candidate)
            if (
                candidate.source_revision,
                candidate.build_fingerprint,
                candidate.source_fingerprint,
            ) != (evidence.revision, evidence.build_fingerprint, evidence.source_fingerprint):
                raise ValueError("Follow-up evidence changed; regenerate the destination")
            repair = select_repairs(candidate)
            if repair.objectives:
                SupplementStore(self.repository, self.settings.state_directory).append(
                    root, progress.supplement_ids, repair
                )
                progress.supplement_ids.append(identifier)
                progress.followup_message = ""
            else:
                progress.followup_message = (
                    "No supported automatic repairs for the remaining findings"
                )
        except (ValueError, OSError, RuntimeError) as error:
            progress.followup_message = f"Follow-up planning requires review: {error}"
        progress.followup_pending = None
        store.save(progress)
        return self.execution_intent(root, progress)

    def validate_pending_child(
        self, progress: ModernizationProgress, child: str, intent: ModernizationIntentPlan
    ) -> None:
        from refinery_ai.models import RecipePlan
        from refinery_ai.modernization.validation import validate_batch
        from refinery_ai.planning_artifacts import MigrationPlanStore

        if (
            progress.pending_child != child
            or not progress.child_ids
            or progress.child_ids[-1] != child
        ):
            raise ValueError("Invalid pending child ownership")
        batch = MigrationPlanStore(self.repository, self.settings.state_directory).load(child)
        if (
            batch.plan_id != child
            or batch.modernization_plan_id != progress.plan_id
            or batch.modernization_plan_digest != intent_digest(intent)
            or batch.snapshot.repository.resolve() != self.repository
        ):
            raise ValueError("Pending child belongs to another destination")
        validate_batch(
            RecipePlan(recommendations=batch.steps), intent, self.settings.state_directory
        )

    def receipts(self, progress: ModernizationProgress) -> list[StepReceipt]:
        result: list[StepReceipt] = []
        for child in progress.child_ids:
            run_id = MigrationRunStore.find_bound_run(
                self.repository, self.settings.state_directory, child
            )
            if run_id:
                store = MigrationRunStore(self.repository, self.settings.state_directory, run_id)
                manifest = store.load_manifest()
                if (
                    manifest.plan.modernization_plan_id != progress.plan_id
                    or manifest.plan.modernization_plan_digest
                    not in self.accepted_digests(progress)
                ):
                    raise ValueError("Child run belongs to another modernization destination")
                publication = store.load_publication()
                # Checkpoints from an abandoned/failed batch are not effects in
                # the published checkout and cannot prove later prerequisites.
                if publication is None or not publication.completed:
                    continue
                if (
                    not manifest.publish
                    or publication.starting_revision != manifest.starting_revision
                ):
                    raise ValueError("Child publication does not match its migration manifest")
                result.extend(
                    r for r in store.load_steps() if r.plan_digest == manifest.plan_digest
                )
        return result

    def may_reconcile_publication(
        self, progress: ModernizationProgress, evidence: ProjectEvidence
    ) -> bool:
        """Route an interrupted publication to child recovery; do not accept it as verified yet."""
        child = progress.pending_child
        if child is None or not progress.child_ids or progress.child_ids[-1] != child:
            return False
        run_id = MigrationRunStore.find_bound_run(
            self.repository, self.settings.state_directory, child
        )
        if run_id is None:
            return False
        store = MigrationRunStore(self.repository, self.settings.state_directory, run_id)
        manifest, publication = store.load_manifest(), store.load_publication()
        return bool(
            publication
            and manifest.plan.modernization_plan_id == progress.plan_id
            and manifest.plan.modernization_plan_digest in self.accepted_digests(progress)
            and publication.starting_revision
            == manifest.starting_revision
            == progress.expected_revision
            and publication.target_revision == evidence.revision
        )

    def accept_owned_publication(
        self, progress: ModernizationProgress, evidence: ProjectEvidence
    ) -> bool:
        if not progress.child_ids:
            return False
        child = progress.child_ids[-1]
        run_id = MigrationRunStore.find_bound_run(
            self.repository, self.settings.state_directory, child
        )
        if not run_id:
            return False
        store = MigrationRunStore(self.repository, self.settings.state_directory, run_id)
        manifest = store.load_manifest()
        publication = store.load_publication()
        if not (
            publication
            and publication.completed
            and manifest.plan.modernization_plan_digest in self.accepted_digests(progress)
            and manifest.plan.modernization_plan_id == progress.plan_id
            and publication.starting_revision == manifest.starting_revision
            and progress.expected_revision
            in {publication.starting_revision, publication.target_revision}
            and publication.target_revision == evidence.revision
        ):
            return False
        # Only a clean published tree can advance expected fingerprints after a crash.
        status = subprocess.run(
            ["git", "status", "--porcelain", "--untracked-files=all"],
            cwd=self.repository,
            capture_output=True,
            text=True,
            check=False,
        )
        if status.returncode:
            return False
        ignored = str(self.settings.state_directory).rstrip("/") + "/"
        return all(
            line[:2] == "??" and line[3:].startswith((ignored, ".codegraph/", "graphify-out/"))
            for line in status.stdout.splitlines()
        )
