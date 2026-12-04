"""Check migration input boundaries before classifying unsupported source semantics."""

from pathlib import Path

_IGNORED = {".git", ".refinery", "target", "build", ".venv", "node_modules"}


def source_paths(root: Path) -> list[Path]:
    paths = []
    for path in sorted(root.rglob("*")):
        if _IGNORED.intersection(path.relative_to(root).parts):
            continue
        if path.is_symlink() or not path.resolve().is_relative_to(root.resolve()):
            raise ValueError("Migration source path escapes repository or is symlinked")
        if path.is_file():
            paths.append(path)
    return paths


def validate_source_paths(root: Path) -> None:
    source_paths(root)
