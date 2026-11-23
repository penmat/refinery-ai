# Run-scoped SonarQube reuse

The user approved one SonarQube instance for an entire full-mode modernization invocation, with fresh scans on each collection and cleanup when the invocation ends. This removes repeated startup during JDK 8 → 21 migrations.

Use a lazy, context-local SonarQube session around the existing modernization graph invocation. The first analyzer opens its normal loopback-only container and bootstraps credentials. Subsequent analyzer instances borrow that live connection, serialize scans and reuse the token. They still submit scans, wait for task completion, and retrieve fresh findings, metrics and profiles. Tokens remain in memory and are never included in saved plans, evidence or progress.

The session owns cleanup on success, errors and cancellation. A resumed invocation creates a fresh session; no cross-process or cross-run server sharing. Standalone assessments retain their existing temporary-container and explicit keep behavior. A configuration mismatch or dead shared server fails explicitly; no stale findings or silent fallback to another server. Failed startup releases its resources and can be retried by a later analysis. No container starts if no SonarQube scan is requested.

Alternatives: a permanent/global server changes installation and isolation requirements; retaining a container per assessment still repeats startup. The approved run-scoped approach avoids both. The existing context-variable progress mechanism demonstrates propagation through graph tasks. The graph's nodes and fresh-evidence verification remain unchanged.
