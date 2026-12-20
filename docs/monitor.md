# Monitor

`monitor` serves a read-only dashboard of workflow runs at `http://127.0.0.1:8765` and opens your
browser.

```bash
uv run refinery monitor
uv run refinery monitor --repository /path/to/project --port 8765 --no-browser
```

It reads the repository's state directory (normally `.refinery`) and picks up new modernization,
profile, and migration runs automatically. It needs no LangSmith account, model credentials, Node
installation, or external dashboard service. Stop it with Ctrl-C; running workers continue
independently.

## What it shows

Select a saved run to inspect its graph, individual node visits, recipe checkpoints, and activity.
The top line shows the project facts from the run's first analysis. **View project summary**
opens those details, including recorded module versions, while the workflow continues.
When an architecture report is available, the panel shows highlights such as the detected
architecture style, primary flow, and HTTP endpoint count. **View full summary** opens the
architecture report. A modernization run saves it during its initial Analyze step using the
evidence available in that mode. For modernization posture and scoring, use `refinery analyze`.

- **Mode runs** (`minimal`, `recommended`, `full`) show analysis, batch planning, migration, and
  final verification. Verify runs the final build and tests and refreshes the assessment.
  If that assessment finds supported follow-up work, the graph returns to planning.
- **The migration node** includes recipe history and links to each child migration graph, with
  verification, repairs, checkpoints, and publication. Child migrations link back to their parent.
- Execution monitoring starts when a saved destination is run; choosing the destination is
  separate.

## Older runs

- Journals without parent identity stay standalone unless a new parent links them.
- New runs save their graph definition. Older runs show the current definition as a labeled
  fallback. If a resumed run records Verify with an older graph, the monitor serves the current
  definition and keeps the original recording.

With [repair review](repair-backends.md#optional-repair-review) enabled, select
**Review** in the migration graph to see the recorded findings for each visit.

## Status, timing, and cost

- Open operations show **unconfirmed** liveness until a completion is recorded.
- While connected, the latest unfinished step has an amber outline and a small spinner. This marks the latest recorded work, not confirmed worker liveness; an abandoned run can still have an unfinished step. The indicator clears on completion, failure, cancellation, interruption, or disconnection, and moves when the next step starts. Reduced-motion preferences keep the indicator still.
- The timing card covers the span of recorded events until the run finishes.
- Input and output token counts appear as supported model calls report usage, including usage
  from child migrations. Older journals and backends that do not report usage show
  **Unavailable**. No telemetry collector is required.
- Estimated cost sums journaled USD estimates at standard input and output text-token rates, from
  LiteLLM's model cost map with a documented fallback for the default model. The estimate is
  labeled partial when any usage lacks pricing. It excludes caching discounts, context and
  service-tier adjustments, and external tool fees. Earlier journals are not repriced.

History lives with the repository and is removed if its state directory is deleted.

## Frontend development

```bash
cd web/monitor
npm ci
npm test -- --run
npm run build
```

The build writes compiled assets into `src/refinery_ai/monitor/static`. Commit these assets with
source changes so wheels and source distributions can serve the dashboard without building
JavaScript.

For UI iteration, run `npm run dev` alongside the monitor server. The Vite proxy targets port
8765. Use the UI through Vite on loopback, and keep the production server's same-origin
protections enabled.
