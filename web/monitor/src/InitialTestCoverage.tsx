import type { CoverageResult, Run, State } from "./state";

export function selectInitialCoverage(
  state: State,
  runs: Run[],
): CoverageResult {
  const readings = runs
    .filter(
      (run) =>
        run.parent_run_id === state.runId ||
        state.events.some((e) => e.child_run_id === run.run_id),
    )
    .sort(
      (a, b) =>
        (a.first_seen ?? "").localeCompare(b.first_seen ?? "") ||
        a.run_id.localeCompare(b.run_id),
    )
    .flatMap((run) =>
      run.initial_test_coverage ? [run.initial_test_coverage] : [],
    );
  const reading =
    readings.find((item) => item.status !== "pending") ??
    readings[0] ??
    state.events.find((e) => e.initial_test_coverage)?.initial_test_coverage;
  const generation = Math.max(0, ...state.events.map((e) => e.generation));
  const ended = state.events
    .filter((e) => e.generation === generation)
    .some(
      (e) =>
        (["run", "finish_run"].includes(e.phase) &&
          ["completed", "failed", "cancelled"].includes(e.lifecycle)) ||
        ["failed", "cancelled"].includes(e.lifecycle),
    );
  if (reading && (reading.status !== "pending" || !ended)) return reading;
  return {
    status: "unavailable",
    line_percent: null,
    branch_percent: null,
    reason: "No initial test coverage was recorded for this run.",
  };
}

export function InitialTestCoverage({
  coverage,
}: {
  coverage: CoverageResult;
}) {
  return (
    <TestCoverage
      coverage={coverage}
      label="Initial test coverage"
      description="Measured once before migrations."
    />
  );
}

export function TestCoverage({
  coverage,
  label,
  description,
}: {
  coverage?: CoverageResult | null;
  label: string;
  description?: string;
}) {
  const value = (percent?: number | null) => {
    if (coverage?.status === "pending") return "Not yet collected";
    return coverage?.status === "available" &&
      percent != null &&
      Number.isFinite(percent)
      ? `${percent.toLocaleString(undefined, { maximumFractionDigits: 1 })}%`
      : "Unavailable";
  };
  return (
    <div
      className="test-coverage"
      role="group"
      aria-label={label}
      aria-live="polite"
    >
      <div className="coverage-title">
        <h3>{label}</h3>
        {coverage?.status === "available" && description && (
          <small>{description}</small>
        )}
      </div>
      <div className="coverage-readings">
        <div>Line coverage: {value(coverage?.line_percent)}</div>
        <div>Branch coverage: {value(coverage?.branch_percent)}</div>
      </div>
      {coverage?.reason && <p title={coverage.reason}>{coverage.reason}</p>}
    </div>
  );
}
