"""Scoped, optional activity reporting for long-running analysis."""

from collections.abc import Callable, Iterator
from contextlib import contextmanager
from contextvars import ContextVar
from threading import Lock

_sink: ContextVar[Callable[[str], object] | None] = ContextVar("analysis_progress", default=None)


@contextmanager
def capture_progress(sink: Callable[[str], object]) -> Iterator[None]:
    lock = Lock()

    def write(message: str) -> None:
        with lock:
            sink(message)

    token = _sink.set(write)
    try:
        yield
    finally:
        _sink.reset(token)


def report_progress(message: str) -> None:
    sink = _sink.get()
    if sink is not None:
        sink(message)
