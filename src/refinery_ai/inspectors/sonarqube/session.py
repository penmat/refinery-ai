"""Lazy SonarQube connection ownership for one modernization invocation."""

from collections.abc import Callable, Iterator
from contextlib import AbstractContextManager, ExitStack, contextmanager
from contextvars import ContextVar
from dataclasses import dataclass, field
from threading import Lock

from refinery_ai.inspectors.sonarqube.client import SonarQubeClient
from refinery_ai.inspectors.sonarqube.models import (
    SonarQubeError,
    SonarQubeUnavailable,
    SonarServer,
)
from refinery_ai.progress import report_progress


@dataclass(frozen=True)
class SonarConnection:
    server: SonarServer
    client: SonarQubeClient = field(repr=False)
    token: str = field(repr=False)
    version: str
    running: Callable[[], bool] = field(repr=False)


class _RunSession:
    def __init__(self) -> None:
        self._stack = ExitStack()
        self._lock = Lock()
        self._connection: SonarConnection | None = None
        self._configuration: object = None
        self._closed = False

    @contextmanager
    def borrow(
        self,
        configuration: object,
        open_connection: Callable[[], AbstractContextManager[SonarConnection]],
    ) -> Iterator[SonarConnection]:
        # Sonar project measures are mutable: hold the lease until findings are read.
        with self._lock:
            if self._closed:
                raise SonarQubeError("SonarQube run session is closed")
            if self._connection is None:
                self._connection = self._stack.enter_context(open_connection())
                self._configuration = configuration
            else:
                if configuration != self._configuration:
                    raise SonarQubeError("SonarQube configuration changed during this run")
                report_progress("Reusing SonarQube")
                if not self._connection.running():
                    raise SonarQubeUnavailable("The run's SonarQube container is no longer running")
            yield self._connection

    def close(self) -> None:
        with self._lock:
            self._closed = True
            try:
                self._stack.close()
            finally:
                self._connection = None
                self._configuration = None


_current: ContextVar[_RunSession | None] = ContextVar("sonarqube_run_session", default=None)


@contextmanager
def sonarqube_run_session() -> Iterator[None]:
    """Own only this invocation's resources; nested/concurrent runs stay isolated."""
    session = _RunSession()
    token = _current.set(session)
    try:
        yield
    finally:
        _current.reset(token)
        session.close()


@contextmanager
def sonarqube_connection(
    configuration: object,
    open_connection: Callable[[], AbstractContextManager[SonarConnection]],
) -> Iterator[SonarConnection]:
    session = _current.get()
    if session is None:
        with open_connection() as connection:
            yield connection
    else:
        with session.borrow(configuration, open_connection) as connection:
            yield connection
