# Reuse SonarQube during modernization

Execute inline with TDD and one final fresh review. Approved behavior is recorded in ../specs/2026-11-23-sonarqube-run-session-design.md.

1. Add inspectors/sonarqube/session.py: connection data and a lazy context-local owner that serializes borrowers, checks configuration/liveness, retains no analysis results and closes resources. Refactor analyzer connection bootstrap into a context manager; standalone analysis uses it directly, run-scoped analysis borrows it. Keep per-scan reporting and emit Reusing SonarQube after the first scan. Tests: one start/readiness/bootstrap across distinct analyzers, fresh task IDs/findings, no early cleanup or token leakage, standalone independence, startup/scan failure, cancellation, stopped server, keep behavior, separate/nested session isolation and lazy startup.
2. Wrap the modernization graph invocation in the session owner, covering new requests, saved-plan resumes, post-migration and final verification. Test the actual graph with controlled analyzers: one container per invocation, fresh scans each collection, cleanup on terminal/failure/cancellation, and a fresh server on resume.
3. Run full backend, lint/type checks and fresh review. If local Docker and the configured image are available, verify two scans against one owned disposable container without changing the user's repositories or services. Record limitations honestly. Commit and merge locally following the established workflow.

Review focus: session lifetime across LangGraph context boundaries; secret handling; no cached findings; partial-start cleanup; isolation and fresh resumes; no unexpected Docker startup in modes without SonarQube.

## Implementation record

The analyzer now borrows a connection from a lazy per-invocation ContextVar owner while inside a modernization graph. A lock covers the entire scan and findings read; no analysis data is cached. Standalone analyses continue to open and close their own connections. Readiness and administrator bootstrap happen once per session. Every resumed invocation starts a fresh session.

The default container is removed at run termination; explicit keep behavior remains available to standalone callers. Startup interruption now cleans up after a confirmed launch. Ambiguous Docker launch failures verify a unique per-launch ownership label before cleanup, preserving unrelated containers. Nonzero removal results raise a diagnostic; teardown failures after graph completion are recorded as failed runs rather than success.

One fresh review found the two Docker cleanup edge cases above. Five failing regressions demonstrated them before the fixes. Session, graph, startup, standalone, failure and cancellation tests cover the behavior. No findings deferred.

Live smoke used a disposable copy of the legacy Java fixture and the already-installed SonarQube image. The first scan took 53.99 seconds; the second took 15.22 seconds on the same container. Adding a source file produced a distinct analysis ID and ncloc 20→26. The container remained running between scans and was absent after the session exited. This verifies reuse and fresh results, not a timing guarantee for Petclinic.

Final verification after review fixes: 780 backend tests passed, 1 optional Docker integration test skipped; changed files passed Ruff, strict mypy and whitespace checks. A separate real Docker smoke repeated successfully with the final code: 50.91s first scan, 12.87s second scan, one container, distinct analysis IDs, changed ncloc, and confirmed removal. No user application repository or existing container was modified.
