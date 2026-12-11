import { useEffect, useRef, useState } from "react";
import { X } from "lucide-react";
import { getProjectSummary, type ProjectSummaryReport } from "./api";
import type { AnalysisSummary } from "./state";

function SummaryContent({ markdown }: { markdown: string }) {
  return markdown
    .trim()
    .split(/\r?\n(?:[ \t]*\r?\n)+/)
    .map((block, index) => {
      const lines = block.split(/\r?\n/);
      if (lines[0].startsWith("# ")) return null;
      if (lines[0].startsWith("## "))
        return <h4 key={index}>{lines[0].slice(3)}</h4>;
      if (lines[0].startsWith("### "))
        return <h5 key={index}>{lines[0].slice(4)}</h5>;
      const firstBullet = lines.findIndex((line) => /^\s*- /.test(line));
      const text = firstBullet < 0 ? lines : lines.slice(0, firstBullet);
      const bullets = firstBullet < 0 ? [] : lines.slice(firstBullet);
      return (
        <div key={index}>
          {!!text.length && <p>{text.join("\n")}</p>}
          {!!bullets.length && (
            <ul>
              {bullets.map((line, bullet) => (
                <li
                  key={bullet}
                  className={line.startsWith(" ") ? "indented" : undefined}
                >
                  {line.replace(/^\s*- /, "")}
                </li>
              ))}
            </ul>
          )}
        </div>
      );
    });
}

function InitialProjectDetails({ analysis }: { analysis: AnalysisSummary }) {
  const modules = Object.entries(analysis.module_versions ?? {});
  const facts = [
    analysis.build_system,
    analysis.java_version && `Java ${analysis.java_version}`,
    analysis.spring_boot_version &&
      `Spring Boot ${analysis.spring_boot_version}`,
    analysis.frameworks.join(", "),
  ].filter(Boolean);
  return (
    <>
      <h4>Initial run analysis</h4>
      {!!facts.length && <p>{facts.join(" · ")}</p>}
      {modules.length ? (
        <table className="version-summary">
          <thead>
            <tr>
              <th scope="col">Module</th>
              <th scope="col">Java</th>
              <th scope="col">Spring Boot</th>
            </tr>
          </thead>
          <tbody>
            {modules.map(([path, versions]) => (
              <tr key={path}>
                <th scope="row">{path === "." ? "Root project" : path}</th>
                <td>{versions.java ?? "—"}</td>
                <td>{versions.spring_boot ?? "—"}</td>
              </tr>
            ))}
          </tbody>
        </table>
      ) : (
        !facts.length && (
          <p>No project details were recorded in the initial analysis.</p>
        )
      )}
    </>
  );
}

export default function ProjectSummaryPanel({
  available,
  initialAnalysis,
  onClose,
}: {
  available: boolean;
  initialAnalysis?: AnalysisSummary | null;
  onClose: () => void;
}) {
  const title = useRef<HTMLHeadingElement>(null);
  const [report, setReport] = useState<ProjectSummaryReport | null>(null);
  const [loadError, setLoadError] = useState(false);
  useEffect(() => {
    title.current?.focus({ preventScroll: true });
  }, []);
  useEffect(() => {
    if (!available) return;
    const controller = new AbortController();
    void getProjectSummary(controller.signal)
      .then((value) => {
        if (!controller.signal.aborted) setReport(value);
      })
      .catch(() => {
        if (!controller.signal.aborted) setLoadError(true);
      });
    return () => controller.abort();
  }, [available]);
  return (
    <section
      id="project-summary"
      className="panel project-summary"
      aria-labelledby="project-summary-title"
    >
      <div className="panel-heading">
        <h3 id="project-summary-title" tabIndex={-1} ref={title}>
          Project summary
        </h3>
        <button aria-label="Close project summary" onClick={onClose}>
          <X size={15} />
        </button>
      </div>
      <div className="project-summary-content">
        {initialAnalysis && (
          <InitialProjectDetails analysis={initialAnalysis} />
        )}
        {available && loadError && (
          <p role="alert">The saved Analyze summary could not be read.</p>
        )}
        {available && !report && !loadError && (
          <p role="status">Loading project summary…</p>
        )}
        {available && report && (
          <>
            <h4>Saved Analyze report</h4>
            <small>
              Saved by Analyze ·{" "}
              <time dateTime={report.saved_at}>
                {new Date(report.saved_at).toLocaleString()}
              </time>
            </small>
            <SummaryContent markdown={report.markdown} />
          </>
        )}
      </div>
    </section>
  );
}
