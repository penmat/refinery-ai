// @vitest-environment jsdom
import { afterEach, expect, it, vi } from "vitest";
import {
  act,
  cleanup,
  fireEvent,
  render,
  screen,
} from "@testing-library/react";
import { WorkflowGraph } from "./WorkflowGraph";
import { applyEvents, emptyState, type Run, type MonitorEvent } from "./state";

afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
  vi.restoreAllMocks();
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

it("keeps coverage out of Analyze through later visits", () => {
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
      event_id: "analysis",
      execution_id: "analysis",
      sequence: 1,
      timestamp: "2026-12-02T00:00:00Z",
      phase: "analyze",
      lifecycle: "completed",
      generation: 0,
    },
  ]);
  const child: Run = {
    run_id: "child",
    kind: "migration",
    profile: null,
    parent_run_id: "parent",
    parent_execution_id: "migration",
    status: "completed",
    first_seen: null,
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
    migrationRuns: [child],
  };
  const view = render(<WorkflowGraph {...props} state={state} />);
  expect(screen.queryByText("Line coverage: 62%")).toBeNull();
  expect(screen.queryByText("Branch coverage: 38%")).toBeNull();
  const next = applyEvents(state, [
    {
      ...state.events[0],
      event_id: "later",
      execution_id: "later",
      sequence: 2,
      lifecycle: "started",
    },
  ]);
  view.rerender(<WorkflowGraph {...props} state={next} />);
  expect(screen.queryByText("Line coverage: 62%")).toBeNull();
});

it.each([0, 260])(
  "keeps measured graph nodes visible after live updates (initial width %i)",
  async (initialWidth) => {
    const observers: { targets: Set<Element>; notify: () => void }[] = [];
    vi.stubGlobal(
      "ResizeObserver",
      class {
        targets = new Set<Element>();
        constructor(callback: ResizeObserverCallback) {
          observers.push({
            targets: this.targets,
            notify: () =>
              callback(
                [...this.targets].map(
                  (target) => ({ target }) as ResizeObserverEntry,
                ),
                this as unknown as ResizeObserver,
              ),
          });
        }
        observe(target: Element) {
          this.targets.add(target);
        }
        unobserve(target: Element) {
          this.targets.delete(target);
        }
        disconnect() {
          this.targets.clear();
        }
      },
    );
    vi.stubGlobal(
      "DOMMatrixReadOnly",
      class {
        m22 = 1;
      },
    );
    let width = initialWidth;
    vi.spyOn(HTMLElement.prototype, "offsetWidth", "get").mockImplementation(
      () => width,
    );
    vi.spyOn(HTMLElement.prototype, "offsetHeight", "get").mockReturnValue(120);
    const start = {
      schema_version: 1 as const,
      run_id: "live",
      event_id: "start",
      execution_id: "visit",
      sequence: 1,
      timestamp: "2026-11-20T00:00:00Z",
      phase: "analyze",
      lifecycle: "started" as const,
      generation: 0,
    };
    const state = applyEvents(emptyState(), [start]);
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
    await act(async () => {
      observers.forEach((observer) => observer.notify());
    });
    const node =
      view.container.querySelector<HTMLElement>(".react-flow__node")!;
    if (initialWidth === 0) {
      expect(node.style.visibility).toBe("hidden");
      width = 260;
      await act(async () => {
        observers.forEach((observer) => observer.notify());
      });
    }
    expect(node.style.visibility).toBe("visible");
    view.rerender(
      <WorkflowGraph
        {...props}
        state={applyEvents(state, [
          {
            ...start,
            event_id: "done",
            sequence: 2,
            lifecycle: "completed",
          },
        ])}
      />,
    );
    expect(screen.getByText("completed")).toBeTruthy();
    // Status changes don't resize this node: it must not wait for another size notification.
    expect(node.style.visibility).toBe("visible");
  },
);

it("renders verified findings in amber and execution failures separately", () => {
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
      run_id: "run",
      event_id: "review",
      execution_id: "review",
      sequence: 1,
      timestamp: "2026-12-02T00:00:00Z",
      generation: 0,
      phase: "analyze",
      lifecycle: "completed",
      outcome: "needs_review",
      failure_reason:
        "Executable objectives verified; remaining findings require review",
    },
    {
      schema_version: 1,
      run_id: "run",
      event_id: "failed",
      execution_id: "failed",
      sequence: 2,
      timestamp: "2026-12-02T00:00:01Z",
      generation: 0,
      phase: "plan",
      lifecycle: "failed",
    },
  ]);
  render(
    <WorkflowGraph
      topology={{
        kind: "modernization",
        version: "1",
        historical: true,
        nodes: [
          { id: "analyze", label: "Analyze" },
          { id: "plan", label: "Plan" },
        ],
        edges: [],
      }}
      state={state}
      selected={null}
      onSelect={() => {}}
      childrenByNode={{}}
    />,
  );
  expect(
    screen
      .getByText("Completed with findings")
      .closest(".status-completed-with-findings"),
  ).toBeTruthy();
  expect(
    screen.getByText("Execution failed").closest(".status-failed"),
  ).toBeTruthy();
});

// A stale open visit must not keep spinning after execution has moved or stopped.
it("follows the latest unfinished step and stops when updates disconnect or execution ends", () => {
  vi.stubGlobal(
    "ResizeObserver",
    class {
      observe() {}
      unobserve() {}
      disconnect() {}
    },
  );
  let state = emptyState();
  let sequence = 0;
  const record = (
    phase: string,
    lifecycle: MonitorEvent["lifecycle"],
    generation = 0,
  ) => {
    sequence += 1;
    state = applyEvents(state, [
      {
        schema_version: 1,
        run_id: "run",
        event_id: String(sequence),
        execution_id: `${generation}-${phase}`,
        sequence,
        timestamp: "2026-12-10T00:00:00Z",
        phase,
        lifecycle,
        generation,
      },
    ]);
  };
  const props = {
    topology: {
      kind: "modernization" as const,
      version: "1",
      historical: true,
      nodes: ["__start__", "analyze", "plan", "__end__"].map((id) => ({
        id,
        label: id,
      })),
      edges: [],
    },
    selected: null,
    onSelect: () => {},
    childrenByNode: {},
    connected: true,
  };
  const view = render(<WorkflowGraph {...props} state={state} />);
  const indicator = () => screen.queryByLabelText(/Latest unfinished step/);
  expect(indicator()).toBeNull();
  record("analyze", "started");
  view.rerender(<WorkflowGraph {...props} state={state} />);
  expect(indicator()?.getAttribute("aria-label")).toContain("analyze");
  expect(screen.getByText("Started · status unconfirmed")).toBeTruthy();
  for (const lifecycle of ["progress", "usage"] as const) {
    record("analyze", lifecycle);
    view.rerender(<WorkflowGraph {...props} state={state} />);
    expect(indicator()?.getAttribute("aria-label")).toContain("analyze");
  }
  view.rerender(<WorkflowGraph {...props} connected={false} state={state} />);
  expect(indicator()).toBeNull();
  record("plan", "started");
  view.rerender(<WorkflowGraph {...props} state={state} />);
  expect(indicator()?.getAttribute("aria-label")).toContain("plan");
  expect(screen.getAllByLabelText(/Latest unfinished step/)).toHaveLength(1);
  for (const lifecycle of [
    "completed",
    "failed",
    "cancelled",
    "interrupted",
  ] as const) {
    record("plan", lifecycle);
    view.rerender(<WorkflowGraph {...props} state={state} />);
    expect(indicator()).toBeNull();
    record("plan", "started");
  }
  record("run", "completed");
  view.rerender(<WorkflowGraph {...props} state={state} />);
  expect(indicator()).toBeNull();
  record("run", "started", 1);
  view.rerender(<WorkflowGraph {...props} state={state} />);
  expect(indicator()).toBeNull();
  record("analyze", "started", 1);
  view.rerender(<WorkflowGraph {...props} state={state} />);
  expect(indicator()?.getAttribute("aria-label")).toContain("analyze");
});

it.each(["run", "finish_run"])(
  "renders compact, non-interactive boundaries and marks End after %s completes",
  (phase) => {
    vi.stubGlobal(
      "ResizeObserver",
      class {
        observe() {}
        unobserve() {}
        disconnect() {}
      },
    );
    const props = {
      topology: {
        kind: "modernization" as const,
        version: "1",
        historical: true,
        nodes: [
          { id: "__start__", label: "Start" },
          { id: "analyze", label: "Analyze" },
          { id: "__end__", label: "End" },
        ],
        edges: [
          { source: "__start__", target: "analyze", conditional: false },
          { source: "analyze", target: "__end__", conditional: false },
        ],
      },
      selected: null,
      onSelect: vi.fn(),
      childrenByNode: {},
    };
    const complete: MonitorEvent = {
      schema_version: 1,
      run_id: "run",
      event_id: "completed",
      execution_id: "terminal",
      sequence: 1,
      timestamp: "2026-12-11T00:00:00Z",
      phase,
      lifecycle: "completed",
      outcome: "completed",
      generation: 0,
    };
    const view = render(<WorkflowGraph {...props} state={emptyState()} />);
    const start = screen.getByText("Start");
    expect(start.closest(".workflow-boundary")).toBeTruthy();
    const end = screen.getByText("End");
    expect(end.closest(".workflow-boundary")).toBeTruthy();
    expect(end.querySelector(".lucide-circle")).toBeTruthy();
    expect(
      start.closest(".react-flow__node")?.getAttribute("style"),
    ).not.toEqual(end.closest(".react-flow__node")?.getAttribute("style"));
    expect(screen.queryByLabelText("Inspect Start")).toBeNull();
    expect(screen.queryByLabelText("Inspect End")).toBeNull();
    fireEvent.click(start);
    fireEvent.click(screen.getByText("End"));
    expect(props.onSelect).not.toHaveBeenCalled();
    expect(screen.getByLabelText("Inspect analyze")).toBeTruthy();

    view.rerender(
      <WorkflowGraph
        {...props}
        state={applyEvents(emptyState(), [complete])}
      />,
    );
    const completedEnd = screen.getByText("End · Completed");
    expect(completedEnd.closest(".status-completed")).toBeTruthy();
    expect(
      completedEnd.querySelector(".boundary-completion-icon .lucide-check"),
    ).toBeTruthy();

    const resumed: MonitorEvent = {
      ...complete,
      event_id: "restart",
      execution_id: "restarted",
      phase: "analyze",
      sequence: 2,
      lifecycle: "started",
      outcome: null,
      generation: 1,
    };
    view.rerender(
      <WorkflowGraph
        {...props}
        state={applyEvents(emptyState(), [complete, resumed])}
      />,
    );
    expect(screen.queryByText("End · Completed")).toBeNull();
    expect(screen.getByText("End")).toBeTruthy();

    const blocked = {
      ...complete,
      outcome: "needs_review",
      failure_reason: "Dependency upgrade is blocked",
    };
    view.rerender(
      <WorkflowGraph {...props} state={applyEvents(emptyState(), [blocked])} />,
    );
    expect(
      screen
        .getByText("End · Review required")
        .querySelector(".lucide-circle-alert"),
    ).toBeTruthy();
    expect(screen.queryByText("End · Completed")).toBeNull();

    const findings = {
      ...blocked,
      failure_reason:
        "Executable objectives verified; remaining findings require review",
    };
    view.rerender(
      <WorkflowGraph
        {...props}
        state={applyEvents(emptyState(), [findings])}
      />,
    );
    expect(
      screen
        .getByText("End · Completed with findings")
        .querySelector(".boundary-completion-icon .lucide-check"),
    ).toBeTruthy();
  },
);

it("places final Verify after Migrate even when verification can return to planning", () => {
  vi.stubGlobal(
    "ResizeObserver",
    class {
      observe() {}
      unobserve() {}
      disconnect() {}
    },
  );
  const nodes = [
    "__start__",
    "analyze",
    "plan",
    "migrate",
    "verify",
    "__end__",
  ];
  const edges = [
    ["__start__", "analyze"],
    ["analyze", "plan"],
    ["analyze", "verify"],
    ["plan", "migrate"],
    ["migrate", "analyze"],
    ["verify", "plan"],
    ["verify", "__end__"],
  ];
  render(
    <WorkflowGraph
      topology={{
        kind: "modernization",
        version: "1",
        historical: true,
        nodes: nodes.map((id) => ({ id, label: id })),
        edges: edges.map(([source, target]) => ({
          source,
          target,
          conditional: true,
        })),
      }}
      state={emptyState()}
      selected={null}
      onSelect={() => {}}
      childrenByNode={{}}
    />,
  );
  const top = (id: string) => {
    const transform = screen.getByTestId(`rf__node-${id}`).style.transform;
    return Number(transform.match(/translate\([^,]+, ([\d.]+)px\)/)?.[1]);
  };
  expect(top("verify")).toBeGreaterThan(top("migrate"));
  expect(top("__end__")).toBeGreaterThan(top("verify"));
});
