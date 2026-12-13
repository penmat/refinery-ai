import { InitialTestCoverage } from "./InitialTestCoverage";
import { Scorecard } from "./Scorecard";
import type { AnalysisSummary, CoverageResult, MonitorEvent } from "./state";

export function version(
  analysis: AnalysisSummary | null | undefined,
  component: "java" | "spring_boot",
) {
  if (!analysis) return "Unavailable";
  const modules = Object.values(analysis.module_versions ?? {});
  const versions = [
    ...new Set(
      modules
        .map((module) => module[component])
        .filter((value): value is string => !!value),
    ),
  ].sort();
  if (versions.length > 1) return `Mixed: ${versions.join(", ")}`;
  if (
    component === "java" &&
    versions.length &&
    modules.some((module) => !module.java)
  ) {
    return `${versions[0]} · some modules unknown`;
  }
  return (
    versions[0] ??
    (component === "java"
      ? analysis.java_version
      : analysis.spring_boot_version) ??
    "Unavailable"
  );
}

export function ProgressSummary({
  events,
  coverage,
}: {
  events: MonitorEvent[];
  coverage: CoverageResult;
}) {
  const readings = events.filter(
    (event) =>
      (event.phase === "analyze" || event.phase === "verify") &&
      event.lifecycle === "completed",
  );
  const starting = readings[0];
  const current = readings.at(-1);
  const hasBoot = readings.some(
    (event) =>
      version(event.analysis, "spring_boot") !== "Unavailable" ||
      event.analysis?.spring_boot_detected ||
      event.analysis?.frameworks.some((name) => /^spring[ -]boot$/i.test(name)),
  );
  return (
    <section className="progress-summary" aria-label="Modernization progress">
      <div className="progress-summary-heading">
        <h3>Project progress</h3>
        <span>
          {current
            ? `Last observed ${new Date(current.timestamp).toLocaleString()}`
            : "Waiting for first analysis"}
        </span>
      </div>
      <table className="version-summary">
        <thead>
          <tr>
            <th>Component</th>
            <th>Starting</th>
            <th>Current</th>
          </tr>
        </thead>
        <tbody>
          <tr>
            <th scope="row">JDK</th>
            <td>{version(starting?.analysis, "java")}</td>
            <td>{version(current?.analysis, "java")}</td>
          </tr>
          {hasBoot && (
            <tr>
              <th scope="row">Spring Boot</th>
              <td>{version(starting?.analysis, "spring_boot")}</td>
              <td>{version(current?.analysis, "spring_boot")}</td>
            </tr>
          )}
        </tbody>
      </table>
      <InitialTestCoverage coverage={coverage} />
      <Scorecard
        assessments={[]}
        readings={[
          starting?.analysis?.assessment_score ?? null,
          current?.analysis?.assessment_score ?? null,
        ]}
      />
    </section>
  );
}
