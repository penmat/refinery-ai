import subprocess
import sys

import pytest
from test_migration_runner import RecordingRunner, initialize_git_repository

from refinery_ai.agents.repair_snapshot import RepairSnapshot
from refinery_ai.migration_contracts import (
    MigrationCapabilityError,
    MigrationCheck,
    MigrationContract,
    MigrationGap,
)
from refinery_ai.migrations.repair import MigrationRepairStage
from refinery_ai.migrations.runner import MigrationRunner
from refinery_ai.models import (
    BuildSystem,
    DiscoverySnapshot,
    ExecutionType,
    PersistedMigrationPlan,
    RecipeRecommendation,
    VerificationResult,
)
from refinery_ai.planning_artifacts import MigrationPlanStore


def green(command=None):
    return VerificationResult(command=command or ["build"], exit_code=0, duration_seconds=0)


class Agent:
    def __init__(self, action=None):
        self.calls = 0
        self.snapshot = None
        self.action = action or (lambda root: (root / "policy.txt").write_text("preserved"))

    def repair(self, repository, step, failure):
        assert not failure.green
        self.calls += 1
        self.snapshot = RepairSnapshot.capture(repository)
        self.action(repository)
        return green(["agent"])

    def accept_last(self):
        self.snapshot.close()
        self.snapshot = None

    def rollback_last(self):
        if self.snapshot:
            self.snapshot.restore()
            self.snapshot.close()
            self.snapshot = None


def contract(with_gap=False):
    check = MigrationCheck(
        id="policy",
        capabilities=["custom-policy"],
        command=[
            sys.executable,
            "-c",
            "from pathlib import Path; assert Path('policy.txt').read_text() == 'preserved'",
        ],
    )
    return MigrationContract(
        checks=[check],
        gaps=[
            MigrationGap(
                id="custom-policy",
                capability="custom-policy",
                reason="Custom auth flow",
                required_checks=["policy"],
            )
        ]
        if with_gap
        else [],
    )


def setup(tmp_path, contract=None, agent=None, recipe_runner=None):
    initialize_git_repository(tmp_path)
    (tmp_path / "policy.txt").write_text("legacy")
    (tmp_path / "src/test/java").mkdir(parents=True)
    (tmp_path / "src/test/java/PolicyTest.java").write_text(
        "class PolicyTest { void access() { assertEquals(403, status); } }"
    )
    subprocess.run(["git", "add", "."], cwd=tmp_path, check=True)
    subprocess.run(
        [
            "git",
            "-c",
            "user.name=Test",
            "-c",
            "user.email=test@example.com",
            "commit",
            "-qm",
            "policy",
        ],
        cwd=tmp_path,
        check=True,
    )
    store = MigrationPlanStore(tmp_path)
    store.root.mkdir(parents=True)
    step = RecipeRecommendation(
        recipe="example.Upgrade",
        recipe_artifact="g:a:1",
        migration_contract=contract,
        reason="Target",
        evidence=["source"],
        expected_benefit="Upgrade",
        priority="high",
        confidence=1,
    )
    plan = PersistedMigrationPlan(
        plan_id="contractplan",
        snapshot=DiscoverySnapshot(repository=tmp_path, build_system=BuildSystem.MAVEN),
        steps=[step],
    )
    (store.root / "contractplan.json").write_text(plan.model_dump_json())
    return MigrationRunner(
        store,
        runners={ExecutionType.OPENREWRITE: recipe_runner or RecordingRunner()},
        build_verifier=lambda root, cmd, **kw: green(cmd),
        repair_stages=(MigrationRepairStage("agent", agent, 2, uses_model=True),) if agent else (),
    )


@pytest.mark.parametrize("with_gap", [False, True])
def test_agent_repairs_runtime_failure_with_green_build(tmp_path, with_gap):
    agent = Agent()
    result = setup(tmp_path, contract(with_gap), agent).run(apply=True)
    assert result.status.value == "completed"
    assert agent.calls == 1
    assert (tmp_path / "policy.txt").read_text() == "preserved"
    assert result.steps[0].verification.contract_results[0].green


def test_disabled_agent_cannot_publish_runtime_failure(tmp_path):
    result = setup(tmp_path, contract()).run(apply=True)
    assert result.status.value == "failed"
    assert result.published_revision is None
    assert (tmp_path / "policy.txt").read_text() == "legacy"


def test_preflight_capability_rolls_back_partial_recipe_before_agent(tmp_path):
    class Unsupported(RecordingRunner):
        def run(self, snapshot, step, **kwargs):
            root = snapshot.repository
            if (root / "policy.txt").read_text() != "preserved":
                (root / "partial.txt").write_text("must roll back")
                raise MigrationCapabilityError("custom-policy", "Custom auth", ("policy.txt",))
            return super().run(snapshot, step, **kwargs)

    def fix(root):
        assert not (root / "partial.txt").exists()
        (root / "policy.txt").write_text("preserved")

    agent = Agent(fix)
    result = setup(tmp_path, contract(), agent, Unsupported()).run(apply=True)
    assert result.status.value == "completed"
    assert agent.calls == 1
    assert not (tmp_path / "partial.txt").exists()
    assert (tmp_path / "migration-output.txt").exists()


def test_integrity_exception_never_reaches_agent(tmp_path):
    class Integrity(RecordingRunner):
        def run(self, *args, **kwargs):
            raise ValueError("Saved source changed")

    agent = Agent()
    with pytest.raises(ValueError, match="Saved source changed"):
        setup(tmp_path, contract(), agent, Integrity()).run(apply=True)
    assert agent.calls == 0


def test_agent_cannot_make_policy_pass_by_removing_assertion(tmp_path):
    def bad_fix(root):
        (root / "policy.txt").write_text("preserved")
        (root / "src/test/java/PolicyTest.java").write_text("class PolicyTest { void access() {} }")

    agent = Agent(bad_fix)
    result = setup(tmp_path, contract(), agent).run(apply=True)
    assert result.status.value == "failed"
    assert result.published_revision is None
    assert "assertEquals" in (tmp_path / "src/test/java/PolicyTest.java").read_text()


def test_independent_proof_can_discharge_gap_without_unnecessary_agent(tmp_path):
    class GenericRewrite(RecordingRunner):
        def run(self, snapshot, step, **kwargs):
            (snapshot.repository / "policy.txt").write_text("preserved")
            return super().run(snapshot, step, **kwargs)

    result = setup(tmp_path, contract(True), recipe_runner=GenericRewrite()).run(apply=True)
    assert result.status.value == "completed"
    assert result.steps[0].repairs == []


def test_agent_cannot_disable_test_execution_in_build(tmp_path):
    def bad_fix(root):
        (root / "policy.txt").write_text("preserved")
        (root / "pom.xml").write_text(
            "<project><properties><maven.test.skip>true</maven.test.skip></properties></project>"
        )

    result = setup(tmp_path, contract(), Agent(bad_fix)).run(apply=True)
    assert result.status.value == "failed"
    assert result.published_revision is None


def test_dry_run_exposes_capability_without_invoking_agent(tmp_path):
    class Unsupported(RecordingRunner):
        def run(self, *args, **kwargs):
            raise MigrationCapabilityError("custom-policy", "Unsupported custom flow")

    agent = Agent()
    result = setup(tmp_path, contract(), agent, Unsupported()).run(apply=False)
    assert agent.calls == 0
    assert result.status.value == "failed"
    assert "Unsupported custom flow" in result.steps[0].message


def test_failed_recipe_cannot_publish_even_when_restored_source_passes_checks(tmp_path):
    class Unsupported(RecordingRunner):
        def run(self, snapshot, step, **kwargs):
            if not (snapshot.repository / "agent-fix").exists():
                raise MigrationCapabilityError("custom-policy", "Needs conversion")
            return super().run(snapshot, step, **kwargs)

    proof = contract()
    proof.checks[0].command = [sys.executable, "-c", "pass"]
    agent = Agent(lambda root: (root / "agent-fix").write_text("fixed"))
    result = setup(tmp_path, proof, agent, Unsupported()).run(apply=True)
    assert result.status.value == "completed"
    assert agent.calls == 1
    assert result.steps[0].execution.green
    assert (tmp_path / "migration-output.txt").exists()


def test_nontransactional_deterministic_repair_rolls_back_regressed_check(tmp_path):
    from types import SimpleNamespace

    from refinery_ai.migration_contracts import CheckResult
    from refinery_ai.migrations.execution_context import MigrationExecutionContext
    from refinery_ai.migrations.execution_state import MigrationRequest
    from refinery_ai.migrations.repair_execution import evaluate_repair, repair

    runner = setup(tmp_path)

    class Deterministic:
        def repair(self, repository, step, failure):
            (repository / "policy.txt").write_text("regression")
            return green()

    ctx = MigrationExecutionContext(runner, MigrationRequest(apply=True), None)
    ctx.stages = (MigrationRepairStage("deterministic", Deterministic(), 1),)
    before = green().model_copy(
        update={
            "contract_results": [
                CheckResult(id="existing", exit_code=0),
                CheckResult(id="new", exit_code=1),
            ]
        }
    )
    state = SimpleNamespace(
        workspace=SimpleNamespace(path=tmp_path),
        build=before,
        plan=SimpleNamespace(
            steps=[
                RecipeRecommendation(
                    recipe="example.Recipe",
                    reason="Migration",
                    evidence=["source"],
                    expected_benefit="Target",
                    priority="high",
                    confidence=1,
                )
            ]
        ),
        index=1,
        stage_index=0,
        attempt=1,
        execution=green(),
        retry_recipe=False,
        execution_gaps=[],
        repairs=[],
        pending=False,
        model_applied=False,
    )
    repair(ctx, state)
    state.candidate = green().model_copy(
        update={
            "contract_results": [
                CheckResult(id="existing", exit_code=1),
                CheckResult(id="new", exit_code=0),
            ]
        }
    )
    evaluate_repair(ctx, state)
    assert state.outcome == "rolled_back"
    assert state.build == before
    assert (tmp_path / "policy.txt").read_text() == "legacy"


def test_missing_independent_oracle_does_not_spend_agent_attempts(tmp_path):
    proof = MigrationContract(
        gaps=[
            MigrationGap(
                id="custom-policy",
                capability="custom-policy",
                reason="Unknown application policy",
            )
        ]
    )
    agent = Agent()
    result = setup(tmp_path, proof, agent).run(apply=True)
    assert result.status.value == "failed"
    assert result.published_revision is None
    assert agent.calls == 0
    assert "independent verification" in result.steps[0].message.lower()


@pytest.mark.parametrize("succeeds", [True, False])
def test_noop_publication_records_only_completed_verified_work(tmp_path, succeeds):
    from pathlib import Path

    from refinery_ai.migrations.run_store import MigrationRunStore

    class Noop:
        def run(self, *args, **kwargs):
            return green().model_copy(update={"exit_code": 0 if succeeds else 1})

    result = setup(tmp_path, recipe_runner=Noop()).run(apply=True)
    publication = MigrationRunStore(tmp_path, Path(".refinery"), result.run_id).load_publication()
    if succeeds:
        assert publication is not None and publication.completed
        assert (
            publication.starting_revision == publication.target_revision == result.starting_revision
        )
    else:
        assert publication is None
