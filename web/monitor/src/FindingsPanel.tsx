import { useEffect, useRef, useState } from "react";
import { X } from "lucide-react";
import { getFindings, type FindingsReport } from "./api";
import { FindingsSummary } from "./FindingsSummary";
import { label } from "./state";

export type FindingsView = "summary" | "details";

export function useFindingsReport(runId?: string, generation?: number) {
  const key =
    runId != null && generation != null ? `${runId}:${generation}` : null;
  const [result, setResult] = useState<{
    key: string;
    report?: FindingsReport;
    error?: string;
  } | null>(null);
  const [retry, setRetry] = useState(0);

  useEffect(() => {
    if (key == null || runId == null || generation == null) return;
    const controller = new AbortController();
    void getFindings(runId, generation, controller.signal)
      .then((report) => {
        if (!controller.signal.aborted) setResult({ key, report });
      })
      .catch((failure: unknown) => {
        if (!controller.signal.aborted) {
          setResult({
            key,
            error:
              failure instanceof Error
                ? failure.message
                : "The findings report could not be read.",
          });
        }
      });
    return () => controller.abort();
  }, [key, runId, generation, retry]);

  return {
    report: result?.key === key ? result?.report : undefined,
    error: result?.key === key ? result?.error : undefined,
    retry: () => {
      setResult(null);
      setRetry((value) => value + 1);
    },
  };
}

type FindingsPanelProps = {
  runId: string;
  generation: number;
  onClose: () => void;
  onOpenRun?: (runId: string) => void;
  view?: FindingsView;
};

export function FindingsPanel(props: FindingsPanelProps) {
  const resource = useFindingsReport(props.runId, props.generation);
  return <FindingsReportPanel {...props} resource={resource} />;
}

export function FindingsReportPanel({
  runId,
  generation,
  onClose,
  onOpenRun,
  view = "details",
  resource: { report, error, retry },
  focusHeading = true,
  onChangeView,
}: FindingsPanelProps & {
  resource: ReturnType<typeof useFindingsReport>;
  focusHeading?: boolean;
  onChangeView?: (view: FindingsView, trigger: HTMLAnchorElement) => void;
}) {
  const heading = useRef<HTMLHeadingElement>(null);
  useEffect(() => {
    if (!focusHeading) return;
    heading.current?.focus({ preventScroll: true });
    heading.current?.scrollIntoView?.({ block: "nearest" });
  }, [runId, generation, view, focusHeading]);
  const findings =
    report?.findings.filter((finding) => finding.status !== "fixed") ?? [];
  const objectives =
    report?.objectives.filter(
      (objective) => objective.status !== "satisfied",
    ) ?? [];
  return (
    <section
      id="run-findings"
      className="panel findings-panel"
      aria-labelledby="findings-heading"
    >
      <div className="panel-heading">
        <h3 id="findings-heading" tabIndex={-1} ref={heading}>
          {view === "summary"
            ? "Findings summary"
            : "Findings requiring review"}
        </h3>
        <button aria-label="Close findings" onClick={onClose}>
          <X size={15} />
        </button>
      </div>
      <div className="findings-content">
        {onChangeView && (
          <nav className="findings-views" aria-label="Findings view">
            {(["summary", "details"] as const).map((option) => (
              <a
                key={option}
                href="#run-findings"
                aria-current={view === option ? "true" : undefined}
                onClick={(event) => {
                  event.preventDefault();
                  onChangeView(option, event.currentTarget);
                }}
              >
                {option === "summary" ? "View summary" : "View detailed list"}
              </a>
            ))}
          </nav>
        )}
        <p className="finding-meta">Execution attempt {generation + 1}</p>
        {!report && !error && <p role="status">Loading findings…</p>}
        {error && (
          <>
            <p role="alert">{error}</p>
            <button className="findings-retry" onClick={retry}>
              Try again
            </button>
          </>
        )}
        {report && view === "summary" && (
          <FindingsSummary findings={findings} />
        )}
        {report && view === "details" && (
          <>
            <p className="findings-summary">{report.message}</p>
            {!findings.length &&
              !objectives.length &&
              !report.limitations.length && (
                <p>No remaining findings were recorded.</p>
              )}
            {!!findings.length && (
              <>
                <h4>Remaining findings ({findings.length})</h4>
                <ul className="findings-list">
                  {findings.map((finding, index) => (
                    <li key={finding.fingerprint || index}>
                      <strong>
                        {finding.message ||
                          finding.rule ||
                          "Finding requires review"}
                      </strong>
                      <p className="finding-meta">
                        {[
                          finding.severity,
                          finding.analyzer,
                          finding.rule,
                          finding.status && label(finding.status),
                        ]
                          .filter(Boolean)
                          .join(" · ")}
                      </p>
                      {finding.path && (
                        <code>
                          {finding.path}
                          {finding.line ? `:${finding.line}` : ""}
                        </code>
                      )}
                      {finding.reason && <p>{finding.reason}</p>}
                    </li>
                  ))}
                </ul>
              </>
            )}
            {!!report.limitations.length && (
              <>
                <h4>Limitations and coverage gaps</h4>
                <ul className="findings-list">
                  {report.limitations.map((limitation, index) => (
                    <li key={index}>{limitation}</li>
                  ))}
                </ul>
              </>
            )}
            {[
              {
                heading: "Deferred optional work",
                items: objectives.filter((o) => o.status === "deferred"),
              },
              {
                heading: "Objectives requiring review",
                items: objectives.filter((o) => o.status !== "deferred"),
              },
            ]
              .filter((group) => group.items.length)
              .map((group) => (
                <section key={group.heading}>
                  <h4>
                    {group.heading}
                    {group.heading === "Deferred optional work"
                      ? ` (${group.items.length})`
                      : ""}
                  </h4>
                  {group.heading === "Deferred optional work" && (
                    <p>
                      These items were set aside so independent migrations could
                      continue. They have not been marked complete.
                    </p>
                  )}
                  <ul className="findings-list">
                    {group.items.map((objective, index) => (
                      <li key={objective.id || index}>
                        <strong>{objective.title || objective.id}</strong>
                        <span className="finding-meta">
                          {label(objective.status ?? "unknown")}
                        </span>
                        <p>{objective.reason}</p>
                        {(objective.target || objective.observed) && (
                          <dl>
                            {objective.target && (
                              <>
                                <dt>Planned target</dt>
                                <dd>{objective.target}</dd>
                              </>
                            )}
                            {objective.observed && (
                              <>
                                <dt>Observed</dt>
                                <dd>{objective.observed}</dd>
                              </>
                            )}
                          </dl>
                        )}
                        {objective.next_action && (
                          <p>
                            <strong>Next action: </strong>
                            {objective.next_action}
                          </p>
                        )}
                        {objective.previous_run_id && onOpenRun && (
                          <button
                            className="findings-retry"
                            onClick={() => onOpenRun(objective.previous_run_id)}
                          >
                            View previous migration attempt
                          </button>
                        )}
                      </li>
                    ))}
                  </ul>
                </section>
              ))}
          </>
        )}
      </div>
    </section>
  );
}
