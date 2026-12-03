import json
from pathlib import Path

from test_migration_events import state
from test_profile_run import report

from refinery_ai.migrations.events import MigrationReporter, read_migration_events
from refinery_ai.models import MigrationRun, RecipePlan, RunStatus
from refinery_ai.monitor.journals import JournalCatalog
from refinery_ai.profile_run import ProfileRunner
from refinery_ai.profiles import load_profile

RECIPES = [
    "org.example.SpringFoxToSpringDoc",
    "org.example.UpgradeToJava17",
    "org.example.ThirdMigration",
    "org.example.FourthMigration",
]


def test_profile_plan_records_ordered_migration_names(tmp_path: Path) -> None:
    plans = iter([report(tmp_path, "first", RECIPES), report(tmp_path, "done", [])])
    ProfileRunner(
        tmp_path,
        load_profile("spring-boot-3.2-java-17"),
        analyze=lambda _: True,
        plan=lambda: next(plans),
        migrate=lambda *_: MigrationRun(plan_id="first", status=RunStatus.COMPLETED),
    ).run()
    catalog = JournalCatalog(tmp_path, Path(".refinery"))
    events = catalog.snapshot(catalog.list_runs()[0].run_id).events
    plan = next(e for e in events if e.phase == "plan" and e.lifecycle == "completed")
    assert [item.recipe for item in plan.migrations] == RECIPES
    migrate = next(e for e in events if e.phase == "migrate" and e.lifecycle == "started")
    assert migrate.migrations == plan.migrations
    assert [item.name for item in plan.migrations][:2] == [
        "Spring Fox → Spring Doc",
        "Upgrade to Java 17",
    ]


def test_migration_events_and_summary_include_name_and_position(tmp_path: Path) -> None:
    value = state(tmp_path)
    plan = report(tmp_path, "plan", RECIPES).plan
    assert isinstance(plan, RecipePlan)
    value.plan.steps = plan.recommendations
    value.index = 2
    path = tmp_path / ".refinery/migration-events" / f"{value.run_id}.jsonl"
    reporter = MigrationReporter(path, None)
    baseline = reporter.emit("verify_baseline", "started", value, "baseline")
    assert baseline.migration_name is None
    reporter.emit("prepare_step", "started", value, "step-two")
    reporter.close()
    event = read_migration_events(path)[1]
    assert (event.migration_name, event.step, event.total_steps) == ("Upgrade to Java 17", 2, 4)
    run = JournalCatalog(tmp_path, Path(".refinery")).snapshot(value.run_id).run
    assert (run.migration_name, run.step, run.total_steps) == ("Upgrade to Java 17", 2, 4)
    # Older journals must still load without new optional fields.
    payload = json.loads(path.read_text().splitlines()[1])
    payload["sequence"] = 1
    for key in ("migration_name", "total_steps", "migrations"):
        payload.pop(key, None)
    path.write_text(json.dumps(payload) + "\n")
    assert read_migration_events(path)[0].recipe == RECIPES[1]


def test_current_recipe_summary_does_not_inherit_previous_failure(tmp_path: Path) -> None:
    value = state(tmp_path)
    plan = report(tmp_path, "plan", RECIPES).plan
    assert isinstance(plan, RecipePlan)
    value.plan.steps = plan.recommendations
    path = tmp_path / ".refinery/migration-events" / f"{value.run_id}.jsonl"
    reporter = MigrationReporter(path, None)
    value.index = 1
    reporter.emit("execute_recipe", "completed", value, "one", failure_reason="Build failed")
    value.index = 2
    reporter.emit("prepare_step", "started", value, "two")
    reporter.emit("prepare_step", "usage", value, "two", input_tokens=5)
    reporter.close()
    run = JournalCatalog(tmp_path, Path(".refinery")).snapshot(value.run_id).run
    assert run.recipe == RECIPES[1]
    assert run.step_status == "started"
    assert run.failure_reason is None


def test_resumed_recipe_summary_matches_new_parent_visit(tmp_path: Path) -> None:
    from refinery_ai.monitor.recording import InvocationContext, parent_invocation

    value = state(tmp_path)
    plan = report(tmp_path, "plan", RECIPES).plan
    assert isinstance(plan, RecipePlan)
    value.plan.steps = plan.recommendations
    value.index = 1
    path = tmp_path / ".refinery/migration-events" / f"{value.run_id}.jsonl"
    reporter = MigrationReporter(path, None)
    with parent_invocation(InvocationContext("b" * 32, "original")):
        reporter.emit("execute_recipe", "failed", value, "old")
    value.generation += 1
    with parent_invocation(InvocationContext("b" * 32, "resumed")):
        reporter.emit("recover_run", "started", value, "new")
    reporter.close()
    run = JournalCatalog(tmp_path, Path(".refinery")).snapshot(value.run_id).run
    assert run.parent_execution_id == "resumed"
    assert run.recipe is None


def test_profile_plan_keeps_upgrade_options_in_migration_names(tmp_path: Path) -> None:
    first = report(tmp_path, "first", ["refinery.UpgradeSpringBoot"])
    assert isinstance(first.plan, RecipePlan)
    first.plan.recommendations[0].options = {"newVersion": "3.5.16"}
    plans = iter([first, report(tmp_path, "done", [])])
    ProfileRunner(
        tmp_path,
        load_profile("spring-boot-3.2-java-17"),
        analyze=lambda _: True,
        plan=lambda: next(plans),
        migrate=lambda *_: MigrationRun(plan_id="first", status=RunStatus.COMPLETED),
    ).run()
    catalog = JournalCatalog(tmp_path, Path(".refinery"))
    events = catalog.snapshot(catalog.list_runs()[0].run_id).events
    plan = next(e for e in events if e.phase == "plan" and e.lifecycle == "completed")
    migrate = next(e for e in events if e.phase == "migrate" and e.lifecycle == "started")
    assert plan.migrations[0].name == "Upgrade Spring Boot to 3.5.16"
    assert migrate.migrations == plan.migrations


def test_repeated_family_steps_have_distinct_names_through_monitor_history(tmp_path: Path) -> None:
    from test_profile_run import recommendation

    from refinery_ai.migrations.step_execution import label

    value = state(tmp_path)
    value.plan.steps = [
        recommendation("refinery.UpgradeBootFamily").model_copy(
            update={"options": {"property": prop, "newVersion": version}}
        )
        for prop, version in [("tomcat.version", "10.1.42"), ("netty.version", "4.1.121.Final")]
    ]
    names = [
        "Upgrade Boot-managed tomcat.version to 10.1.42",
        "Upgrade Boot-managed netty.version to 4.1.121.Final",
    ]
    path = tmp_path / ".refinery/migration-events" / f"{value.run_id}.jsonl"
    reporter = MigrationReporter(path, None)
    reporter.emit("prepare_run", "started", value, "run")
    for index in (1, 2):
        value.index = index
        reporter.emit("prepare_step", "started", value, f"prepare-{index}")
        reporter.emit("checkpoint_step", "completed", value, f"commit-{index}", checkpoint="abc")
    reporter.close()
    snapshot = JournalCatalog(tmp_path, Path(".refinery")).snapshot(value.run_id)
    assert [item.label for item in snapshot.run.execution_history] == names
    assert snapshot.run.migration_name == names[1]
    assert [item.name for item in snapshot.events[0].migrations] == names
    assert [e.migration_name for e in snapshot.events if e.phase == "prepare_step"] == names
    assert label(value) == names[1]


def test_shared_names_match_commit_subjects_without_changing_legacy_labels() -> None:
    from test_profile_run import recommendation

    from refinery_ai.migrations.commit_messages import format_commit_message
    from refinery_ai.monitor.migration_details import describe_migrations

    steps = [
        recommendation("refinery.PrepareJavaFramework").model_copy(
            update={"options": {"newVersion": "2.7.18"}}
        ),
        recommendation("org.openrewrite.maven.UpgradeDependencyVersion").model_copy(
            update={
                "options": {
                    "groupId": "com.example",
                    "artifactId": "library",
                    "newVersion": "2.0.0",
                }
            }
        ),
        recommendation("refinery.UpgradeBootFamily"),
    ]
    names = [item.name for item in describe_migrations(steps)]
    assert names == [
        "Prepare Java framework with Spring Boot 2.7.18",
        "Upgrade dependency com.example:library to 2.0.0",
        "Upgrade Boot Family",
    ]
    for step, name in zip(steps, names, strict=True):
        assert format_commit_message(step, name).splitlines()[0] == f"Refinery: {name}"
    assert describe_migrations(["org.example.UpgradeToJava21"])[0].name == "Upgrade to Java 21"


def test_full_mode_plan_retains_boot_version_in_parent_ui(tmp_path: Path) -> None:
    from test_modernization_models import intent
    from test_modernization_progress import evidence

    from refinery_ai.config import Settings
    from refinery_ai.modernization.models import (
        CompletionPredicate,
        ModernizationObjective,
        TargetSelection,
        TransformationSpec,
    )
    from refinery_ai.modernization.runner import ModernizationRunner
    from refinery_ai.modernization.store import IntentPlanStore

    target = TargetSelection(component="spring_boot", version="3.5.16", evidence_ids=["discovery"])
    plan = intent(tmp_path, mode="full")
    plan.targets.append(target)
    plan.objectives.append(
        ModernizationObjective(
            id="spring-boot",
            category="compatibility",
            rationale="Upgrade Boot",
            evidence_ids=["discovery"],
            target=target,
            transformations=[
                TransformationSpec(
                    recipe="refinery.UpgradeSpringBoot",
                    artifact="org.openrewrite.recipe:rewrite-migrate-java:3.42.1",
                    options={
                        "groupId": "org.springframework.boot",
                        "artifactId": "spring-boot-starter-parent",
                        "newVersion": "3.5.16",
                        "migrateJakarta": True,
                    },
                )
            ],
            completion=CompletionPredicate(
                kind="version", component="spring_boot", version="3.5.16"
            ),
        )
    )
    IntentPlanStore(tmp_path).save(plan)
    current = evidence(tmp_path)
    current.module_versions["."]["spring_boot"] = "2.7.18"

    def migrate(child):
        current.module_versions["."]["spring_boot"] = "3.5.16"
        return MigrationRun(run_id="b" * 32, plan_id=child, status=RunStatus.COMPLETED)

    ModernizationRunner(
        tmp_path, Settings(), collect=lambda: current, migrate=migrate, verify_final=lambda: True
    ).run(plan.plan_id, apply=True)
    events = JournalCatalog(tmp_path, Path(".refinery")).snapshot(plan.plan_id).events
    planned = next(e for e in events if e.phase == "plan" and e.lifecycle == "completed")
    started = next(e for e in events if e.phase == "migrate" and e.lifecycle == "started")
    assert [item.name for item in planned.migrations] == ["Upgrade Spring Boot to 3.5.16"]
    assert started.migrations == planned.migrations
