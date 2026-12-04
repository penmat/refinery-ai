"""Validate bounded source compatibility changes selected by a saved Boot plan."""

from pathlib import Path

RETIRED_BOOT_OPTIONS = frozenset(
    {
        "preserveLegacyH2Keywords",
        "deferLegacyDriveContext",
        "preserveLegacyWebDavMethods",
        "h2Version",
        "saTokenVersion",
    }
)


def reject_retired_boot_options(options: dict[str, str | int | bool]) -> None:
    if RETIRED_BOOT_OPTIONS.intersection(options):
        raise ValueError(
            "Saved plan uses retired application-specific migration options. "
            "Replan this migration to discover capability gaps and verification checks."
        )


def prepare_boot_source_edits(
    root: Path, options: dict[str, str | int | bool], *, after_rewrite: bool = False
) -> dict[Path, str]:
    reject_retired_boot_options(options)
    changes: dict[Path, str] = {}
    if options.get("migrateLegacyGoogleSso"):
        from refinery_ai.oauth2_support import prepare_oauth2_edits

        changes.update(prepare_oauth2_edits(root))
    if options.get("preserveLegacyHibernateSequence"):
        from refinery_ai.hibernate_sequence_support import prepare_hibernate_sequence_edits

        sequence_changes = prepare_hibernate_sequence_edits(root)
        if sequence_changes.keys() & changes.keys():
            raise ValueError("Boot compatibility changes have overlapping source owners")
        changes.update(sequence_changes)
    return changes


def apply_boot_source_edits(changes: dict[Path, str]) -> None:
    originals = {path: path.read_text() if path.exists() else None for path in changes}
    try:
        for path, content in changes.items():
            path.write_text(content)
    except OSError:
        for path, original in originals.items():
            if original is None:
                path.unlink(missing_ok=True)
            else:
                path.write_text(original)
        raise
