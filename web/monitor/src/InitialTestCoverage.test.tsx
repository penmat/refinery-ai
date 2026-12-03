// @vitest-environment jsdom
import { afterEach, expect, it } from "vitest";
import { cleanup, render, screen } from "@testing-library/react";
import {
  InitialTestCoverage,
  selectInitialCoverage,
} from "./InitialTestCoverage";
import { applyEvents, emptyState, type MonitorEvent, type Run } from "./state";

afterEach(cleanup);
const event: MonitorEvent = {
  schema_version: 1,
  run_id: "parent",
  event_id: "initial",
  execution_id: "analyze1",
  sequence: 1,
  timestamp: "2026-12-02T00:00:00Z",
  phase: "analyze",
  lifecycle: "started",
  generation: 0,
};
const child: Run = {
  run_id: "child",
  kind: "migration",
  parent_run_id: "parent",
  parent_execution_id: "migration1",
  profile: null,
  status: "completed",
  first_seen: "2026-12-02T00:01:00Z",
  last_seen: null,
  event_count: 1,
  diagnostics: [],
  initial_test_coverage: {
    status: "available",
    line_percent: 62,
    branch_percent: 38,
    reason: "",
  },
};

it("shows current pending coverage after a failed generation resumes", () => {
  const state = applyEvents(emptyState(), [
    {
      ...event,
      initial_test_coverage: {
        status: "pending",
        line_percent: null,
        branch_percent: null,
        reason: "Awaiting initial tests.",
      },
    },
    {
      ...event,
      event_id: "failed",
      sequence: 2,
      phase: "run",
      lifecycle: "failed",
    },
    {
      ...event,
      event_id: "resumed",
      execution_id: "resumed",
      sequence: 3,
      generation: 1,
    },
  ]);
  expect(selectInitialCoverage(state, []).status).toBe("pending");
  expect(selectInitialCoverage(state, [child])).toEqual(
    child.initial_test_coverage,
  );
});

it("renders the initial percentages without comparisons", () => {
  render(<InitialTestCoverage coverage={child.initial_test_coverage!} />);
  expect(screen.getByText("Line coverage: 62%")).toBeTruthy();
  expect(screen.getByText("Branch coverage: 38%")).toBeTruthy();
  expect(screen.queryByText(/change|latest|improved/i)).toBeNull();
});

it("distinguishes zero from an unavailable branch measurement", () => {
  render(
    <InitialTestCoverage
      coverage={{
        status: "available",
        line_percent: 0,
        branch_percent: null,
        reason: "No measurable branches.",
      }}
    />,
  );
  expect(screen.getByText("Line coverage: 0%")).toBeTruthy();
  expect(screen.getByText("Branch coverage: Unavailable")).toBeTruthy();
  expect(screen.getByText("No measurable branches.")).toBeTruthy();
});

it("preserves the first reading across later analysis visits and snapshot replay", () => {
  const events = [
    event,
    {
      ...event,
      event_id: "later",
      execution_id: "analyze2",
      sequence: 2,
      generation: 1,
    },
  ];
  const state = applyEvents(emptyState(), events);
  const later = {
    ...child,
    run_id: "later",
    first_seen: "2026-12-02T00:02:00Z",
    initial_test_coverage: {
      ...child.initial_test_coverage!,
      line_percent: 99,
    },
  };
  expect(selectInitialCoverage(state, [later, child])).toEqual(
    child.initial_test_coverage,
  );
  expect(
    selectInitialCoverage(
      applyEvents(emptyState(), JSON.parse(JSON.stringify(events))),
      [child],
    ),
  ).toEqual(child.initial_test_coverage);
  expect(
    selectInitialCoverage(state, [{ ...child, parent_run_id: "unrelated" }])
      .status,
  ).toBe("unavailable");
});

it("shows historical absence and failed collection explicitly", () => {
  const state = applyEvents(emptyState(), [event]);
  render(<InitialTestCoverage coverage={selectInitialCoverage(state, [])} />);
  expect(screen.getByText("Line coverage: Unavailable")).toBeTruthy();
  expect(screen.getByText("Branch coverage: Unavailable")).toBeTruthy();
});

it("shows pending only for an announced collection and expires it when the run ends", () => {
  const announced = {
    ...event,
    initial_test_coverage: {
      status: "pending" as const,
      line_percent: null,
      branch_percent: null,
      reason: "Awaiting the first baseline test run.",
    },
  };
  const state = applyEvents(emptyState(), [announced]);
  const view = render(
    <InitialTestCoverage coverage={selectInitialCoverage(state, [])} />,
  );
  expect(screen.getByText("Line coverage: Not yet collected")).toBeTruthy();
  const ended = applyEvents(state, [
    {
      ...event,
      event_id: "end",
      sequence: 2,
      phase: "run",
      lifecycle: "completed",
    },
  ]);
  view.rerender(
    <InitialTestCoverage coverage={selectInitialCoverage(ended, [])} />,
  );
  expect(screen.getByText("Line coverage: Unavailable")).toBeTruthy();
});
