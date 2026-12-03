"""Profile journals and parent/child correlation across graph invocations."""

from __future__ import annotations

import os
import re
import sqlite3
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from contextvars import ContextVar
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from threading import Lock
from typing import Literal
from uuid import NAMESPACE_URL, uuid4, uuid5

from refinery_ai.migrations.run_store import safe_owned_path
from refinery_ai.monitor.models import AnalysisSummary, MonitorEvent, PlannedMigration


@dataclass(frozen=True)
class InvocationContext:
    run_id: str
    execution_id: str


current_invocation: ContextVar[InvocationContext | None] = ContextVar(
    "monitor_parent", default=None
)


@contextmanager
def parent_invocation(value: InvocationContext) -> Iterator[None]:
    token = current_invocation.set(value)
    try:
        yield
    finally:
        current_invocation.reset(token)


UsageSink = Callable[[int | None, int | None, str | None, float | None], object]

_usage_sink: ContextVar[UsageSink | None] = ContextVar("monitor_usage_sink", default=None)


@contextmanager
def capture_usage(sink: UsageSink) -> Iterator[None]:
    lock = Lock()

    def write(
        input_tokens: int | None,
        output_tokens: int | None,
        model: str | None,
        estimated_cost_usd: float | None,
    ) -> None:
        with lock:
            sink(input_tokens, output_tokens, model, estimated_cost_usd)

    token = _usage_sink.set(write)
    try:
        yield
    finally:
        _usage_sink.reset(token)


def journal_usage(
    input_tokens: int | None,
    output_tokens: int | None,
    *,
    model: str | None = None,
    price_usage: bool = True,
) -> None:
    sink = _usage_sink.get()
    if sink is not None and (input_tokens is not None or output_tokens is not None):
        from refinery_ai.monitor.pricing import estimate_cost

        cost = estimate_cost(model, input_tokens, output_tokens) if price_usage else None
        sink(input_tokens, output_tokens, model, cost)


def modernization_monitor_id(plan_id: str) -> str:
    """Keep generated IDs recognizable and map supported custom IDs to monitor IDs."""
    if re.fullmatch(r"[a-f0-9]{32}", plan_id):
        return plan_id
    return uuid5(NAMESPACE_URL, f"refinery:modernization:{plan_id}").hex


@contextmanager
def modernization_ownership(state_root: Path, plan_id: str) -> Iterator[None]:
    """Serialize progress and parent journal writes before either is opened."""
    directory = safe_owned_path(state_root, "modernization-locks")
    directory.mkdir(parents=True, exist_ok=True)
    lock = safe_owned_path(directory, f"{modernization_monitor_id(plan_id)}.sqlite3")
    connection = sqlite3.connect(lock, timeout=0)
    try:
        try:
            connection.execute("BEGIN IMMEDIATE")
        except sqlite3.OperationalError as error:
            if error.sqlite_errorcode not in (sqlite3.SQLITE_BUSY, sqlite3.SQLITE_LOCKED):
                raise
            raise RuntimeError(
                "Another modernization worker is active for this destination"
            ) from error
        yield
    finally:
        connection.close()


class ProfileReporter:
    def __init__(
        self,
        state_root: Path,
        run_id: str,
        profile: str,
        *,
        kind: Literal["profile", "modernization"] = "profile",
    ) -> None:
        self.run_id = run_id
        self.profile = profile
        path = safe_owned_path(state_root, f"{kind}-events/{run_id}.jsonl")
        path.parent.mkdir(parents=True, exist_ok=True)
        data = path.read_bytes() if path.exists() else b""
        if data and not data.endswith(b"\n"):
            data = data[: data.rfind(b"\n") + 1]
            path.write_bytes(data)
        self.history = [MonitorEvent.model_validate_json(line) for line in data.splitlines()]
        self.planned_migrations = next(
            (
                event.migrations
                for event in reversed(self.history)
                if event.phase == "plan" and event.migrations is not None
            ),
            None,
        )
        self.sequence = len(self.history)
        self.generation = max((e.generation for e in self.history), default=-1) + 1
        self.output = path.open("a")

    def emit(
        self,
        phase: str,
        lifecycle: Literal[
            "started", "completed", "failed", "cancelled", "interrupted", "usage", "progress"
        ],
        execution_id: str,
        *,
        progress_message: str | None = None,
        outcome: str | None = None,
        failure_reason: str | None = None,
        generation: int | None = None,
        analysis: AnalysisSummary | None = None,
        model: str | None = None,
        estimated_cost_usd: float | None = None,
        input_tokens: int | None = None,
        output_tokens: int | None = None,
        duration_seconds: float | None = None,
        child_run_id: str | None = None,
        migrations: list[PlannedMigration] | None = None,
    ) -> MonitorEvent:
        if phase == "migrate" and migrations is None:
            migrations = self.planned_migrations
        from refinery_ai.test_coverage import InitialTestCoverage

        event = MonitorEvent(
            initial_test_coverage=(
                InitialTestCoverage(
                    status="pending", reason="Awaiting the first baseline test run."
                )
                if self.sequence == 0 and phase == "analyze" and lifecycle == "started"
                else None
            ),
            migrations=migrations,
            run_id=self.run_id,
            sequence=self.sequence + 1,
            timestamp=datetime.now(UTC).isoformat(),
            event_id=uuid4().hex,
            execution_id=execution_id,
            phase=phase,
            lifecycle=lifecycle,
            generation=self.generation if generation is None else generation,
            profile=self.profile,
            progress_message=progress_message,
            outcome=outcome,
            failure_reason=failure_reason,
            analysis=analysis,
            child_run_id=child_run_id,
            model=model,
            estimated_cost_usd=estimated_cost_usd,
            input_tokens=input_tokens,
            output_tokens=output_tokens,
            duration_seconds=duration_seconds,
        )
        self.output.write(event.model_dump_json() + "\n")
        self.output.flush()
        os.fsync(self.output.fileno())
        self.sequence += 1
        if phase == "plan" and lifecycle == "completed" and migrations is not None:
            self.planned_migrations = migrations
        return event

    def close(self) -> None:
        self.output.close()
