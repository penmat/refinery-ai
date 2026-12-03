import os
import subprocess
from pathlib import Path

import pytest

from refinery_ai.migrations.worktrees import GitWorktreeManager
from refinery_ai.models import RecipeRecommendation, VerificationResult


def git(repository: Path, *arguments: str) -> str:
    result = subprocess.run(
        ["git", *arguments],
        cwd=repository,
        text=True,
        capture_output=True,
        check=True,
    )
    return result.stdout


def initialize(repository: Path) -> None:
    git(repository, "init", "-q")
    (repository / ".gitignore").write_text(".refinery/\ntarget/\n")
    (repository / "app.txt").write_text("initial\n")
    git(repository, "add", ".gitignore", "app.txt")
    env = {
        **os.environ,
        "GIT_AUTHOR_NAME": "Test",
        "GIT_AUTHOR_EMAIL": "test@example.com",
        "GIT_COMMITTER_NAME": "Test",
        "GIT_COMMITTER_EMAIL": "test@example.com",
    }
    subprocess.run(
        ["git", "commit", "-q", "-m", "initial"],
        cwd=repository,
        env=env,
        check=True,
    )


def recommendation(name: str) -> RecipeRecommendation:
    return RecipeRecommendation(
        recipe=name,
        reason="Test recipe.",
        evidence=["fixture"],
        expected_benefit="Test benefit.",
        priority="high",
        confidence=1,
    )


def result(exit_code: int = 0) -> VerificationResult:
    return VerificationResult(command=["test"], exit_code=exit_code, duration_seconds=0)


def test_worktrees_chain_green_checkpoint_and_rollback_only_failed_step(
    tmp_path: Path,
) -> None:
    initialize(tmp_path)
    manager = GitWorktreeManager(tmp_path, Path(".refinery"), "run1", "plan1")
    starting = manager.start()

    first = manager.create_step(1, starting)
    (first.path / "app.txt").write_text("migration one\n")
    checkpoint = manager.checkpoint(
        first, 1, recommendation("recipe.one"), result(), result(), "Java 8 → Java 11"
    )

    assert checkpoint != starting
    assert git(first.path, "log", "-1", "--format=%s").strip() == ("Refinery: Java 8 → Java 11")
    assert "migration one" in git(tmp_path, "show", f"{checkpoint}:app.txt")
    assert first.path.is_dir()

    second = manager.create_step(2, checkpoint)
    assert (second.path / "app.txt").read_text() == "migration one\n"
    (second.path / "app.txt").write_text("broken migration two\n")
    reports = second.path / "target/surefire-reports"
    reports.mkdir(parents=True)
    (reports / "TEST-example.xml").write_text('<testsuite failures="1"/>\n')
    generated = second.path / "build/generated.txt"
    generated.parent.mkdir(parents=True)
    generated.write_text("generated output\n")
    artifacts = manager.record_failure(
        second,
        2,
        recommendation("recipe.two"),
        "Post-migration build failed",
        result(),
        result(1),
    )

    assert not second.path.exists()
    assert first.path.is_dir()
    failure_patch = (artifacts / "changes.patch").read_text()
    assert "broken migration two" in failure_patch
    assert "build/generated.txt" not in failure_patch
    assert (artifacts / "failure-summary.md").is_file()
    assert (artifacts / "surefire-reports/TEST-example.xml").is_file()
    assert git(tmp_path, "status", "--porcelain") == ""

    published = manager.publish(starting, checkpoint)
    assert published == checkpoint
    assert (tmp_path / "app.txt").read_text() == "migration one\n"


def test_worktrees_record_failed_baseline_separately(tmp_path: Path) -> None:
    initialize(tmp_path)
    manager = GitWorktreeManager(tmp_path, Path(".refinery"), "run1", "plan1")
    manager.start()

    artifacts = manager.record_baseline(result(1))

    assert artifacts.name == "baseline"
    assert '"status": "failed"' in (artifacts / "baseline.json").read_text()
    assert "not a migration regression" in (artifacts / "failure-summary.md").read_text()


def test_baseline_build_mutations_are_isolated_from_source_checkout(tmp_path: Path) -> None:
    initialize(tmp_path)
    manager = GitWorktreeManager(tmp_path, Path(".refinery"), "run1", "plan1")
    starting = manager.start()

    baseline = manager.create_baseline(starting)
    (baseline.path / "app.txt").write_text("changed by tests\n")
    manager.rollback(baseline)

    assert (tmp_path / "app.txt").read_text() == "initial\n"
    assert git(tmp_path, "status", "--porcelain") == ""


def test_checkpoint_preserves_patch_with_legacy_encoded_bytes(tmp_path: Path) -> None:
    initialize(tmp_path)
    properties = tmp_path / "application.properties"
    properties.write_bytes("name=Jos\xe9\n".encode("latin-1"))
    git(tmp_path, "add", "application.properties")
    commit_env = {
        **os.environ,
        "GIT_AUTHOR_NAME": "Test",
        "GIT_AUTHOR_EMAIL": "test@example.com",
        "GIT_COMMITTER_NAME": "Test",
        "GIT_COMMITTER_EMAIL": "test@example.com",
    }
    subprocess.run(
        ["git", "commit", "-q", "-m", "legacy properties"],
        cwd=tmp_path,
        env=commit_env,
        check=True,
    )
    manager = GitWorktreeManager(tmp_path, Path(".refinery"), "run1", "plan1")
    starting = manager.start()
    workspace = manager.create_step(1, starting)
    (workspace.path / "application.properties").write_text("name=José\n", encoding="utf-8")

    checkpoint = manager.checkpoint(
        workspace,
        1,
        recommendation("refinery.convert-application-properties-to-utf8"),
        result(),
        result(),
        "Convert application properties to UTF-8",
    )

    assert checkpoint != starting
    patch = (workspace.artifact_directory / "changes.patch").read_bytes()
    assert b"Jos\xe9" in patch
    assert "José".encode() in patch


@pytest.mark.parametrize(
    ("recipe", "options", "title", "subject"),
    [
        (
            "refinery.UpgradeSpringBoot",
            {
                "groupId": "org.springframework.boot",
                "artifactId": "spring-boot-starter-parent",
                "newVersion": "3.5.16",
                "migrateJakarta": True,
            },
            "Upgrade Spring Boot",
            "Upgrade Spring Boot to 3.5.16",
        ),
        (
            "refinery.PrepareJavaFramework",
            {
                "groupId": "org.springframework.boot",
                "artifactId": "spring-boot-dependencies",
                "newVersion": "2.7.18",
                "migrateJakarta": False,
            },
            "Prepare Java Framework",
            "Prepare Java framework with Spring Boot 2.7.18",
        ),
        (
            "refinery.UpgradeBootFamily",
            {"property": "tomcat.version", "newVersion": "10.1.42"},
            "Upgrade Boot Family",
            "Upgrade Boot-managed tomcat.version to 10.1.42",
        ),
        (
            "refinery.UpgradeBootFamily",
            {"property": "netty.version", "newVersion": "4.1.121.Final"},
            None,
            "Upgrade Boot-managed netty.version to 4.1.121.Final",
        ),
        (
            "org.openrewrite.maven.UpgradeDependencyVersion",
            {"groupId": "com.google.guava", "artifactId": "guava", "newVersion": "33.4.8-jre"},
            "Upgrade Dependency Version",
            "Upgrade dependency com.google.guava:guava to 33.4.8-jre",
        ),
        (
            "org.openrewrite.gradle.UpgradeDependencyVersion",
            {"groupId": "com.google.guava", "artifactId": "guava", "newVersion": "33.4.8-jre"},
            None,
            "Upgrade dependency com.google.guava:guava to 33.4.8-jre",
        ),
        (
            "org.openrewrite.maven.UpgradePluginVersion",
            {
                "groupId": "org.apache.maven.plugins",
                "artifactId": "maven-compiler-plugin",
                "newVersion": "3.14.0",
            },
            "Upgrade Plugin Version",
            "Upgrade Maven plugin org.apache.maven.plugins:maven-compiler-plugin to 3.14.0",
        ),
        (
            "org.openrewrite.maven.UpgradeParentVersion",
            {"groupId": "com.example", "artifactId": "parent", "newVersion": "2.0.0"},
            None,
            "Upgrade Maven parent com.example:parent to 2.0.0",
        ),
        (
            "refinery.RelocateMySql",
            {"newVersion": "8.4.0"},
            "Relocate My Sql",
            "Relocate MySQL to com.mysql:mysql-connector-j 8.4.0",
        ),
        ("recipe.one", {}, None, "one"),
        ("refinery.UpgradeBootFamily", {}, "Upgrade Boot Family", "Upgrade Boot Family"),
        ("refinery.UpgradeSpringBoot", {}, "Upgrade Spring Boot", "Upgrade Spring Boot"),
        ("recipe.one", {}, "Java 8 → Java 11", "Java 8 → Java 11"),
        ("recipe.one", {}, "Custom\n  title", "Custom title"),
        (
            "org.openrewrite.java.UseStaticImport",
            {"methodPattern": "org.mockito.Mockito mock(..)"},
            "Use Static Import",
            "Use Static Import",
        ),
    ],
)
def test_checkpoint_history_identifies_upgrade_target(
    tmp_path: Path,
    recipe: str,
    options: dict[str, str | int | bool],
    title: str | None,
    subject: str,
) -> None:
    initialize(tmp_path)
    manager = GitWorktreeManager(tmp_path, Path(".refinery"), "run1", "plan1")
    workspace = manager.create_step(1, manager.start())
    (workspace.path / "app.txt").write_text("upgraded\n")
    step = recommendation(recipe).model_copy(update={"options": options})

    checkpoint = manager.checkpoint(workspace, 1, step, result(), result(), title)

    assert git(tmp_path, "log", "-1", "--format=%s", checkpoint).strip() == f"Refinery: {subject}"
    body = git(tmp_path, "log", "-1", "--format=%b", checkpoint)
    assert f"Recipe: {recipe}" in body
    assert "Test recipe." in body
    for key, value in options.items():
        assert f"{key}: {str(value).lower() if isinstance(value, bool) else value}" in body


def test_checkpoint_without_changes_preserves_existing_revision(tmp_path: Path) -> None:
    initialize(tmp_path)
    manager = GitWorktreeManager(tmp_path, Path(".refinery"), "run1", "plan1")
    starting = manager.start()
    workspace = manager.create_step(1, starting)
    step = recommendation("refinery.UpgradeBootFamily").model_copy(
        update={"options": {"property": "tomcat.version", "newVersion": "10.1.42"}}
    )

    assert (
        manager.checkpoint(workspace, 1, step, result(), result(), "Upgrade Boot Family")
        == starting
    )
    assert git(workspace.path, "rev-parse", "HEAD").strip() == starting
