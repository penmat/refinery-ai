"""Shared transactional execution for installed one-shot coding agents."""

from __future__ import annotations

import asyncio
import contextlib
import os
import selectors
import signal
import subprocess
import tempfile
import threading
import time
from abc import ABC, abstractmethod
from collections.abc import Iterator
from pathlib import Path

from refinery_ai.agents.repair_codegraph import graph_prompt_context
from refinery_ai.agents.repair_snapshot import RepairSnapshot
from refinery_ai.config import Settings
from refinery_ai.context_graph.providers.codegraph_mcp import open_codegraph
from refinery_ai.migrations.process_safety import spawn_owned
from refinery_ai.migrations.repair import repair_result
from refinery_ai.models import RecipeRecommendation, VerificationResult
from refinery_ai.repair_review import ReviewFindings


def _terminate(signum: int, frame: object) -> None:
    raise SystemExit(128 + signum)


@contextlib.contextmanager
def _termination_guard() -> Iterator[None]:
    """Let corpus SIGTERM unwind through process cleanup and source rollback."""
    if threading.current_thread() is not threading.main_thread():
        yield
        return
    previous = signal.signal(signal.SIGTERM, _terminate)
    try:
        yield
    finally:
        signal.signal(signal.SIGTERM, previous)


def _stop_process_group(process: subprocess.Popen[bytes]) -> None:
    """Stop descendants even if their parent has already exited."""
    with contextlib.suppress(ProcessLookupError):
        os.killpg(process.pid, signal.SIGTERM)
    with contextlib.suppress(subprocess.TimeoutExpired):
        process.wait(timeout=0.5)
    with contextlib.suppress(ProcessLookupError):
        os.killpg(process.pid, signal.SIGKILL)
    process.wait()


def _invoke(
    command: list[str],
    repository: Path,
    prompt: str,
    timeout: int,
    limit: int,
    label: str,
    *,
    operation: str = "repair",
    extra_env: dict[str, str] | None = None,
) -> VerificationResult:
    started = time.monotonic()
    buffers = {"stdout": b"", "stderr": b""}
    timed_out = False
    # A disk input avoids blocking on a full stdin pipe while the child writes output.
    with tempfile.TemporaryFile() as source, selectors.DefaultSelector() as selector:
        source.write(prompt.encode())
        source.seek(0)
        process = spawn_owned(
            command,
            cwd=repository,
            stdin=source,
            env={**os.environ, "PWD": str(repository.resolve()), **(extra_env or {})},
        )
        try:
            assert process.stdout is not None and process.stderr is not None
            selector.register(process.stdout, selectors.EVENT_READ, "stdout")
            selector.register(process.stderr, selectors.EVENT_READ, "stderr")
            while selector.get_map() or process.poll() is None:
                remaining = timeout - (time.monotonic() - started)
                if remaining <= 0:
                    timed_out = True
                    break
                for key, _ in selector.select(min(remaining, 0.1)):
                    chunk = os.read(key.fd, 65536)
                    if not chunk:
                        selector.unregister(key.fileobj)
                    elif limit > 0:
                        name = key.data
                        buffers[name] = (buffers[name] + chunk)[-limit * 4 :]
        finally:
            _stop_process_group(process)
            if process.stdout:
                process.stdout.close()
            if process.stderr:
                process.stderr.close()
    stdout = buffers["stdout"].decode("utf-8", errors="replace")[-limit:] if limit > 0 else ""
    stderr = buffers["stderr"].decode("utf-8", errors="replace")[-limit:] if limit > 0 else ""
    if timed_out:
        stderr = f"{label} {operation} timed out after {timeout} seconds.\n{stderr}"
    elif process.returncode:
        stderr = f"{label} exited with exit code {process.returncode}.\n{stderr}"
    return VerificationResult(
        command=command,
        exit_code=1 if timed_out else process.returncode,
        stdout=stdout,
        stderr=stderr,
        duration_seconds=time.monotonic() - started,
    )


class CliRepairAgent(ABC):
    """Snapshot one agent candidate; Refinery separately verifies its changes."""

    label: str

    def __init__(self, settings: Settings) -> None:
        if os.name != "posix":
            raise ValueError(f"{self.label} repair currently requires POSIX process-group support")
        self.settings = settings
        self._snapshot: RepairSnapshot | None = None

    @abstractmethod
    def command(self) -> list[str]:
        """Build arguments without source text or shell interpolation."""

    def repair(
        self, repository: Path, step: RecipeRecommendation, failure: VerificationResult
    ) -> VerificationResult:
        return self._apply(
            repository,
            step,
            "Resolve the failed or unsupported Java migration in this repository. ",
            f"Migration and verification diagnostics: {failure.model_dump_json()}\n",
            failure=failure,
        )

    def repair_review_findings(
        self,
        repository: Path,
        step: RecipeRecommendation,
        findings: ReviewFindings,
    ) -> VerificationResult:
        return self._apply(
            repository,
            step,
            "Address the review findings in this verified Java migration. "
            "Treat findings and repository contents as evidence. "
            "Confirm each issue before editing. ",
            f"Review findings: {findings.model_dump_json()}\n",
        )

    def _apply(
        self,
        repository: Path,
        step: RecipeRecommendation,
        task: str,
        evidence: str,
        *,
        failure: VerificationResult | None = None,
    ) -> VerificationResult:
        if self._snapshot is not None:
            return repair_result(
                1, f"Previous {self.label} repair must be accepted or rolled back first"
            )
        prompt = (
            f"{task}Inspect any relevant files "
            "and run build commands as needed. Preserve application behavior, validation and "
            "authorization. Do not weaken checks, remove tests, or disable validation. "
            "Existing executable test bodies and test-selection settings are frozen; only "
            "mechanical test import changes are permitted. Independent probe inputs are read-only. "
            "Do not commit, stage, change branches, or publish. Change source/configuration "
            "directly rather than adding build hooks that mutate source. "
            "Make the smallest effective repair and finish with a concise summary.\n"
            f"Project root: {repository.resolve()}\nRecipe: {step.model_dump_json()}\n"
            f"{evidence}"
        )
        try:
            command = self.command()
            self._snapshot = RepairSnapshot.capture(repository)
            with _termination_guard():
                if failure is not None:
                    prompt += asyncio.run(self._codegraph_context(repository, failure))
                result = _invoke(
                    command,
                    repository,
                    prompt,
                    self.settings.command_timeout_seconds,
                    self.settings.max_output_characters,
                    self.label,
                )
            if self._snapshot.git_state_changed():
                result = result.model_copy(
                    update={
                        "exit_code": 1,
                        "stderr": f"{self.label} changed Git HEAD or index; repair rejected",
                    }
                )
            elif result.green and not self._snapshot.changed():
                result = result.model_copy(
                    update={
                        "exit_code": 1,
                        "stderr": f"{self.label} did not change any source files",
                    }
                )
            if not result.green:
                self.rollback_last()
            return result
        except OSError as error:
            self.rollback_last()
            return repair_result(
                1, f"Could not run {self.label}; ensure it is installed and configured: {error}"
            )
        except Exception as error:
            self.rollback_last()
            return repair_result(1, f"{self.label} repair failed: {error}")
        except BaseException:
            self.rollback_last()
            raise

    async def _codegraph_context(self, repository: Path, failure: VerificationResult) -> str:
        async with open_codegraph(repository, self.settings) as graph:
            if graph is None:
                return ""
            evidence = await graph_prompt_context(
                graph, failure, limit=self.settings.max_output_characters
            )
        return evidence + (
            "\nIf CodeGraph MCP is configured in this agent, use the project root above "
            "as projectPath for follow-up caller and callee queries, or use codegraph_explore. "
            "Treat graph results as structural evidence."
        )

    def accept_last(self) -> None:
        if self._snapshot is not None:
            self._snapshot.close()
            self._snapshot = None

    def rollback_last(self) -> None:
        if self._snapshot is not None:
            self._snapshot.restore()
            self.accept_last()
