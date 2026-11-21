import subprocess
from pathlib import Path

import pytest

from refinery_ai.models import BuildSystem, DiscoverySnapshot
from refinery_ai.openrewrite import OpenRewriteAdapter


def test_builds_non_executable_maven_wrapper_dry_run_command(tmp_path: Path) -> None:
    (tmp_path / "mvnw").touch()
    snapshot = DiscoverySnapshot(repository=tmp_path, build_system=BuildSystem.MAVEN)
    command = OpenRewriteAdapter._command(snapshot, "org.openrewrite.java.migrate.UpgradeToJava17")
    assert command[:2] == ["sh", "./mvnw"]
    assert any("dryRun" in argument for argument in command)
    assert any("rewrite-migrate-java" in argument for argument in command)


def test_rejects_unknown_build_system(tmp_path: Path) -> None:
    snapshot = DiscoverySnapshot(repository=tmp_path, build_system=BuildSystem.UNKNOWN)
    with pytest.raises(ValueError, match="Maven or Gradle"):
        OpenRewriteAdapter._command(snapshot, "recipe")


def test_builds_apply_commands(tmp_path: Path) -> None:
    maven = DiscoverySnapshot(repository=tmp_path, build_system=BuildSystem.MAVEN)
    gradle = DiscoverySnapshot(repository=tmp_path, build_system=BuildSystem.GRADLE)

    assert any(
        argument.endswith(":run")
        for argument in OpenRewriteAdapter._command(maven, "recipe", apply=True)
    )
    assert OpenRewriteAdapter._command(gradle, "recipe", apply=True)[1] == "rewriteRun"


def test_uses_recipe_specific_artifact(tmp_path: Path) -> None:
    snapshot = DiscoverySnapshot(repository=tmp_path, build_system=BuildSystem.MAVEN)
    command = OpenRewriteAdapter._command(
        snapshot,
        "org.openrewrite.java.springdoc.SpringFoxToSpringDoc",
        recipe_artifact="org.openrewrite.recipe:rewrite-spring:6.37.1",
    )

    assert any("rewrite-spring:6.37.1" in argument for argument in command)


def test_nested_maven_project_runs_openrewrite_from_its_build_root(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    backend = tmp_path / "backend"
    backend.mkdir()
    (backend / "pom.xml").touch()
    snapshot = DiscoverySnapshot(
        repository=tmp_path,
        build_system=BuildSystem.MAVEN,
        build_files=[Path("backend/pom.xml")],
    )
    working_directories: list[Path] = []

    def run(command: list[str], **kwargs: object) -> subprocess.CompletedProcess[str]:
        working_directories.append(Path(str(kwargs["cwd"])))
        return subprocess.CompletedProcess(command, 0, "", "")

    monkeypatch.setattr(subprocess, "run", run)

    result = OpenRewriteAdapter(allowed_recipes=frozenset({"recipe"})).run(
        snapshot, "recipe", apply=True
    )

    assert result.green
    assert working_directories == [backend]


def test_executes_frozen_recipe_configuration(tmp_path, monkeypatch):
    import yaml

    lock = {
        "original_recipe": "org.openrewrite.java.migrate.UpgradeToJava21",
        "active_recipe": "refinery.locked.Java21",
        "documents": [
            {
                "type": "specs.openrewrite.org/v1beta/recipe",
                "name": "refinery.locked.Java21",
                "displayName": "Locked Java 21",
                "description": "Saved recipe.",
                "recipeList": [
                    {
                        "org.openrewrite.maven.UpgradePluginVersion": {
                            "groupId": "org.jacoco",
                            "artifactId": "jacoco-maven-plugin",
                            "newVersion": "0.8.11",
                        }
                    }
                ],
            }
        ],
        "selections": [],
    }

    def run(command, **kwargs):
        config = Path(
            next(a.split("=", 1)[1] for a in command if a.startswith("-Drewrite.configLocation="))
        )
        assert list(yaml.safe_load_all(config.read_text())) == lock["documents"]
        assert "-Drewrite.activeRecipes=refinery.locked.Java21" in command
        return subprocess.CompletedProcess(command, 0, "", "")

    monkeypatch.setattr(subprocess, "run", run)
    result = OpenRewriteAdapter().run(
        DiscoverySnapshot(repository=tmp_path, build_system=BuildSystem.MAVEN),
        lock["original_recipe"],
        apply=True,
        recipe_lock=lock,
    )
    assert result.green
