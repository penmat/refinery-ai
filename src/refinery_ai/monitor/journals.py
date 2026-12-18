"""Confined, incremental readers for independently written run journals."""

from __future__ import annotations

import os
import re
import stat
from pathlib import Path
from typing import Literal

from pydantic import ValidationError

from refinery_ai.migrations.run_store import safe_owned_path, safe_state_root
from refinery_ai.monitor.findings import MAX_REPORT_BYTES, RunFindingsReport
from refinery_ai.monitor.history import migration_history
from refinery_ai.monitor.models import GraphTopology, MonitorEvent, RunSnapshot, RunSummary
from refinery_ai.monitor.topology import current_topology

MAX_LINE = 1024 * 1024


def validate_run_id(run_id: str) -> None:
    if not re.fullmatch(r"[a-f0-9]{32}", run_id):
        raise ValueError("Invalid run ID")


class JournalTail:
    """Read only newline-committed records, in bounded batches."""

    def __init__(self, path: Path, run_id: str) -> None:
        validate_run_id(run_id)
        self.path = path
        self.run_id = run_id
        self.offset = 0
        self.sequence = 0
        self.identity: tuple[int, int] | None = None
        self.previous_size = 0
        self.error: ValueError | None = None

    def read_batch(self, limit: int = 256) -> list[MonitorEvent]:
        if self.error is not None:
            raise self.error
        if limit < 1 or limit > 256:
            raise ValueError("Batch size must be between 1 and 256")
        if self.path.is_symlink() or any(p.is_symlink() for p in self.path.parents):
            raise ValueError("Journal path must not contain symlinks")
        descriptor = os.open(self.path, os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0))
        events: list[MonitorEvent] = []
        with os.fdopen(descriptor, "rb") as stream:
            stat = os.fstat(stream.fileno())
            identity = (stat.st_dev, stat.st_ino)
            if self.identity is not None and (
                identity != self.identity or stat.st_size < self.previous_size
            ):
                raise ValueError("Journal changed: reload the run")
            self.identity = identity
            self.previous_size = stat.st_size
            stream.seek(self.offset)
            for _ in range(limit):
                line = stream.readline(MAX_LINE + 1)
                try:
                    if len(line) > MAX_LINE:
                        raise ValueError("Journal record exceeds 1 MiB")
                    if not line.endswith(b"\n"):
                        break
                    try:
                        event = MonitorEvent.model_validate_json(line)
                    except ValidationError as error:
                        raise ValueError("Malformed record or unsupported event schema") from error
                    if event.run_id != self.run_id or event.sequence != self.sequence + 1:
                        raise ValueError("Invalid journal identity or sequence")
                except ValueError as error:
                    if not events:
                        raise
                    self.error = error
                    break
                self.sequence = event.sequence
                self.offset = stream.tell()
                events.append(event)
        return events


class JournalCatalog:
    def __init__(self, repository: Path, state_directory: Path) -> None:
        self.state_root = safe_state_root(repository, state_directory)
        self.root_identity: tuple[int, int] | None = None
        self.discovery_diagnostics: list[str] = []
        self._validate_root()

    def _validate_root(self) -> None:
        if self.state_root.resolve() != self.state_root or self.state_root.is_symlink():
            raise ValueError("State root or ancestor changed to a symlink")
        if self.state_root.exists():
            stat = self.state_root.stat()
            identity = (stat.st_dev, stat.st_ino)
            if self.root_identity is not None and identity != self.root_identity:
                raise ValueError("State root changed; restart the monitor")
            self.root_identity = identity

    def _owned(self, relative: str) -> Path:
        self._validate_root()
        return safe_owned_path(self.state_root, relative)

    def _metadata(self, run_id: str) -> bytes:
        return self._read_metadata("monitor-topologies", f"{run_id}.json")

    def _read_metadata(
        self, directory: str | None, filename: str, max_bytes: int = MAX_LINE
    ) -> bytes:
        path = self._owned(str(Path(directory or ".") / filename))
        if os.name != "posix":
            with path.open("rb") as stream:
                data = stream.read(max_bytes + 1)
                if len(data) > max_bytes:
                    raise ValueError("Monitor metadata exceeds size limit")
                return data
        # Anchor every component to a checked directory descriptor so a rename
        # between validation and reading cannot redirect the metadata read.
        root_fd = os.open(self.state_root, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
        try:
            root_stat = os.fstat(root_fd)
            if (root_stat.st_dev, root_stat.st_ino) != self.root_identity:
                raise ValueError("State root changed")
            directory_fd = os.open(
                directory or ".", os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW, dir_fd=root_fd
            )
            try:
                file_fd = os.open(
                    filename, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK, dir_fd=directory_fd
                )
                with os.fdopen(file_fd, "rb") as stream:
                    if not stat.S_ISREG(os.fstat(stream.fileno()).st_mode):
                        raise ValueError("Monitor metadata must be a regular file")
                    data = stream.read(max_bytes + 1)
                    if len(data) > max_bytes:
                        raise ValueError("Monitor metadata exceeds size limit")
                    return data
            finally:
                os.close(directory_fd)
        finally:
            os.close(root_fd)

    def project_summary_artifact(self) -> tuple[float, str] | None:
        candidates = []
        for filename in ("summary.md", "summary.json"):
            try:
                details = self._owned(filename).stat()
                if stat.S_ISREG(details.st_mode):
                    candidates.append((details.st_mtime, filename))
            except (OSError, ValueError):
                continue
        return max(candidates, default=None)

    def project_summary(self) -> tuple[str, float]:
        from refinery_ai.summary.models import ProjectSummary
        from refinery_ai.summary.reporting import summary_markdown

        artifact = self.project_summary_artifact()
        if artifact is None:
            raise FileNotFoundError("No saved project summary")
        saved_at, filename = artifact
        data = self._read_metadata(None, filename, MAX_REPORT_BYTES)
        if filename == "summary.json":
            summary = ProjectSummary.model_validate_json(data)
            markdown = summary_markdown(summary)
        else:
            markdown = data.decode("utf-8")
        if not markdown.strip():
            raise ValueError("Empty project summary")
        return markdown, saved_at

    def findings(self, run_id: str, generation: int) -> RunFindingsReport:
        validate_run_id(run_id)
        if generation < 0:
            raise ValueError("Invalid generation")
        report = RunFindingsReport.model_validate_json(
            self._read_metadata("monitor-findings", f"{run_id}-{generation}.json", MAX_REPORT_BYTES)
        )
        if report.run_id != run_id or report.generation != generation:
            raise ValueError("Findings report identity does not match")
        return report

    def journal(self, run_id: str) -> tuple[Path, Literal["profile", "migration", "modernization"]]:
        validate_run_id(run_id)
        self._validate_root()
        errors: list[ValueError] = []
        matches: list[tuple[Path, Literal["profile", "migration", "modernization"]]] = []
        for kind in ("profile", "migration", "modernization"):
            try:
                path = self._owned(f"{kind}-events/{run_id}.jsonl")
                if path.is_file():
                    matches.append((path, kind))
            except ValueError as error:
                errors.append(error)
        if not matches and errors:
            raise ValueError("Run journal or directory is an unsafe symlink") from errors[0]
        if len(matches) != 1:
            raise FileNotFoundError("Run not found or ambiguous")
        return matches[0]

    def list_runs(self) -> list[RunSummary]:
        ids: set[str] = set()
        self.discovery_diagnostics = []
        for kind in ("profile", "migration", "modernization"):
            try:
                directory = self._owned(f"{kind}-events")
                if directory.is_dir():
                    ids.update(
                        p.stem
                        for p in directory.glob("*.jsonl")
                        if re.fullmatch(r"[a-f0-9]{32}", p.stem)
                    )
            except (OSError, ValueError):
                self.discovery_diagnostics.append(
                    f"Cannot read {kind} journal directory; unsafe or unavailable"
                )
        results: list[RunSummary] = []
        for run_id in ids:
            try:
                results.append(self.snapshot(run_id).run)
            except (OSError, ValueError):
                results.append(
                    RunSummary(
                        run_id=run_id,
                        kind="migration",
                        diagnostics=["Run journal is unavailable or unsafe"],
                    )
                )
        return sorted(results, key=lambda r: r.last_seen or "", reverse=True)

    def snapshot(self, run_id: str) -> RunSnapshot:
        path, kind = self.journal(run_id)
        tail = JournalTail(path, run_id)
        events: list[MonitorEvent] = []
        diagnostics: list[str] = []
        while True:
            try:
                batch = tail.read_batch()
            except (OSError, ValueError) as error:
                diagnostics.append(str(error))
                break
            events.extend(batch)
            if len(batch) < 256 and tail.error is None:
                break
        topology = current_topology(kind)
        try:
            candidate = GraphTopology.model_validate_json(self._metadata(run_id))
            if candidate.kind != kind:
                raise ValueError("Topology kind does not match run")
            if (
                kind == "modernization"
                and all(node.id != "verify" for node in candidate.nodes)
                and any(event.phase == "verify" for event in events)
            ):
                diagnostics.append(
                    "Run resumed with a verification step; showing current workflow definition"
                )
            else:
                topology = candidate
        except FileNotFoundError:
            pass  # Legacy journal without saved topology.
        except (OSError, ValueError):
            diagnostics.append("Recorded topology unavailable; showing current definition")
        first = events[0] if events else None
        last = events[-1] if events else None
        terminal = next(
            (
                e
                for e in reversed(events)
                if e.phase in ("run", "finish_run")
                and e.lifecycle == "completed"
                and last is not None
                and e.generation == last.generation
            ),
            None,
        )
        status = (terminal.outcome or "unknown") if terminal else "unknown"
        if terminal is None and last is not None and last.lifecycle in ("failed", "cancelled"):
            status = last.lifecycle
        inputs = [e.input_tokens for e in events if e.input_tokens is not None]
        outputs = [e.output_tokens for e in events if e.output_tokens is not None]
        parent = next(
            (e for e in reversed(events) if e.parent_run_id and e.parent_execution_id),
            first,
        )
        current_step = next(
            (
                e
                for e in reversed(events)
                if e.recipe
                and last is not None
                and e.generation == last.generation
                and e.step is not None
                and e.lifecycle != "usage"
                and e.phase
                in (
                    "prepare_step",
                    "execute_recipe",
                    "verify_candidate",
                    "select_repair",
                    "repair",
                    "evaluate_repair",
                    "review",
                    "repair_review_findings",
                    "checkpoint_step",
                    "record_step_failure",
                )
            ),
            None,
        )
        step_status: str | None = None
        if current_step:
            step_status = current_step.lifecycle
            if current_step.failure_reason or current_step.phase == "record_step_failure":
                step_status = "failed"
            elif current_step.lifecycle == "completed":
                step_status = current_step.outcome or f"{current_step.phase} completed"
                if current_step.phase == "checkpoint_step":
                    step_status = "verified"
        usage = [e for e in events if e.lifecycle == "usage"]
        costs = [e.estimated_cost_usd for e in usage if e.estimated_cost_usd is not None]
        summary = RunSummary(
            initial_test_coverage=next(
                (e.initial_test_coverage for e in reversed(events) if e.initial_test_coverage),
                None,
            ),
            execution_history=migration_history(events) if kind == "migration" else [],
            estimated_cost_usd=sum(costs) if costs else None,
            unpriced_usage=len(usage) - len(costs),
            recipe=current_step.recipe if current_step else None,
            step_status=step_status,
            failure_reason=current_step.failure_reason if current_step else None,
            migration_name=(
                current_step.migration_name or (current_step.recipe or "").rsplit(".", 1)[-1]
            )
            if current_step
            else None,
            step=current_step.step if current_step else None,
            total_steps=next(
                (e.total_steps for e in reversed(events) if e.total_steps is not None), None
            ),
            input_tokens=sum(inputs) if inputs else None,
            output_tokens=sum(outputs) if outputs else None,
            run_id=run_id,
            kind=kind,
            profile=first.profile if first else None,
            parent_run_id=parent.parent_run_id if parent else None,
            parent_execution_id=parent.parent_execution_id if parent else None,
            first_seen=first.timestamp if first else None,
            last_seen=last.timestamp if last else None,
            event_count=len(events),
            status=status,
            verified_recipes=len(
                {
                    e.step
                    for e in events
                    if e.phase == "checkpoint_step"
                    and e.lifecycle == "completed"
                    and e.step is not None
                }
            ),
            diagnostics=diagnostics,
        )
        return RunSnapshot(
            run=summary,
            events=events,
            topology=topology,
            cursor=events[-1].sequence if events else 0,
            diagnostics=diagnostics,
        )
