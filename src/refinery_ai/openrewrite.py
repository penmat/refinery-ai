"""Review-gated OpenRewrite command adapter."""

from __future__ import annotations

import tempfile
from pathlib import Path
from typing import Any

import yaml  # type: ignore[import-untyped]

from refinery_ai.build_tools import build_directory, maven_command_prefix
from refinery_ai.migration_contracts import MigrationCapabilityError
from refinery_ai.models import BuildSystem, DiscoverySnapshot, VerificationResult
from refinery_ai.verification import verify


class OpenRewriteAdapter:
    """Construct and run allowlisted OpenRewrite commands."""

    MAVEN_PLUGIN = "org.openrewrite.maven:rewrite-maven-plugin:6.46.1:dryRun"
    JAVA_RECIPE_ARTIFACT = "org.openrewrite.recipe:rewrite-migrate-java:3.42.1"

    def __init__(self, allowed_recipes: frozenset[str] | None = None) -> None:
        self.allowed_recipes = allowed_recipes or frozenset(
            {
                "org.openrewrite.java.migrate.UpgradeToJava8",
                "org.openrewrite.java.migrate.UpgradeToJava11",
                "org.openrewrite.java.migrate.UpgradeToJava17",
                "org.openrewrite.java.migrate.UpgradeToJava21",
            }
        )

    def dry_run(
        self,
        snapshot: DiscoverySnapshot,
        recipe: str,
        *,
        timeout: int = 900,
        environment: dict[str, str] | None = None,
    ) -> VerificationResult:
        if recipe not in self.allowed_recipes:
            raise ValueError(f"Recipe is not allowlisted: {recipe}")
        command = self._command(snapshot, recipe)
        return verify(
            self._working_directory(snapshot),
            command,
            timeout=timeout,
            environment=environment,
        )

    def run(
        self,
        snapshot: DiscoverySnapshot,
        recipe: str,
        *,
        apply: bool = False,
        timeout: int = 900,
        recipe_artifact: str | None = None,
        environment: dict[str, str] | None = None,
        options: dict[str, str | int | bool] | None = None,
        recipe_lock: dict[str, Any] | None = None,
        documentation: dict[str, Any] | None = None,
    ) -> VerificationResult:
        """Run a recipe in preview mode unless applying was explicitly requested."""

        if recipe not in self.allowed_recipes:
            raise ValueError(f"Recipe is not allowlisted: {recipe}")
        if documentation is not None:
            from refinery_ai.documentation_support import (
                DocumentationPlan,
                prepare_documentation_edits,
            )
            from refinery_ai.modernization.transformations import validate_options

            saved = DocumentationPlan.model_validate(documentation)
            if recipe != "refinery.UpgradeSpringBoot" or recipe_lock is not None:
                raise ValueError("Documentation migration requires the bounded Boot wrapper")
            validate_options(recipe, options or {})
            if (options or {}).get("newVersion") != saved.target_boot:
                raise ValueError("Documentation target differs from the Boot target")
            root = snapshot.repository
            prepare_documentation_edits(root, documentation)  # fail before invoking OpenRewrite
            result = self.run(
                snapshot,
                recipe,
                apply=apply,
                timeout=timeout,
                recipe_artifact=recipe_artifact,
                environment=environment,
                options=options,
            )
            if not result.green or not apply:
                return result
            try:
                changes = prepare_documentation_edits(
                    root,
                    documentation,
                    after_rewrite=True,
                    migrate_jakarta=bool((options or {}).get("migrateJakarta")),
                )
            except MigrationCapabilityError:
                raise
            except (ValueError, OSError) as error:
                return result.model_copy(update={"exit_code": 1, "stderr": str(error)})
            originals = {path: path.read_text() for path in changes}
            try:
                for path, content in changes.items():
                    path.write_text(content)
            except OSError:
                for path, content in originals.items():
                    path.write_text(content)
                raise
            return result.model_copy(
                update={"stdout": result.stdout + "\nApplied saved MVC documentation migration"}
            )
        if recipe_lock is not None:
            from refinery_ai.recipes.locking import LockedRecipe

            locked = LockedRecipe.model_validate(recipe_lock)
            if locked.original_recipe != recipe or options:
                raise ValueError("Frozen recipe does not match the saved transformation")
            with tempfile.TemporaryDirectory(prefix="refinery-locked-") as directory:
                config = Path(directory) / "rewrite.yml"
                config.write_text(yaml.safe_dump_all(locked.documents))
                command = self._command(
                    snapshot, locked.active_recipe, apply=apply, recipe_artifact=recipe_artifact
                )
                command.append(f"-Drewrite.configLocation={config}")
                return verify(
                    self._working_directory(snapshot),
                    command,
                    timeout=timeout,
                    environment=environment,
                )
        if options:
            from refinery_ai.boot_source_support import (
                apply_boot_source_edits,
                prepare_boot_source_edits,
            )
            from refinery_ai.modernization.transformations import recipe_entries, validate_options

            validate_options(recipe, options)
            prepare_boot_source_edits(snapshot.repository, options)
            with tempfile.TemporaryDirectory(prefix="refinery-recipe-") as directory:
                config = Path(directory) / "rewrite.yml"
                wrapper = "refinery.generated.DependencyUpgrade"
                config.write_text(
                    yaml.safe_dump(
                        {
                            "type": "specs.openrewrite.org/v1beta/recipe",
                            "name": wrapper,
                            "displayName": "Pinned dependency upgrade",
                            "description": "Apply one saved dependency target.",
                            "recipeList": recipe_entries(recipe, options),
                        }
                    )
                )
                command = self._command(
                    snapshot, wrapper, apply=apply, recipe_artifact=recipe_artifact
                )
                command.append(f"-Drewrite.configLocation={config}")
                result = verify(
                    self._working_directory(snapshot),
                    command,
                    timeout=timeout,
                    environment=environment,
                )
                if result.green and apply:
                    try:
                        changes = prepare_boot_source_edits(
                            snapshot.repository, options, after_rewrite=True
                        )
                        apply_boot_source_edits(changes)
                        if changes:
                            result = result.model_copy(
                                update={
                                    "stdout": result.stdout
                                    + "\nApplied saved Boot source compatibility edits"
                                }
                            )
                    except MigrationCapabilityError:
                        raise
                    except (ValueError, OSError) as error:
                        return result.model_copy(update={"exit_code": 1, "stderr": str(error)})
                return result
        command = self._command(snapshot, recipe, apply=apply, recipe_artifact=recipe_artifact)
        return verify(
            self._working_directory(snapshot),
            command,
            timeout=timeout,
            environment=environment,
        )

    @staticmethod
    def _working_directory(snapshot: DiscoverySnapshot) -> Path:
        return snapshot.repository / build_directory(snapshot.build_files)

    @staticmethod
    def _command(
        snapshot: DiscoverySnapshot,
        recipe: str,
        *,
        apply: bool = False,
        recipe_artifact: str | None = None,
    ) -> list[str]:
        root = OpenRewriteAdapter._working_directory(snapshot)
        if snapshot.build_system is BuildSystem.MAVEN:
            goal = OpenRewriteAdapter.MAVEN_PLUGIN
            if apply:
                goal = goal.removesuffix(":dryRun") + ":run"
            return [
                *maven_command_prefix(root),
                "-U",
                goal,
                "-Drewrite.recipeArtifactCoordinates="
                f"{recipe_artifact or OpenRewriteAdapter.JAVA_RECIPE_ARTIFACT}",
                f"-Drewrite.activeRecipes={recipe}",
                "-Drewrite.exportDatatables=true",
            ]
        if snapshot.build_system is BuildSystem.GRADLE:
            executable = "./gradlew" if (root / "gradlew").exists() else "gradle"
            task = "rewriteRun" if apply else "rewriteDryRun"
            return [executable, task, f"-Drewrite.activeRecipe={recipe}"]
        raise ValueError("OpenRewrite requires a Maven or Gradle repository")
