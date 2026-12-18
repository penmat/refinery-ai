"""Disk-backed source transactions for agents that edit a worktree directly."""

from __future__ import annotations

import contextlib
import difflib
import hashlib
import os
import shutil
import stat
import subprocess
import tempfile
from itertools import chain
from pathlib import Path

MAX_DIFF_FILE_BYTES = 1024 * 1024

EXCLUDED = {".git", "target", "build", ".gradle", ".refinery", ".codegraph", "graphify-out"}


def _walk_error(error: OSError) -> None:
    raise error


def _entries(root: Path, *, read_contents: bool = True) -> dict[Path, tuple[int, str]]:
    entries: dict[Path, tuple[int, str]] = {}
    for parent, directories, files in os.walk(root, followlinks=False, onerror=_walk_error):
        directories[:] = [name for name in directories if name not in EXCLUDED]
        for name in [*directories, *files]:
            if name in EXCLUDED:
                continue
            path = Path(parent) / name
            mode = path.lstat().st_mode
            if stat.S_ISLNK(mode):
                value = os.readlink(path)
            elif not read_contents:
                if stat.S_ISDIR(mode):
                    path.chmod(stat.S_IMODE(mode) | 0o700)
                value = ""
            elif stat.S_ISREG(mode):
                with path.open("rb") as source:
                    value = hashlib.file_digest(source, "sha256").hexdigest()
            elif stat.S_ISDIR(mode):
                value = ""
            else:
                raise ValueError(f"Unsupported source file type: {path}")
            entries[path.relative_to(root)] = (mode, value)
    return entries


class RepairSnapshot:
    """Preserve source bytes, links, modes and Git state before one attempt."""

    def __init__(self, repository: Path, *, for_review: bool = False) -> None:
        self.repository = repository.resolve()
        self.root_mode = self.repository.stat().st_mode
        self.storage = tempfile.TemporaryDirectory(prefix="refinery-repair-")
        self.backup = Path(self.storage.name)
        self.entries = _entries(self.repository)
        for relative, (mode, _) in self.entries.items():
            source, target = self.repository / relative, self.backup / relative
            target.parent.mkdir(parents=True, exist_ok=True)
            if stat.S_ISLNK(mode):
                target.symlink_to(os.readlink(source))
            elif stat.S_ISDIR(mode):
                target.mkdir(exist_ok=True)
            else:
                shutil.copy2(source, target)
        self.head_path = Path(
            self._git("rev-parse", "--path-format=absolute", "--git-path", "HEAD")
        )
        self.index_path = Path(
            self._git("rev-parse", "--path-format=absolute", "--git-path", "index")
        )
        self.head = self.head_path.read_bytes()
        self.revision = self._git("rev-parse", "HEAD")
        self.index = self.index_path.read_bytes() if self.index_path.exists() else None
        self.staged = self._git("ls-files", "--stage", "-z")
        self.review_paths: set[Path] | None = None
        if for_review:
            with contextlib.suppress(OSError, subprocess.SubprocessError):
                self.review_paths = self._source_paths()

    @classmethod
    def capture(cls, repository: Path, *, for_review: bool = False) -> RepairSnapshot:
        return cls(repository, for_review=for_review)

    def _git(self, *arguments: str) -> str:
        return subprocess.check_output(
            ["git", "-C", str(self.repository), *arguments], text=True
        ).strip()

    def git_state_changed(self) -> bool:
        return (
            self.head_path.read_bytes() != self.head
            or self._git("rev-parse", "HEAD") != self.revision
            or self._git("ls-files", "--stage", "-z") != self.staged
        )

    def changed(self) -> bool:
        return _entries(self.repository) != self.entries

    def _source_paths(self) -> set[Path]:
        names = subprocess.check_output(
            [
                "git",
                "-C",
                str(self.repository),
                "ls-files",
                "-z",
                "--cached",
                "--others",
                "--exclude-standard",
            ]
        )
        return {Path(os.fsdecode(name)) for name in names.split(b"\0") if name}

    def source_diff(self, limit: int) -> str:
        """Describe changed source relative to this snapshot, within the prompt budget."""
        if self.review_paths is None:
            raise ValueError("Snapshot does not have a review baseline")
        current = _entries(self.repository)
        paths = self._source_paths()
        deleted = self.review_paths - current.keys()
        parts: list[str] = []
        remaining = limit
        for path in sorted(paths | deleted):
            before = self.entries.get(path)
            after = current.get(path)
            if before == after:
                continue
            if (before is None or stat.S_ISDIR(before[0])) and (
                after is None or stat.S_ISDIR(after[0])
            ):
                continue

            def content(file: Path, entry: tuple[int, str] | None) -> str:
                if entry is None or stat.S_ISDIR(entry[0]):
                    return ""
                if stat.S_ISLNK(entry[0]):
                    return f"Symbolic link to {entry[1]}\n"
                with file.open("rb") as stream:
                    data = stream.read(MAX_DIFF_FILE_BYTES + 1)
                if len(data) > MAX_DIFF_FILE_BYTES or b"\0" in data:
                    return f"Binary or large file ({entry[1]})\n"
                return data.decode("utf-8", errors="replace")

            diff = difflib.unified_diff(
                content(self.backup / path, before).splitlines(keepends=True),
                content(self.repository / path, after).splitlines(keepends=True),
                "/dev/null" if before is None else f"a/{path}",
                "/dev/null" if after is None else f"b/{path}",
            )
            metadata = (
                f"Added {path}"
                if before is None
                else f"Deleted {path}"
                if after is None
                else f"Mode changed for {path}: {before[0]:o} -> {after[0]:o}"
                if before[0] != after[0]
                else ""
            )
            for line in chain([metadata] if metadata else [], diff):
                if len(line) + 1 > remaining:
                    return "".join([*parts, "Repair diff truncated.\n"])
                parts.append(line if line.endswith("\n") else line + "\n")
                remaining -= len(parts[-1])
                if line.startswith(("+", "-", " ")) and not line.endswith("\n"):
                    marker = "\\ No newline at end of file\n"
                    if len(marker) > remaining:
                        return "".join([*parts, "Repair diff truncated.\n"])
                    parts.append(marker)
                    remaining -= len(marker)
        return "".join(parts)

    def restore(self) -> None:
        self.repository.chmod(stat.S_IMODE(self.root_mode) | 0o700)
        # Enumerate structure only: agent-created pipes or unreadable files must
        # never prevent us restoring the known-good bytes from our snapshot.
        current = _entries(self.repository, read_contents=False)
        # Remove children first, without traversing a link at any level.
        for relative in sorted(current, key=lambda path: len(path.parts), reverse=True):
            path = self.repository / relative
            mode = current[relative][0]
            previous = self.entries.get(relative)
            if stat.S_ISDIR(mode):
                if previous is None or not stat.S_ISDIR(previous[0]):
                    shutil.rmtree(path)
            elif previous != current[relative]:
                path.unlink()
        for relative, (mode, _) in sorted(
            self.entries.items(), key=lambda item: len(item[0].parts)
        ):
            path = self.repository / relative
            if stat.S_ISDIR(mode):
                path.mkdir(exist_ok=True)
            elif not path.exists() and not path.is_symlink():
                if stat.S_ISLNK(mode):
                    path.symlink_to(os.readlink(self.backup / relative))
                else:
                    shutil.copy2(self.backup / relative, path)
        for relative, (mode, _) in self.entries.items():
            if stat.S_ISDIR(mode):
                (self.repository / relative).chmod(stat.S_IMODE(mode))
        self.repository.chmod(stat.S_IMODE(self.root_mode))
        # HEAD may be symbolic in callers other than migration's detached worktrees.
        if self.head.startswith(b"ref: "):
            ref = self.head.decode().strip().removeprefix("ref: ")
            self._git("update-ref", ref, self.revision)
        self.head_path.write_bytes(self.head)
        if self.index is None:
            self.index_path.unlink(missing_ok=True)
        else:
            self.index_path.write_bytes(self.index)

    def close(self) -> None:
        self.storage.cleanup()
