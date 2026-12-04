# Migrations

`migrate` executes one saved plan. Profile and mode `run` commands call the same machinery once per
cycle. For graph structure, event replay, process ownership, and recovery guarantees, see
[Migration execution and recovery](migration-execution.md).

```bash
# Preview the latest persisted plan as an OpenRewrite dry run.
uv run refinery migrate /path/to/java-project

# Apply a specific plan.
uv run refinery migrate /path/to/java-project --plan-id <run-id> --apply
```

The planner writes each handoff to `.refinery/plans/<run-id>.json`.

## Step types

Migration implementations live under `refinery_ai/migrations`. The dispatcher picks one from each
step's `execution_type`. OpenRewrite is the only registered type.

## Apply mode

1. **Clean checkout.** Apply mode refuses a dirty worktree unless
   `REFINERY_ALLOW_DIRTY_WORKTREE=true`.
2. **Baseline.** Refinery builds the unchanged repository. A failing baseline stops the run before
   any recipe executes and is reported separately from migration regressions.
3. **Steps.** Recipes run serially, each in its own worktree under
   `.refinery/worktrees/<run-id>/`, followed by the build verification command. The run stops at the
   first failing build that repair cannot fix, so the responsible recipe is unambiguous.
4. **Checkpoints.** Each green step is checkpointed, and the next worktree starts from that exact
   revision. Your original checkout is untouched while recipes run.
5. **Failures.** For a failed step, Refinery saves its patch, execution log, build log, and summary
   under `.refinery/migration-runs/<run-id>/step-NNN/`, then removes only that worktree. Earlier
   verified worktrees remain.
6. **Publishing.** By default, Refinery fast-forwards your checkout to the last verified checkpoint.
   Successful recipes are applied even when a later recipe failed. Pass `--no-apply-result` to keep
   all verified changes in their worktrees instead.

The terminal shows concise per-step progress. Full commands and output are kept in
`.refinery/logs/`. Pass `--json` to `migrate` for the complete result on stdout.

AI repair is covered in [Repair backends](repair-backends.md).

## Events

Migration phases run as explicit LangGraph nodes: baseline build, recipe execution, verification,
repair attempts, acceptance or rollback, checkpoints, and publication. Apply runs write typed
events to `.refinery/migration-events/<run-id>.jsonl`. The same run ID names the
`.refinery/migration-runs/<run-id>/` artifacts. The [monitor](monitor.md) reads these events.

## Resuming an interrupted run

```bash
uv run refinery migrate /path/to/java-project --resume-run <run-id>
```

Completed recipes are kept; only the interrupted recipe restarts, in a fresh worktree. Resume
implies `--apply` and keeps the original plan and publication setting.

Resume is refused for conflicting explicit settings, a dirty or moved source checkout,
inconsistent receipts, active workers or child processes, and explicit terminal failures. It
requires macOS or Linux. Legacy runs and previews cannot be resumed. Profile recovery reuses the
migration bound to its persisted plan.

## Goal-only `run`

The goal form of `run` establishes a build baseline, performs an OpenRewrite dry run, and stops
for review. Without `--apply` it behaves like `plan`.

```bash
uv run refinery run \
  "Upgrade this application to Java 17" \
  --repository /path/to/java-project \
  --target-java 17 \
  --apply
```
