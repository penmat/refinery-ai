# Analysis progress in the monitor

Show what a long-running analysis is doing in the existing workflow node and retain its activity in history.

## Behavior

- The analyze node shows its latest activity below its lifecycle status: discovering the project, analyzing dependencies, starting SonarQube, waiting for SonarQube, scanning with SonarQube, waiting for results, or analyzing CodeGraph.
- Emit updates at stage transitions, not on every polling iteration. No invented percentage or countdown.
- Activity history records each update with its timestamp and node. Updates belong to the same execution and generation as the node invocation.
- Completion, failure, cancellation, and restart retain their existing meanings. A progress update must never finish a node, create an extra visit, or leave an old activity displayed on a later invocation.
- Persist updates in the existing event journal, so reopening the monitor preserves history. Existing journals without progress events remain supported.
- Use fixed, human-readable status messages. Do not expose raw logs, credentials, scanner arguments, or server responses.

## Approach

Use structured progress events and a scoped callback, following the existing scoped usage-recording pattern. Evidence collection and SonarQube publish stage changes; the workflow associates them with the active node. The frontend renders the latest progress message and includes messages in the Activity table.

Tailing logs is an alternative, but would couple status to log wording and require filtering sensitive output. Adding a graph node for every analyzer would change workflow topology and recovery for a display improvement. Structured events fit the existing journal and are the proposed approach.

## Scope

Apply to monitored analysis invocations. Initial destination planning still occurs before the monitored modernization graph starts; making that initial phase discoverable is a separate workflow change. Emit progress only when an observer is active, without changing standalone analysis behavior. Analysis performed inside another observed phase belongs to that phase rather than falsely updating analyze.

## Verification

Test live journal visibility while collection is in progress; ordered SonarQube milestones; callback cleanup after failure; reconnect/replay; progress followed by completion, failure, and a new generation; current node display and timestamped history. Run backend and frontend suites, rebuild bundled monitor assets, and inspect the UI before integration.
