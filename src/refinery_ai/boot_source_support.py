"""Validate bounded source compatibility changes selected by a saved Boot plan."""

from pathlib import Path


def prepare_boot_source_edits(
    root: Path, options: dict[str, str | int | bool], *, after_rewrite: bool = False
) -> dict[Path, str]:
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
    if options.get("preserveLegacyH2Keywords") or options.get("deferLegacyDriveContext"):
        from refinery_ai.legacy_drive_bootstrap_support import (
            CONTEXT,
            SERVICE,
            prepare_legacy_drive_bootstrap_edits,
        )

        if not all((root / path).is_file() for path in (SERVICE, CONTEXT)):
            raise ValueError("Saved legacy drive bootstrap source owners are missing")
        drive_changes = prepare_legacy_drive_bootstrap_edits(
            root,
            after_rewrite=after_rewrite,
            h2_version=str(options["h2Version"]),
            boot_version=str(options["newVersion"]),
        )
        if drive_changes.keys() & changes.keys():
            raise ValueError("Boot compatibility changes have overlapping source owners")
        changes.update(drive_changes)
    if options.get("preserveLegacyWebDavMethods"):
        from refinery_ai.legacy_webdav_support import prepare_legacy_webdav_edits

        dav_changes = prepare_legacy_webdav_edits(root, after_rewrite=after_rewrite)
        if dav_changes.keys() & changes.keys():
            raise ValueError("Boot compatibility changes have overlapping source owners")
        changes.update(dav_changes)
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
