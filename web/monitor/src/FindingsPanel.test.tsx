// @vitest-environment jsdom
import { afterEach, expect, it, vi } from "vitest";
import {
  cleanup,
  render,
  screen,
  waitFor,
  fireEvent,
} from "@testing-library/react";
import { FindingsPanel } from "./FindingsPanel";

afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
});
const report = {
  run_id: "a".repeat(32),
  generation: 0,
  message: "Executable objectives verified; remaining findings require review",
  findings: [
    {
      fingerprint: "one",
      status: "unsupported",
      severity: "high",
      analyzer: "sonarqube",
      rule: "java:S123",
      path: "src/App.java",
      line: "42",
      message: "Validate this input",
      reason: "No automatic recipe covers this rule",
    },
    { fingerprint: "two", status: "fixed", message: "Removed finding" },
  ],
  limitations: ["Dependency scan incomplete"],
  objectives: [
    {
      id: "manual-security-review",
      status: "advisory",
      reason: "Review dependency ownership",
    },
    { id: "java", status: "satisfied", reason: "Java 21 verified" },
  ],
};

it("shows unresolved findings, locations and reasons, plus coverage gaps and objectives", async () => {
  vi.stubGlobal("fetch", async () => ({ ok: true, json: async () => report }));
  render(
    <FindingsPanel runId={report.run_id} generation={0} onClose={() => {}} />,
  );
  expect(await screen.findByText("Validate this input")).toBeTruthy();
  expect(screen.getByText("src/App.java:42")).toBeTruthy();
  expect(screen.getByText(/java:S123/)).toBeTruthy();
  expect(screen.getByText("No automatic recipe covers this rule")).toBeTruthy();
  expect(screen.getByText("Dependency scan incomplete")).toBeTruthy();
  expect(screen.getByText("Review dependency ownership")).toBeTruthy();
  expect(screen.queryByText("Removed finding")).toBeNull();
  expect(screen.queryByText("Java 21 verified")).toBeNull();
});

it.each([404, 422, 500])(
  "explains unavailable report (%s) without claiming the run is clean",
  async (status) => {
    vi.stubGlobal("fetch", async () => ({ ok: false, status }));
    render(
      <FindingsPanel runId={report.run_id} generation={0} onClose={() => {}} />,
    );
    expect(await screen.findByRole("alert")).toBeTruthy();
    expect(
      screen.queryByText("No remaining findings were recorded."),
    ).toBeNull();
    if (status === 404)
      expect(screen.getByRole("alert").textContent).toContain(
        "No findings report was saved",
      );
  },
);

it("distinguishes an empty recorded report from missing data", async () => {
  vi.stubGlobal("fetch", async () => ({
    ok: true,
    json: async () => ({
      ...report,
      findings: [],
      limitations: [],
      objectives: [],
    }),
  }));
  render(
    <FindingsPanel runId={report.run_id} generation={0} onClose={() => {}} />,
  );
  expect(
    await screen.findByText("No remaining findings were recorded."),
  ).toBeTruthy();
});

it("ignores a delayed report from a previous selection", async () => {
  let resolveOld!: (response: unknown) => void;
  const old = new Promise((resolve) => {
    resolveOld = resolve;
  });
  vi.stubGlobal("fetch", async (url: string) =>
    url.includes("generation=0")
      ? old
      : {
          ok: true,
          json: async () => ({
            ...report,
            generation: 1,
            findings: [],
            limitations: ["Latest scan gap"],
            objectives: [],
          }),
        },
  );
  const { rerender } = render(
    <FindingsPanel runId={report.run_id} generation={0} onClose={() => {}} />,
  );
  rerender(
    <FindingsPanel runId={report.run_id} generation={1} onClose={() => {}} />,
  );
  await screen.findByText("Latest scan gap");
  resolveOld({ ok: true, json: async () => report });
  await waitFor(() =>
    expect(screen.queryByText("Validate this input")).toBeNull(),
  );
  expect(screen.getByText("Latest scan gap")).toBeTruthy();
});

it("separates deferred optional work and provides evidence and an attempt link", async () => {
  const opened: string[] = [];
  vi.stubGlobal("fetch", async () => ({
    ok: true,
    json: async () => ({
      ...report,
      objectives: [
        {
          id: "mysql",
          status: "deferred",
          title: "MySQL driver",
          target: "com.mysql:mysql-connector-j 8.2.0",
          observed: "9.7.0",
          reason: "Optional; no remaining migration depends on it.",
          next_action:
            "Compare the planned target with the current dependency evidence.",
          previous_run_id: "b".repeat(32),
        },
      ],
    }),
  }));
  render(
    <FindingsPanel
      runId={report.run_id}
      generation={0}
      onClose={() => {}}
      onOpenRun={(id) => opened.push(id)}
    />,
  );
  expect(
    await screen.findByRole("heading", { name: "Deferred optional work (1)" }),
  ).toBeTruthy();
  expect(screen.getByText("MySQL driver")).toBeTruthy();
  expect(screen.getByText("com.mysql:mysql-connector-j 8.2.0")).toBeTruthy();
  expect(screen.getByText("9.7.0")).toBeTruthy();
  expect(
    screen.getByText(
      "Compare the planned target with the current dependency evidence.",
    ),
  ).toBeTruthy();
  expect(
    screen.queryByRole("heading", { name: "Objectives requiring review" }),
  ).toBeNull();
  fireEvent.click(
    screen.getByRole("button", { name: "View previous migration attempt" }),
  );
  expect(opened).toEqual(["b".repeat(32)]);
});

it("summarizes remaining SonarQube findings across review categories", async () => {
  const finding = (rule: string) => ({
    fingerprint: rule,
    analyzer: "sonarqube",
    rule,
    status: "needs_review",
  });
  vi.stubGlobal("fetch", async () => ({
    ok: true,
    json: async () => ({
      ...report,
      findings: [
        finding("java:S4488"),
        { ...finding("java:S4488"), fingerprint: "second mapping" },
        finding("java:S5838"),
        finding("java:S1128"),
        finding("java:S8975"),
        finding("java:S4502"),
        finding("java:S123"),
        {
          ...finding("java:S4488"),
          fingerprint: "third mapping",
          status: "fixed",
        },
        { ...finding("coverage"), fingerprint: "sonarqube:coverage", rule: "" },
        { ...finding("dependency"), analyzer: "dependencies" },
      ],
    }),
  }));
  render(
    <FindingsPanel
      runId={report.run_id}
      generation={0}
      view="summary"
      onClose={() => {}}
    />,
  );
  expect(
    await screen.findByText("7 remaining SonarQube findings"),
  ).toBeTruthy();
  for (const name of [
    "Modernization",
    "Test idioms",
    "General cleanup",
    "Correctness and application behavior",
    "Security review",
    "Other SonarQube findings",
  ]) {
    expect(screen.getByRole("rowheader", { name })).toBeTruthy();
  }
  const modernization = screen.getByRole("rowheader", {
    name: "Modernization",
  });
  expect(modernization.parentElement?.textContent).toContain("2");
  expect(screen.getByText("HTTP mapping annotations")).toBeTruthy();
  expect(
    screen.getByText("SonarQube coverage could not be confirmed."),
  ).toBeTruthy();
  expect(screen.queryByText("Dependency scan incomplete")).toBeNull();
});
