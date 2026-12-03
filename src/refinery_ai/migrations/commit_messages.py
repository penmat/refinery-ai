"""Deterministic checkpoint messages from the executed migration plan."""

from refinery_ai.models import RecipeRecommendation

_COORDINATE_UPGRADES = {
    "org.openrewrite.maven.UpgradeDependencyVersion": "dependency",
    "org.openrewrite.gradle.UpgradeDependencyVersion": "dependency",
    "org.openrewrite.maven.UpgradeParentVersion": "Maven parent",
    "org.openrewrite.maven.UpgradePluginVersion": "Maven plugin",
}


def format_commit_message(step: RecipeRecommendation, title: str | None = None) -> str:
    """Describe the step's target without guessing previous or resolved versions."""

    subject = title or step.recipe.rsplit(".", maxsplit=1)[-1]
    version = step.options.get("newVersion")
    if version:
        if step.recipe == "refinery.UpgradeSpringBoot":
            subject = f"Upgrade Spring Boot to {version}"
        elif step.recipe == "refinery.PrepareJavaFramework":
            subject = f"Prepare Java framework with Spring Boot {version}"
        elif step.recipe == "refinery.UpgradeBootFamily" and step.options.get("property"):
            subject = f"Upgrade Boot-managed {step.options['property']} to {version}"
        elif step.recipe == "refinery.RelocateMySql":
            subject = f"Relocate MySQL to com.mysql:mysql-connector-j {version}"
        elif step.recipe in _COORDINATE_UPGRADES:
            group, artifact = step.options.get("groupId"), step.options.get("artifactId")
            if group and artifact:
                subject = (
                    f"Upgrade {_COORDINATE_UPGRADES[step.recipe]} {group}:{artifact} to {version}"
                )

    lines = [f"Refinery: {' '.join(subject.split())}", "", f"Recipe: {step.recipe}"]
    if step.reason.strip():
        lines.extend(["", step.reason.strip()])
    if step.options:
        lines.extend(["", "Options:"])
        for key, value in sorted(step.options.items()):
            rendered = str(value).lower() if isinstance(value, bool) else str(value)
            lines.append(f"- {key}: {rendered}")
    return "\n".join(lines)
