"""Deterministic checkpoint messages from the executed migration plan."""

from refinery_ai.migrations.labels import migration_display_name
from refinery_ai.models import RecipeRecommendation


def format_commit_message(step: RecipeRecommendation, title: str | None = None) -> str:
    """Describe the step's target without guessing previous or resolved versions."""

    subject = migration_display_name(step, title=title or step.recipe.rsplit(".", maxsplit=1)[-1])

    lines = [f"Refinery: {subject}", "", f"Recipe: {step.recipe}"]
    if step.reason.strip():
        lines.extend(["", step.reason.strip()])
    if step.options:
        lines.extend(["", "Options:"])
        for key, value in sorted(step.options.items()):
            rendered = str(value).lower() if isinstance(value, bool) else str(value)
            lines.append(f"- {key}: {rendered}")
    return "\n".join(lines)
