"""Shared human-readable migration descriptions for recorded monitor events."""

from collections.abc import Iterable

from refinery_ai.migrations.labels import migration_display_name
from refinery_ai.models import RecipeRecommendation
from refinery_ai.monitor.models import PlannedMigration


def describe_migrations(recipes: Iterable[str | RecipeRecommendation]) -> list[PlannedMigration]:
    return [
        PlannedMigration(
            recipe=recipe if isinstance(recipe, str) else recipe.recipe,
            name=migration_display_name(recipe),
        )
        for recipe in recipes
    ]
