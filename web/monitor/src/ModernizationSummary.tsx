import { AlertCircle, ArrowRight, Check, Circle } from "lucide-react";
import type { ReactNode } from "react";
import type { FindingsReport } from "./api";
import { version } from "./ProgressSummary";
import { Scorecard } from "./Scorecard";
import {
  duration,
  label,
  outcomeLabel,
  type CoverageResult,
  type MonitorEvent,
  type summarize,
} from "./state";

export function modernizationReadings(events: MonitorEvent[]) {
  const readings = events.filter(
    (event) =>
      (event.phase === "analyze" || event.phase === "verify") &&
      event.lifecycle === "completed" &&
      event.analysis,
  );
  const [first] = readings;
  const last = readings.at(-1);
  const starting = first?.analysis;
  const current = last === first ? null : last?.analysis;
  const components = [
    { name: "JDK", key: "java" },
    { name: "Spring Boot", key: "spring_boot" },
  ] as const;
  return {
    starting,
    current,
    rows: components.flatMap(({ name, key }) => {
      const before = version(starting, key);
      const after = version(current, key);
      return before !== "Unavailable" ||
        after !== "Unavailable" ||
        (key === "spring_boot" &&
          (starting?.spring_boot_detected || current?.spring_boot_detected))
        ? [{ name, before, after }]
        : [];
    }),
  };
}

export function outstandingFindings(report: FindingsReport | undefined) {
  return report?.findings.filter(
    (finding) =>
      finding.status !== "fixed" &&
      finding.fingerprint !== "sonarqube:coverage",
  );
}

export function RunVerdict({
  status,
  confirmedSuccess,
  blockingReason,
  findings,
  reviewAction,
}: {
  status: string;
  confirmedSuccess: boolean;
  blockingReason?: string | null;
  findings: ReturnType<typeof outstandingFindings>;
  reviewAction?: ReactNode;
}) {
  const success = status === "completed_with_findings" || confirmedSuccess;
  const blocking = status === "review_required";
  const failed = status === "failed";
  const tone = success
    ? "success"
    : blocking
      ? "warning"
      : failed
        ? "failure"
        : "neutral";
  const Icon = success ? Check : blocking || failed ? AlertCircle : Circle;
  const severity = new Map<string, number>();
  for (const finding of findings ?? []) {
    if (finding.severity) {
      severity.set(finding.severity, (severity.get(finding.severity) ?? 0) + 1);
    }
  }
  return (
    <section className="run-verdict" aria-label="Run outcome">
      <div className={`verdict-row ${tone}`}>
        <span className="verdict-icon">
          <Icon size={17} aria-hidden="true" />
        </span>
        <div>
          <h2>
            {success
              ? "Upgrade succeeded"
              : status === "unknown"
                ? "Outcome unconfirmed"
                : outcomeLabel(status)}
          </h2>
          {success && <p>Refinery verified the required upgrade objectives.</p>}
          {!success && blockingReason && <p role="alert">{blockingReason}</p>}
        </div>
      </div>
      {reviewAction && (
        <div className="verdict-row warning">
          <span className="verdict-icon">
            <AlertCircle size={17} aria-hidden="true" />
          </span>
          <div>
            <h3>
              {findings?.length
                ? `${findings.length} ${findings.length === 1 ? "finding needs" : "findings need"} your review`
                : "Findings need your review"}
            </h3>
            <p>
              {success
                ? "You can review and address these findings after the upgrade."
                : "Review the findings for details about the incomplete upgrade."}
            </p>
            {severity.size > 0 && (
              <ul
                className="finding-severities"
                aria-label="Finding severities"
              >
                {[...severity].map(([level, count]) => (
                  <li key={level} data-severity={level}>
                    {count} {label(level)}
                  </li>
                ))}
              </ul>
            )}
          </div>
          {reviewAction}
        </div>
      )}
    </section>
  );
}

export function RunComparison({
  readings: { starting, current, rows },
  onOpenChanges,
  javaTarget,
}: {
  readings: ReturnType<typeof modernizationReadings>;
  onOpenChanges: () => void;
  javaTarget?: string;
}) {
  return (
    <div className="run-comparison">
      <section className="summary-card">
        <div className="summary-card-heading">
          <h3>What changed</h3>
          <button
            type="button"
            className="summary-text-button"
            onClick={onOpenChanges}
          >
            View changes <ArrowRight size={14} aria-hidden="true" />
          </button>
        </div>
        {rows.length ? (
          <table className="summary-versions">
            <thead>
              <tr>
                <th scope="col">Component</th>
                <th scope="col">Before</th>
                <th scope="col">Latest</th>
                <th scope="col">Status</th>
              </tr>
            </thead>
            <tbody>
              {rows.map(({ name, before, after }) => (
                <tr key={name}>
                  <th scope="row">{name}</th>
                  <td>{before}</td>
                  <td>{after}</td>
                  <td>
                    {after === "Unavailable"
                      ? "Awaiting reading"
                      : name === "JDK" && after === javaTarget
                        ? "Target reached"
                        : before === "Unavailable"
                          ? "Observed"
                          : before === after
                            ? "Unchanged"
                            : "Changed"}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        ) : (
          <p>No component versions recorded yet.</p>
        )}
      </section>
      <Scorecard
        assessments={[]}
        readings={[
          starting?.assessment_score ?? null,
          current?.assessment_score ?? null,
        ]}
        compact
      />
    </div>
  );
}

export function TestSafetyNet({
  initial,
  latest,
  verified,
  onOpenTests,
}: {
  initial: CoverageResult;
  latest?: CoverageResult | null;
  verified: boolean;
  onOpenTests: () => void;
}) {
  const facts = [
    { name: "Line coverage", key: "line_percent" },
    { name: "Branch coverage", key: "branch_percent" },
  ] as const;
  const format = (value: number) =>
    `${value.toLocaleString(undefined, { maximumFractionDigits: 1 })}%`;
  return (
    <section className="summary-card run-test-safety">
      <div className="summary-card-heading">
        <h3>Test safety net</h3>
        <button
          type="button"
          className="summary-text-button"
          onClick={onOpenTests}
        >
          Test evidence <ArrowRight size={14} aria-hidden="true" />
        </button>
      </div>
      <div className="run-test-readings">
        {verified && (
          <div>
            <span>Final build and tests</span>
            <strong>Passed</strong>
            <small>Verified after migration</small>
          </div>
        )}
        {facts.map(({ name, key }) => {
          const before = initial.status === "available" ? initial[key] : null;
          const after = latest?.status === "available" ? latest[key] : null;
          if (before == null && after == null) return null;
          return (
            <div key={name}>
              <span>{name}</span>
              <strong>
                {before != null && after != null
                  ? `${format(before)} → ${format(after)}`
                  : format((before ?? after)!)}
              </strong>
              <small>
                {before != null && after != null
                  ? "Before → after migration"
                  : before != null
                    ? "Before migration"
                    : "After migration"}
              </small>
            </div>
          );
        })}
      </div>
      {initial.status !== "available" && latest?.status !== "available" && (
        <p className="subtle">
          {initial.reason || "No coverage measurement is available."}
        </p>
      )}
    </section>
  );
}

export function RunDetails({
  summary,
  started,
  completed,
}: {
  summary: ReturnType<typeof summarize>;
  started?: string | null;
  completed?: string | null;
}) {
  const tokens = summary.tokens?.toLocaleString();
  const tokenSplit =
    summary.inputTokens != null && summary.outputTokens != null
      ? ` (${summary.inputTokens.toLocaleString()} in · ${summary.outputTokens.toLocaleString()} out)`
      : null;
  const time = (value: string) =>
    new Date(value).toLocaleTimeString(undefined, {
      hour: "numeric",
      minute: "2-digit",
    });
  const cost = summary.cost?.toLocaleString(undefined, {
    style: "currency",
    currency: "USD",
  });
  return (
    <section
      className="summary-run-details"
      aria-labelledby="summary-run-details-title"
    >
      <h3 id="summary-run-details-title">Run details</h3>
      <dl>
        <div>
          <dt>Verified recipes</dt>
          <dd>{summary.recipes.toLocaleString()}</dd>
        </div>
        <div>
          <dt>Execution errors</dt>
          <dd>{summary.errors.toLocaleString()}</dd>
          <dd className="summary-metric-note">Recorded in this workflow</dd>
        </div>
        <div>
          <dt>{summary.elapsed == null ? "Recorded time" : "Duration"}</dt>
          <dd>{duration(summary.elapsed ?? summary.recordedSpan)}</dd>
          {started && completed && (
            <dd className="summary-metric-note">
              {time(started)} – {time(completed)}
            </dd>
          )}
        </div>
        <div>
          <dt>
            {summary.costPartial && cost
              ? "Partial cost estimate"
              : "Estimated cost"}
          </dt>
          <dd>{cost ?? "Unavailable"}</dd>
          {tokens && (
            <dd className="summary-metric-note">
              {tokens} tokens{tokenSplit}
            </dd>
          )}
        </div>
      </dl>
    </section>
  );
}
