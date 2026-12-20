// @vitest-environment jsdom
import { afterEach, expect, it, vi } from "vitest";
import {
  render,
  screen,
  fireEvent,
  waitFor,
  cleanup,
  act,
  within,
} from "@testing-library/react";
import App from "./App";
import type { Snapshot, Run } from "./state";
vi.mock("./WorkflowGraph", () => ({
  WorkflowGraph: ({ topology, onSelect }: {
    topology: Snapshot["topology"];
    onSelect: (id: string) => void;
  }) => topology.nodes.some((node) => node.id === "review") ? (
    <button onClick={() => onSelect("review")}>Open Review node</button>
  ) : null,
}));
class Stream {
  onopen = null;
  onerror = null;
  onmessage = null;
  addEventListener() {}
  close() {}
}
afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
});
it("ignores an old snapshot after the user switches runs", async () => {
  const a = "a".repeat(32),
    b = "b".repeat(32);
  const run = (id: string, profile: string): Run => ({
    run_id: id,
    profile,
    kind: "profile",
    parent_run_id: null,
    parent_execution_id: null,
    status: "unknown",
    first_seen: null,
    last_seen: null,
    event_count: 0,
    diagnostics: [],
  });
  const runs = [
    { ...run(a, "Profile A"), parent_run_id: b, verified_recipes: 3 },
    run(b, "Profile B"),
  ];
  const snapshot = (run: Run): Snapshot => ({
    run,
    events: [],
    cursor: 0,
    diagnostics: [],
    topology: {
      kind: "profile",
      version: "1",
      historical: true,
      nodes: [],
      edges: [],
    },
  });
  let resolveA!: (value: unknown) => void;
  const old = new Promise((resolve) => {
    resolveA = resolve;
  });
  vi.stubGlobal("EventSource", Stream);
  vi.stubGlobal(
    "fetch",
    vi.fn((path: string) =>
      path === "/api/runs"
        ? Promise.resolve({
            ok: true,
            json: async () => ({ runs, diagnostics: [] }),
          })
        : path.endsWith(a)
          ? old
          : Promise.resolve({ ok: true, json: async () => snapshot(runs[1]) }),
    ),
  );
  render(<App />);
  await screen.findByRole("button", { name: /Profile B/ });
  fireEvent.click(screen.getByRole("button", { name: /Profile B/ }));
  await screen.findByRole("heading", { name: "Profile B" });
  resolveA({ ok: true, json: async () => snapshot(runs[0]) });
  await waitFor(() =>
    expect(screen.queryByRole("heading", { name: "Profile A" })).toBeNull(),
  );
  expect(screen.getByRole("heading", { name: "Profile B" })).toBeTruthy();
  expect(screen.getByText("3")).toBeTruthy();
});

it("lists the ordered migrations when the plan visit is opened", async () => {
  const run: Run = {
    run_id: "a".repeat(32),
    profile: "Profile",
    kind: "profile",
    parent_run_id: null,
    parent_execution_id: null,
    status: "unknown",
    first_seen: null,
    last_seen: null,
    event_count: 1,
    diagnostics: [],
  };
  const snapshot: Snapshot = {
    run,
    cursor: 1,
    diagnostics: [],
    topology: {
      kind: "profile",
      version: "1",
      historical: true,
      nodes: [],
      edges: [],
    },
    events: [
      {
        schema_version: 1,
        run_id: run.run_id,
        sequence: 1,
        event_id: "plan",
        execution_id: "planned",
        phase: "plan",
        lifecycle: "completed",
        generation: 0,
        timestamp: "2026-11-06T11:00:00Z",
        migrations: [
          {
            recipe: "org.example.SpringFoxToSpringDoc",
            name: "Spring Fox → Spring Doc",
          },
          { recipe: "org.example.UpgradeToJava17", name: "Upgrade to Java 17" },
        ],
      },
    ],
  };
  vi.stubGlobal("EventSource", Stream);
  vi.stubGlobal(
    "fetch",
    vi.fn((path: string) =>
      Promise.resolve({
        ok: true,
        json: async () =>
          path === "/api/runs" ? { runs: [run], diagnostics: [] } : snapshot,
      }),
    ),
  );
  render(<App />);
  fireEvent.click(
    await screen.findByRole("button", { name: /plan.*completed/ }),
  );
  expect(screen.getByText("2 migrations planned")).toBeTruthy();
  const items = screen.getAllByRole("listitem");
  expect(items.map((item) => item.textContent)).toEqual([
    "Spring Fox → Spring Docorg.example.SpringFoxToSpringDoc",
    "Upgrade to Java 17org.example.UpgradeToJava17",
  ]);
});

it.each(["profile", "modernization"] as const)(
  "shows discovery facts and current progress for %s runs",
  async (kind) => {
    const root: Run = {
      run_id: "a".repeat(32),
      kind,
      profile: "Profile",
      parent_run_id: null,
      parent_execution_id: null,
      status: "unknown",
      first_seen: null,
      last_seen: null,
      event_count: 3,
      diagnostics: [],
    };
    const old = {
      ...root,
      run_id: "b".repeat(32),
      kind: "migration" as const,
      parent_run_id: root.run_id,
      parent_execution_id: "old",
      migration_name: "Old recipe",
      initial_test_coverage: {
        status: "available" as const,
        line_percent: 62,
        branch_percent: 38,
        reason: "",
      },
    };
    const child = {
      ...old,
      run_id: "c".repeat(32),
      parent_execution_id: "current",
      migration_name: "Spring Fox → Spring Doc",
      recipe: "example.SpringFoxToSpringDoc",
      step: 1,
      total_steps: 4,
      step_status: "failed",
      failure_reason: "Migration command failed",
    };
    const event = (sequence: number, phase: string, execution_id: string) => ({
      schema_version: 1 as const,
      run_id: root.run_id,
      sequence,
      timestamp: "2026-11-06T11:00:00Z",
      event_id: execution_id,
      execution_id,
      phase,
      lifecycle: "completed" as const,
      generation: 0,
    });
    const snapshot = {
      run: root,
      cursor: 3,
      diagnostics: [],
      topology: {
        kind: "profile",
        version: "1",
        historical: true,
        nodes: [],
        edges: [],
      },
      events: [
        {
          ...event(1, "analyze", "analysis"),
          analysis: {
            java_version: "11",
            spring_boot_version: "2.7.18",
            build_system: "maven",
            frameworks: ["Spring MVC"],
          },
        },
        event(2, "migrate", "old"),
        {
          ...event(3, "migrate", "current"),
          migrations: [
            { name: "Another planned recipe", recipe: "example.Other" },
          ],
        },
      ],
    };
    vi.stubGlobal("EventSource", Stream);
    vi.stubGlobal(
      "fetch",
      vi.fn((path: string) =>
        Promise.resolve({
          ok: true,
          json: async () =>
            path === "/api/runs"
              ? { runs: [root, old, child], diagnostics: [] }
              : snapshot,
        }),
      ),
    );
    render(<App />);
    if (kind === "profile") {
      const progress = await screen.findByRole("region", {
        name: "Modernization progress",
      });
      expect(
        within(progress).getByRole("row", { name: "JDK 11 11" }),
      ).toBeTruthy();
      expect(within(progress).getByText("Line coverage: 62%")).toBeTruthy();
      expect(within(progress).getByText("Branch coverage: 38%")).toBeTruthy();
    } else {
      expect(
        await screen.findByRole("row", {
          name: "JDK 11 Unavailable Awaiting reading",
        }),
      ).toBeTruthy();
      expect(screen.getByText("62%")).toBeTruthy();
      expect(screen.getByText("38%")).toBeTruthy();
    }
    fireEvent.click(screen.getByRole("button", { name: /analyze.*completed/ }));
    const details = screen.getByText("Project Java").closest("dl")!;
    expect(within(details).getByText("11")).toBeTruthy();
    expect(
      within(details.closest("aside")!).queryByLabelText(
        "Initial test coverage",
      ),
    ).toBeNull();
    expect(screen.queryAllByLabelText("Initial test coverage")).toHaveLength(
      kind === "profile" ? 1 : 0,
    );
    expect(within(details).getByText("2.7.18")).toBeTruthy();
    expect(screen.getByText("Spring MVC")).toBeTruthy();
    fireEvent.click(
      screen.getAllByRole("button", { name: /migrate.*completed/ })[0],
    );
    expect(screen.getByText("Spring Fox → Spring Doc")).toBeTruthy();
    expect(screen.getByText("example.SpringFoxToSpringDoc")).toBeTruthy();
    expect(screen.getByText("Migration command failed")).toBeTruthy();
    expect(screen.queryByText("Old recipe")).toBeNull();
    expect(screen.queryByText("Another planned recipe")).toBeNull();
  },
);

it("retains timestamped analysis progress in activity history after completion", async () => {
  const run: Run = {
    run_id: "a".repeat(32),
    profile: "Full migration",
    kind: "modernization",
    parent_run_id: null,
    parent_execution_id: null,
    status: "completed",
    first_seen: null,
    last_seen: null,
    event_count: 3,
    diagnostics: [],
  };
  const base = {
    schema_version: 1 as const,
    run_id: run.run_id,
    execution_id: "analysis",
    phase: "analyze",
    generation: 0,
    timestamp: "2026-11-20T17:00:00Z",
  };
  const snapshot: Snapshot = {
    run,
    cursor: 3,
    diagnostics: [],
    topology: {
      kind: "modernization",
      version: "1",
      historical: true,
      nodes: [],
      edges: [],
    },
    events: [
      { ...base, sequence: 1, event_id: "start", lifecycle: "started" },
      {
        ...base,
        sequence: 2,
        event_id: "progress",
        lifecycle: "progress",
        progress_message: "Starting SonarQube",
      },
      { ...base, sequence: 3, event_id: "end", lifecycle: "completed" },
    ],
  };
  vi.stubGlobal("EventSource", Stream);
  vi.stubGlobal("fetch", async (path: string) => ({
    ok: true,
    json: async () =>
      path === "/api/runs" ? { runs: [run], diagnostics: [] } : snapshot,
  }));
  render(<App />);
  const message = await screen.findByText("Starting SonarQube");
  const row = message.closest("button");
  expect(row?.querySelector(".event-time")?.textContent).not.toBe("");
  expect(row?.querySelector(".event-phase")?.textContent).toContain("analyze");
});

it.each([
  [
    "Destination blocked: unsupported framework version",
    "Review required",
    "warning",
  ],
  [
    "Executable objectives verified; remaining findings require review",
    "Upgrade succeeded",
    "success",
  ],
  ["Analyzer crashed", "Execution failed", "failure"],
])("shows the distinct run outcome for %s", async (reason, expected, style) => {
  const run: Run = {
    run_id: "a".repeat(32),
    profile: "Full migration",
    kind: "modernization",
    parent_run_id: null,
    parent_execution_id: null,
    status: "needs_review",
    first_seen: null,
    last_seen: null,
    event_count: 3,
    diagnostics: [],
  };
  const base = {
    schema_version: 1 as const,
    run_id: run.run_id,
    execution_id: "analysis",
    phase: "analyze",
    generation: 0,
    timestamp: "2026-11-20T17:00:00Z",
  };
  const snapshot: Snapshot = {
    run,
    cursor: 3,
    diagnostics: [],
    topology: {
      kind: "modernization",
      version: "1",
      historical: true,
      nodes: [],
      edges: [],
    },
    events: [
      { ...base, sequence: 1, event_id: "start", lifecycle: "started" },
      {
        ...base,
        sequence: 2,
        event_id: "progress",
        lifecycle: "progress",
        progress_message: "Starting SonarQube",
      },
      {
        ...base,
        phase: "run",
        sequence: 3,
        event_id: "end",
        lifecycle: style === "failure" ? "failed" : "completed",
        outcome: "needs_review",
        failure_reason: reason,
      },
    ],
  };
  vi.stubGlobal("EventSource", Stream);
  vi.stubGlobal("fetch", async (path: string) => ({
    ok: true,
    json: async () =>
      path === "/api/runs"
        ? { runs: [run], diagnostics: [] }
        : path.includes("/findings?")
          ? {
              run_id: run.run_id,
              generation: 0,
              message: reason,
              findings: [
                {
                  status: "unsupported",
                  severity: "high",
                  analyzer: "sonarqube",
                  rule: "java:S3011",
                  message: "Review this use of reflection",
                  path: "src/App.java",
                  line: "42",
                  reason: "Requires manual review",
                },
              ],
              limitations: [],
              objectives: [],
            }
          : snapshot,
  }));
  render(<App />);
  const outcome = await screen.findByRole("heading", { name: expected });
  expect(outcome.closest(".verdict-row")?.className).toContain(style);
  if (style !== "success")
    expect(screen.getByRole("alert").textContent).toContain(reason);
  if (style !== "failure") {
    const verdict = screen.getByRole("region", { name: "Run outcome" });
    expect(await within(verdict).findByText("1 high")).toBeTruthy();
    expect(
      await screen.findByText("Correctness and application behavior"),
    ).toBeTruthy();
    expect(screen.queryByText("src/App.java:42")).toBeNull();
    const link = within(verdict).getByRole("link", { name: "Review findings" });
    fireEvent.click(link);
    expect(
      await screen.findByText("Review this use of reflection"),
    ).toBeTruthy();
    expect(screen.getByText("src/App.java:42")).toBeTruthy();
    expect(document.activeElement).toBe(
      screen.getByRole("heading", { name: "Findings requiring review" }),
    );
    fireEvent.click(screen.getByRole("button", { name: "Close findings" }));
    expect(document.activeElement).toBe(link);
    expect(
      screen.queryByRole("region", { name: "Findings requiring review" }),
    ).toBeNull();
  }
});

it.each(["analyze", "plan", "migrate"])(
  "shows the failure reason when a completed review-required %s visit is opened",
  async (phase) => {
    const run: Run = {
      run_id: "d".repeat(32),
      kind: "modernization",
      profile: "Review required",
      parent_run_id: null,
      parent_execution_id: null,
      status: "needs_review",
      first_seen: null,
      last_seen: null,
      event_count: 1,
      diagnostics: [],
    };
    const snapshot: Snapshot = {
      run,
      cursor: 1,
      diagnostics: [],
      topology: {
        kind: "modernization",
        version: "1",
        historical: true,
        nodes: [],
        edges: [],
      },
      events: [
        {
          schema_version: 1,
          run_id: run.run_id,
          sequence: 1,
          timestamp: "2026-11-20T17:00:00Z",
          event_id: "end",
          execution_id: "analysis",
          phase,
          lifecycle: "completed",
          generation: 0,
          outcome: "needs_review",
          failure_reason: "Baseline validation failed",
        },
      ],
    };
    vi.stubGlobal("EventSource", Stream);
    vi.stubGlobal("fetch", async (path: string) => ({
      ok: true,
      json: async () =>
        path === "/api/runs" ? { runs: [run], diagnostics: [] } : snapshot,
    }));
    render(<App />);
    fireEvent.click(
      await screen.findByRole("button", {
        name: new RegExp(`${phase}.*Review required`),
      }),
    );
    const visit = screen
      .getByRole("heading", { name: "Step details" })
      .closest("aside");
    expect(visit?.textContent).toContain("Baseline validation failed");
    expect(
      within(visit as HTMLElement).getByRole("link", { name: "View findings" }),
    ).toBeTruthy();
  },
);

function reviewFixture() {
  const run: Run = {
    run_id: "f".repeat(32),
    profile: "Review history",
    kind: "modernization",
    parent_run_id: null,
    parent_execution_id: null,
    status: "needs_review",
    first_seen: null,
    last_seen: null,
    event_count: 1,
    diagnostics: [],
  };
  const event = {
    schema_version: 1 as const,
    run_id: run.run_id,
    sequence: 1,
    event_id: "old-review",
    execution_id: "old-analysis",
    phase: "analyze",
    lifecycle: "completed" as const,
    generation: 0,
    timestamp: "2026-12-03T10:00:00Z",
    outcome: "needs_review",
    failure_reason:
      "Executable objectives verified; remaining findings require review",
  };
  const snapshot: Snapshot = {
    run,
    events: [event],
    cursor: 1,
    diagnostics: [],
    topology: {
      kind: "modernization",
      version: "1",
      historical: true,
      nodes: [],
      edges: [],
    },
  };
  vi.stubGlobal("fetch", async (path: string) => ({
    ok: true,
    json: async () =>
      path === "/api/runs"
        ? { runs: [run], diagnostics: [] }
        : path.includes("/findings?")
          ? {
              run_id: run.run_id,
              generation: path.includes("generation=0") ? 0 : 1,
              message: "Report",
              findings: [],
              limitations: path.includes("generation=0")
                ? ["Earlier unresolved issue"]
                : [],
              objectives: [],
            }
          : snapshot,
  }));
  return { run, event, snapshot };
}

it("surfaces deferred objectives when no scanner findings were recorded", async () => {
  const { run, event, snapshot } = reviewFixture();
  snapshot.events[0] = { ...event, phase: "run" };
  vi.stubGlobal("EventSource", Stream);
  vi.stubGlobal("fetch", async (path: string) => ({
    ok: true,
    json: async () =>
      path === "/api/runs"
        ? { runs: [run], diagnostics: [] }
        : path.includes("/findings?")
          ? {
              run_id: run.run_id,
              generation: 0,
              message: "Upgrade verified",
              findings: [],
              limitations: [],
              objectives: [
                {
                  id: "docs",
                  status: "deferred",
                  title: "Review generated documentation",
                },
              ],
            }
          : snapshot,
  }));
  render(<App />);
  expect(
    await screen.findByText("Review generated documentation"),
  ).toBeTruthy();
  expect(screen.queryByText("No remaining findings were recorded.")).toBeNull();
});

it("closes an open findings report when the same run resumes live", async () => {
  const { run, event } = reviewFixture();
  let stream: { onmessage: ((message: { data: string }) => void) | null };
  vi.stubGlobal(
    "EventSource",
    class {
      onmessage: ((message: { data: string }) => void) | null = null;
      onopen = null;
      onerror = null;
      constructor() {
        stream = this;
      }
      addEventListener() {}
      close() {}
    },
  );
  render(<App />);
  // Open the review visit because this fixture has no terminal run event yet.
  fireEvent.click(
    await screen.findByRole("button", {
      name: /analyze.*Completed with findings/,
    }),
  );
  fireEvent.click(screen.getByRole("link", { name: "View findings" }));
  await screen.findByText("Earlier unresolved issue");
  act(() =>
    stream.onmessage?.({
      data: JSON.stringify({
        ...event,
        run_id: run.run_id,
        sequence: 2,
        event_id: "resume",
        execution_id: "new-analysis",
        generation: 1,
        lifecycle: "started",
        outcome: null,
        failure_reason: null,
      }),
    }),
  );
  await waitFor(() =>
    expect(
      screen.queryByRole("region", { name: "Findings requiring review" }),
    ).toBeNull(),
  );
});

it("opens the original report when an older review activity is selected", async () => {
  const { event, snapshot } = reviewFixture();
  snapshot.events.push({
    ...event,
    sequence: 2,
    event_id: "new-clean",
    execution_id: "new-analysis",
    generation: 1,
    outcome: "completed",
    failure_reason: null,
  });
  snapshot.cursor = 2;
  vi.stubGlobal("EventSource", Stream);
  render(<App />);
  fireEvent.click(
    await screen.findByRole("button", {
      name: /analyze.*Completed with findings/,
    }),
  );
  const details = screen
    .getByRole("heading", { name: "Step details" })
    .closest("aside")!;
  fireEvent.click(within(details).getByRole("link", { name: "View findings" }));
  expect(await screen.findByText("Earlier unresolved issue")).toBeTruthy();
});

it("identifies the repository before the selected run's mode and Java target", async () => {
  const run: Run = {
    run_id: "a".repeat(32),
    profile: "full · Java 21",
    kind: "modernization",
    parent_run_id: null,
    parent_execution_id: null,
    status: "unknown",
    first_seen: null,
    last_seen: null,
    event_count: 1,
    diagnostics: [],
  };
  const snapshot: Snapshot = {
    run,
    events: [
      {
        schema_version: 1,
        run_id: run.run_id,
        sequence: 1,
        event_id: "baseline",
        execution_id: "baseline",
        phase: "analyze",
        lifecycle: "completed",
        generation: 0,
        timestamp: "2026-12-11T14:00:00Z",
        analysis: { java_version: "8", frameworks: [] },
      },
    ],
    cursor: 1,
    diagnostics: [],
    topology: {
      kind: "modernization",
      version: "1",
      historical: true,
      nodes: [],
      edges: [],
    },
  };
  vi.stubGlobal("EventSource", Stream);
  vi.stubGlobal(
    "fetch",
    vi.fn(async (path: string) => ({
      ok: true,
      json: async () =>
        path === "/api/runs"
          ? {
              project_name: "spring-petclinic-rest",
              runs: [run],
              diagnostics: [],
            }
          : snapshot,
    })),
  );
  render(<App />);
  expect(
    await screen.findByRole("heading", { name: "spring-petclinic-rest" }),
  ).toBeTruthy();
  expect(
    screen.getByText("Full modernization · Java 8 · target Java 21"),
  ).toBeTruthy();
});

it("opens run history from the modernization toolbar", async () => {
  reviewFixture();
  vi.stubGlobal("EventSource", Stream);
  render(<App />);
  const workspace = await screen.findByRole("button", {
    name: "Local workspace",
  });
  expect(workspace.getAttribute("aria-expanded")).toBe("false");
  fireEvent.click(workspace);
  expect(screen.getByRole("searchbox", { name: "Filter runs" })).toBeTruthy();
  expect(screen.getByRole("button", { name: /Review history/ })).toBeTruthy();
  fireEvent.keyDown(workspace, { key: "Escape" });
  expect(workspace.getAttribute("aria-expanded")).toBe("false");
});

it("shows recorded test coverage from the Tests tab", async () => {
  const { snapshot } = reviewFixture();
  Object.assign(snapshot.events[0], {
    initial_test_coverage: {
      status: "available",
      line_percent: 88.4,
      branch_percent: 71.1,
      reason: "",
    },
  });
  vi.stubGlobal("EventSource", Stream);
  render(<App />);
  const timeline = await screen.findByRole("tab", { name: "Step timeline" });
  expect(timeline.getAttribute("aria-selected")).toBe("true");
  for (const tab of screen.getAllByRole("tab")) {
    const panelId = tab.getAttribute("aria-controls");
    expect(panelId && document.getElementById(panelId)).toBeTruthy();
  }
  fireEvent.keyDown(timeline, { key: "ArrowRight" });
  const tests = screen.getByRole("tab", { name: "Tests" });
  expect(document.activeElement).toBe(tests);
  expect(tests.getAttribute("aria-selected")).toBe("true");
  const panel = screen.getByRole("tabpanel", { name: "Tests" });
  expect(within(panel).getByText("Line coverage: 88.4%")).toBeTruthy();
  expect(screen.queryByRole("heading", { name: "Workflow graph" })).toBeNull();
});

it.each([true, false])(
  "shows architecture highlights and the full report inside project summary when available: %s",
  async (saved) => {
    const run: Run = {
      run_id: "a".repeat(32),
      profile: "Full run",
      kind: "modernization",
      parent_run_id: null,
      parent_execution_id: null,
      status: "unknown",
      first_seen: null,
      last_seen: null,
      event_count: 2,
      diagnostics: [],
    };
    const analysis = (sequence: number, java: string) => ({
      schema_version: 1,
      run_id: run.run_id,
      sequence,
      timestamp: "2026-12-11T10:00:00Z",
      event_id: String(sequence),
      execution_id: String(sequence),
      phase: "analyze",
      lifecycle: "completed",
      generation: 0,
      analysis: {
        java_version: java,
        build_system: "maven",
        frameworks: ["Spring Boot"],
        module_versions: { "petclinic-web": { java } },
      },
    });
    const fetcher = vi.fn(async (path: string) => ({
      ok: true,
      json: async () => {
        if (path === "/api/runs")
          return { runs: [run], has_project_summary: saved, diagnostics: [] };
        if (path === "/api/project-summary")
          return {
            saved_at: "2026-12-11T10:00:00Z",
            markdown: [
              "# Project Architecture Summary",
              "Architecture: Layered Spring REST",
              "## Architecture",
              "Primary flow: Controller → Service → Repository",
              "## External interfaces",
              "- HTTP endpoints: 2\n  - GET /orders\n  - <img src=x onerror=alert(1)>",
              "## Modernization posture",
              "- Score: 42/100",
              "### Dependency analysis",
              "- Status: completed",
              "## Evidence quality",
              "- Graph size: 12 nodes, 5 edges",
            ].join("\n\n"),
          };
        return {
          run,
          cursor: 2,
          diagnostics: [],
          events: [analysis(1, "8"), analysis(2, "21")],
          topology: {
            kind: "modernization",
            version: "1",
            historical: true,
            nodes: [],
            edges: [],
          },
        };
      },
    }));
    vi.stubGlobal("fetch", fetcher);
    vi.stubGlobal("EventSource", Stream);
    const { container } = render(<App />);
    const link = await screen.findByRole("link", {
      name: "View project summary",
    });
    const tabs = screen.getByRole("tablist", { name: "Run evidence" });
    expect(link.compareDocumentPosition(tabs)).toBe(
      Node.DOCUMENT_POSITION_FOLLOWING,
    );
    const line = within(
      screen.getByRole("region", { name: "Project overview" }),
    );
    await line.findByText("Initial project · Maven · Java 8 · Spring Boot");
    expect(screen.queryByRole("link", { name: "View full summary" })).toBeNull();
    expect(
      fetcher.mock.calls.some(([path]) => path === "/api/project-summary"),
    ).toBe(false);
    fireEvent.click(link);
    expect(
      await screen.findByRole("row", { name: "petclinic-web 8 —" }),
    ).toBeTruthy();
    expect(
      screen.queryByRole("row", { name: "petclinic-web 21 —" }),
    ).toBeNull();
    const panel = within(
      screen.getByRole("region", { name: "Project summary" }),
    );
    if (saved) {
      expect(await panel.findByText("Layered Spring REST")).toBeTruthy();
      expect(panel.getByText("Controller → Service → Repository")).toBeTruthy();
      expect(panel.getByText("HTTP endpoints")).toBeTruthy();
      expect(panel.getByText("2")).toBeTruthy();
      expect(panel.queryByRole("region", { name: "Full summary" })).toBeNull();
      expect(panel.queryByText("GET /orders")).toBeNull();

      const fullLink = panel.getByRole("link", {
        name: "View full summary",
      });
      fireEvent.click(fullLink);
      const fullReport = within(
        panel.getByRole("region", { name: "Full summary" }),
      );
      expect(
        await fullReport.findByRole("heading", { name: "External interfaces" }),
      ).toBeTruthy();
      expect(panel.getByRole("row", { name: "petclinic-web 8 —" })).toBeTruthy();
      expect(fullReport.getByText("GET /orders")).toBeTruthy();
      expect(fullReport.getByText("<img src=x onerror=alert(1)>")).toBeTruthy();
      expect(container.querySelector("img[src='x']")).toBeNull();
      expect(fullReport.queryByText(/42\/100/)).toBeNull();
      expect(fullReport.queryByRole("heading", { name: "Modernization posture" })).toBeNull();
      expect(fullReport.queryByRole("heading", { name: "Dependency analysis" })).toBeNull();
      expect(fullReport.getByRole("heading", { name: "Evidence quality" })).toBeTruthy();
      expect(
        fetcher.mock.calls.filter(([path]) => path === "/api/project-summary"),
      ).toHaveLength(1);
      fireEvent.click(panel.getByRole("link", { name: "Hide full summary" }));
      expect(
        panel.queryByRole("heading", { name: "External interfaces" }),
      ).toBeNull();
    } else {
      expect(panel.queryByRole("link", { name: "View full summary" })).toBeNull();
      expect(
        panel.queryByRole("heading", { name: "Architecture highlights" }),
      ).toBeNull();
      expect(
        fetcher.mock.calls.some(([path]) => path === "/api/project-summary"),
      ).toBe(false);
    }
    fireEvent.click(panel.getByRole("button", { name: "Close project summary" }));
    expect(document.activeElement).toBe(link);
  },
);

it("shows review findings and distinguishes unavailable reviews when the node is clicked", async () => {
  const run: Run = {
    run_id: "a".repeat(32),
    profile: null,
    kind: "migration",
    parent_run_id: null,
    parent_execution_id: null,
    status: "completed",
    first_seen: null,
    last_seen: null,
    event_count: 3,
    diagnostics: [],
  };
  const reports = [
    { findings: [{ path: "src/Example.java", line: 12, message: "The fix changes return values." }] },
    { findings: [], unavailable_reason: "The review agent timed out." },
    { findings: [] },
  ];
  const snapshot = {
    run,
    cursor: 3,
    diagnostics: [],
    topology: {
      kind: "migration", version: "1", historical: true,
      nodes: [{ id: "review", label: "review" }], edges: [],
    },
    events: reports.map((report, i) => ({
      schema_version: 1, run_id: run.run_id, sequence: i + 1,
      event_id: `event-${i}`, execution_id: `visit-${i}`,
      phase: "review", lifecycle: "completed", generation: 1,
      timestamp: "2026-12-14T11:00:00Z",
      repair_review: { agent: "pi", repairs: ["deterministic", "ai"], ...report },
    })),
  };
  vi.stubGlobal("EventSource", Stream);
  vi.stubGlobal("fetch", vi.fn(async (path: string) => ({
    ok: true,
    json: async () => path === "/api/runs" ? { runs: [run], diagnostics: [] } : snapshot,
  })));
  render(<App />);
  fireEvent.click(await screen.findByRole("button", { name: "Open Review node" }));
  expect(screen.getByText("src/Example.java:12")).toBeTruthy();
  expect(screen.getByText("The fix changes return values.")).toBeTruthy();
  expect(screen.getAllByText(/Pi · Deterministic repair, AI repair/)).toHaveLength(3);
  expect(screen.getByText("The review agent timed out.")).toBeTruthy();
  expect(screen.getByText("No findings.")).toBeTruthy();
});
