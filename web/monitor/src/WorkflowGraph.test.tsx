// @vitest-environment jsdom
import { afterEach, expect, it, vi } from "vitest";
import { cleanup, fireEvent, render, screen } from "@testing-library/react";
import { WorkflowGraph } from "./WorkflowGraph";
import { applyEvents, emptyState, type Run } from "./state";

afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
});

it.each(["profile", "modernization"] as const)(
  "connects child history for %s and preserves keyboard node inspection",
  (kind) => {
    // JSDOM has no layout observer; graph data/rendering remains the real React Flow path.
    vi.stubGlobal(
      "ResizeObserver",
      class {
        observe() {}
        unobserve() {}
        disconnect() {}
      },
    );
    const state = applyEvents(emptyState(), [
      {
        schema_version: 1,
        run_id: "parent",
        event_id: "event",
        execution_id: "visit",
        sequence: 1,
        timestamp: "2026-11-17T00:00:00Z",
        phase: "migrate",
        lifecycle: "started",
        generation: 0,
      },
    ]);
    const child: Run = {
      run_id: "child",
      kind: "migration",
      profile: null,
      parent_run_id: "parent",
      parent_execution_id: "visit",
      status: "unknown",
      first_seen: null,
      last_seen: null,
      event_count: 1,
      diagnostics: [],
      execution_history: [
        {
          id: "attempt",
          node: "migrate",
          run_id: "child",
          parent_execution_id: "visit",
          generation: 0,
          step: 1,
          recipe: "Java17",
          label: "Java 17 compatibility",
          attempt: 1,
          status: "verified",
        },
      ],
    };
    const select = vi.fn();
    render(
      <WorkflowGraph
        topology={{
          kind,
          version: "1",
          historical: true,
          nodes: [{ id: "migrate", label: "Migration" }],
          edges: [],
        }}
        state={state}
        selected={null}
        onSelect={select}
        childrenByNode={{ migrate: 1 }}
        migrationRuns={[child]}
      />,
    );
    expect(screen.getByText("Java 17 compatibility")).toBeTruthy();
    expect(screen.getByText("Build/tests verified")).toBeTruthy();
    fireEvent.keyDown(screen.getByLabelText("Inspect migrate"), {
      key: "Enter",
    });
    expect(select).toHaveBeenCalledWith("migrate");
  },
);

it("shows current analysis activity and clears it on completion", () => {
  vi.stubGlobal(
    "ResizeObserver",
    class {
      observe() {}
      unobserve() {}
      disconnect() {}
    },
  );
  const start = {
    schema_version: 1 as const,
    run_id: "parent",
    event_id: "start",
    execution_id: "visit",
    sequence: 1,
    timestamp: "2026-11-20T00:00:00Z",
    phase: "analyze",
    lifecycle: "started" as const,
    generation: 0,
  };
  const state = applyEvents(emptyState(), [
    start,
    {
      ...start,
      event_id: "progress",
      sequence: 2,
      lifecycle: "progress",
      progress_message: "Starting SonarQube",
    },
  ]);
  const props = {
    topology: {
      kind: "modernization" as const,
      version: "1",
      historical: true,
      nodes: [{ id: "analyze", label: "Analyze" }],
      edges: [],
    },
    selected: null,
    onSelect: () => {},
    childrenByNode: {},
  };
  const view = render(<WorkflowGraph {...props} state={state} />);
  expect(screen.getByText("Starting SonarQube")).toBeTruthy();
  expect(screen.getByText("1 visit")).toBeTruthy();
  view.rerender(
    <WorkflowGraph
      {...props}
      state={applyEvents(state, [
        {
          ...start,
          sequence: 3,
          event_id: "done",
          lifecycle: "completed",
        },
      ])}
    />,
  );
  expect(screen.queryByText("Starting SonarQube")).toBeNull();
});
