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

function ArchitectureHighlights({ markdown }: { markdown: string }) {
  const architecture = markdown.match(/^Architecture: (.+)$/m)?.[1].trim();
  const flow = markdown.match(/^Primary flow: (.+)$/m)?.[1].trim();
  const endpoints = markdown.match(/^- HTTP endpoints: ([1-9][0-9]*)$/m)?.[1];
  const highlights = [
    ["Architecture", architecture],
    ["Primary flow", flow === "not confidently inferred" ? undefined : flow],
    ["HTTP endpoints", endpoints],
  ].filter(([, value]) => value);

  if (!highlights.length) return null;
  return (
    <>
      <h4>Architecture highlights</h4>
      <dl className="architecture-highlights">
        {highlights.map(([label, value]) => (
          <div key={label}>
            <dt>{label}</dt>
            <dd>{value}</dd>
          </div>
        ))}
      </dl>
    </>
  );
}

function FullSummary({
  report,
  loadError,
}: {
  report: ProjectSummaryReport | null;
  loadError: boolean;
}) {
  if (loadError) return <p role="alert">The full summary could not be read.</p>;
  if (!report) return <p role="status">Loading full summary…</p>;
  const markdown = report.markdown
    .split(/(?=^## )/m)
    .filter(
      (section) => !/^## Modernization posture[ \t]*(?:\r?\n|$)/.test(section),
    )
    .join("");
  return (
    <>
      <small>
        Saved by Analyze ·{" "}
        <time dateTime={report.saved_at}>
          {new Date(report.saved_at).toLocaleString()}
        </time>
      </small>
      <SummaryContent markdown={markdown} />
    </>
  );
}

function ProjectArchitecture() {
  const [fullOpen, setFullOpen] = useState(false);
  const [report, setReport] = useState<ProjectSummaryReport | null>(null);
  const [loadError, setLoadError] = useState(false);
  useEffect(() => {
    const controller = new AbortController();
    void getProjectSummary(controller.signal)
      .then((value) => {
        if (!controller.signal.aborted) setReport(value);
      })
      .catch(() => {
        if (!controller.signal.aborted) setLoadError(true);
      });
    return () => controller.abort();
  }, []);

  return (
    <>
      {report && <ArchitectureHighlights markdown={report.markdown} />}
      <a
        href="#full-project-summary"
        aria-controls="full-project-summary"
        aria-expanded={fullOpen}
        onClick={(event) => {
          event.preventDefault();
          setFullOpen((open) => !open);
        }}
      >
        {fullOpen ? "Hide full summary" : "View full summary"}
      </a>
      <section
        id="full-project-summary"
        aria-label="Full summary"
        hidden={!fullOpen}
      >
        {fullOpen && <FullSummary report={report} loadError={loadError} />}
      </section>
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
  useEffect(() => {
    title.current?.focus({ preventScroll: true });
  }, []);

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
        {available && <ProjectArchitecture />}
      </div>
    </section>
  );
}
