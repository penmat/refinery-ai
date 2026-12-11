// @vitest-environment jsdom
import { cleanup, render, screen, within } from "@testing-library/react";
import { afterEach, expect, it } from "vitest";
import { ProgressSummary } from "./ProgressSummary";
import type { CoverageResult, MonitorEvent } from "./state";

afterEach(cleanup);
const unavailable: CoverageResult = {
  status: "unavailable",
  line_percent: null,
  branch_percent: null,
  reason: "No initial test coverage was recorded for this run.",
};
const reading = (
  sequence: number,
  java: string | null,
  boot: string | null,
  overall: number | null,
): MonitorEvent => ({
  schema_version: 1,
  run_id: "run",
  sequence,
  timestamp: `2026-12-02T12:0${sequence}:00Z`,
  event_id: String(sequence),
  execution_id: String(sequence),
  phase: "analyze",
  lifecycle: "completed",
  generation: 0,
  analysis: {
    java_version: java,
    spring_boot_version: boot,
    frameworks: [],
    assessment_score:
      overall === null
        ? null
        : {
            assessment_id: String(sequence),
            created_at: "2026-12-02T12:00:00Z",
            profile_fingerprint: "same",
            completeness: 0.75,
            overall,
            categories: { platform: overall },
            deductions: [],
          },
  },
});
it("keeps the baseline through streaming and resume while updating observed versions and scores", () => {
  const first = reading(1, "8", "2.2", 42);
  const { rerender } = render(
    <ProgressSummary coverage={unavailable} events={[first]} />,
  );
  expect(
    within(screen.getByRole("row", { name: /JDK/ })).getAllByText("8"),
  ).toHaveLength(2);
  const last = { ...reading(2, "21", "3.5", 76), generation: 1 };
  rerender(
    <ProgressSummary
      coverage={unavailable}
      events={[
        first,
        last,
        { ...reading(3, null, null, null), lifecycle: "started" },
      ]}
    />,
  );
  expect(screen.getByRole("row", { name: "JDK 8 21" })).toBeTruthy();
  expect(screen.getByRole("row", { name: "Spring Boot 2.2 3.5" })).toBeTruthy();
  expect(screen.getByText("+34 points")).toBeTruthy();
  expect(screen.getByText(/Last observed/)).toBeTruthy();
});
it("does not retain old values when the latest completed analysis has missing data", () => {
  render(
    <ProgressSummary
      coverage={unavailable}
      events={[reading(1, "8", "2.2", 42), reading(2, null, null, null)]}
    />,
  );
  expect(screen.getByRole("row", { name: "JDK 8 Unavailable" })).toBeTruthy();
  expect(
    screen.getByRole("row", { name: "Spring Boot 2.2 Unavailable" }),
  ).toBeTruthy();
  expect(screen.getByText("Current assessment unavailable")).toBeTruthy();
  expect(screen.queryByText("No change")).toBeNull();
});
it("shows mixed module versions and omits Boot when never detected", () => {
  const event = reading(1, "21", null, null);
  event.analysis!.module_versions = { a: { java: "17" }, b: { java: "21" } };
  render(<ProgressSummary coverage={unavailable} events={[event]} />);
  expect(screen.getAllByText("Mixed: 17, 21")).toHaveLength(2);
  expect(screen.queryByText("Spring Boot")).toBeNull();
});
it("does not fabricate a baseline score for historical runs", () => {
  render(
    <ProgressSummary
      coverage={unavailable}
      events={[reading(1, "8", null, null), reading(2, "21", null, 76)]}
    />,
  );
  expect(
    within(
      screen.getByRole("button", { name: /Modernization score/ }),
    ).getByText("76/100"),
  ).toBeTruthy();
  expect(screen.getByText("Starting assessment unavailable")).toBeTruthy();
});
it("withholds delta when scoring profiles change", () => {
  const last = reading(2, "21", null, 76);
  last.analysis!.assessment_score!.profile_fingerprint = "different";
  render(
    <ProgressSummary
      coverage={unavailable}
      events={[reading(1, "8", null, 42), last]}
    />,
  );
  expect(screen.getByText("Scoring profiles differ")).toBeTruthy();
  expect(screen.queryByText("+34 points")).toBeNull();
});

it("shows detected Boot even when its version is unavailable", () => {
  const event = reading(1, "17", null, null);
  event.analysis!.frameworks = ["Spring Boot"];
  render(<ProgressSummary coverage={unavailable} events={[event]} />);
  expect(
    screen.getByRole("row", { name: "Spring Boot Unavailable Unavailable" }),
  ).toBeTruthy();
});
it("describes missing endpoints without claiming intermediate scores never existed", () => {
  render(
    <ProgressSummary
      coverage={unavailable}
      events={[
        reading(1, "8", null, null),
        reading(2, "17", null, 62),
        reading(3, "21", null, null),
      ]}
    />,
  );
  expect(
    screen.queryByText("No assessment scores recorded for this run."),
  ).toBeNull();
  expect(
    screen.getByText("Starting and current assessments unavailable."),
  ).toBeTruthy();
});

it("updates the summary from pending to measured coverage and keeps unavailable metrics explicit", () => {
  const events = [reading(1, "9", null, 51), reading(2, "21", null, 88)];
  const { rerender } = render(
    <ProgressSummary
      events={events}
      coverage={{
        status: "pending",
        line_percent: null,
        branch_percent: null,
        reason: "Collecting initial test coverage.",
      }}
    />,
  );
  expect(screen.getByText("Line coverage: Not yet collected")).toBeTruthy();
  rerender(
    <ProgressSummary
      events={events}
      coverage={{
        status: "available",
        line_percent: 67,
        branch_percent: 22,
        reason: "",
      }}
    />,
  );
  expect(screen.getByText("Line coverage: 67%")).toBeTruthy();
  expect(screen.getByText("Branch coverage: 22%")).toBeTruthy();
  expect(screen.getByText("Measured once before migrations.")).toBeTruthy();
  rerender(
    <ProgressSummary
      events={events}
      coverage={{
        status: "available",
        line_percent: 0,
        branch_percent: null,
        reason: "No measurable branches.",
      }}
    />,
  );
  const initial = within(
    screen.getByRole("group", { name: "Initial test coverage" }),
  );
  expect(initial.getByText("Line coverage: 0%")).toBeTruthy();
  expect(initial.getByText("Branch coverage: Unavailable")).toBeTruthy();
  expect(initial.getByText("No measurable branches.")).toBeTruthy();
  rerender(<ProgressSummary events={events} coverage={unavailable} />);
  expect(initial.getByText("Line coverage: Unavailable")).toBeTruthy();
  expect(screen.getByText(unavailable.reason)).toBeTruthy();
});

it("shows the final verification reading and its measured test coverage", () => {
  const final = { ...reading(3, "21", "3.5", 83), phase: "verify" };
  final.analysis!.assessment_score!.test_coverage = {
    status: "available",
    line_percent: 88.4,
    branch_percent: 71.1,
    reason: "",
  };
  render(
    <ProgressSummary
      coverage={unavailable}
      events={[reading(1, "8", "2.6", 52), reading(2, "21", "3.5", 80), final]}
    />,
  );
  expect(
    within(
      screen.getByRole("button", { name: /Modernization score/ }),
    ).getByText("83/100"),
  ).toBeTruthy();
  expect(screen.getByText("Line coverage: 88.4%")).toBeTruthy();
  expect(screen.getByText("Branch coverage: 71.1%")).toBeTruthy();
});
