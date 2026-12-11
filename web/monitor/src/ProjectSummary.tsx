import { lazy, Suspense, useRef, useState } from "react";
import type { AnalysisSummary } from "./state";

const ProjectSummaryPanel = lazy(() => import("./ProjectSummaryPanel"));

export function ProjectSummary({
  available,
  projectName,
  initialAnalysis,
}: {
  available: boolean;
  projectName: string | null;
  initialAnalysis?: AnalysisSummary | null;
}) {
  const [open, setOpen] = useState(false);
  const trigger = useRef<HTMLAnchorElement>(null);
  const build = initialAnalysis?.build_system;
  const facts = [
    build === "maven" ? "Maven" : build === "gradle" ? "Gradle" : build,
    initialAnalysis?.java_version && `Java ${initialAnalysis.java_version}`,
    initialAnalysis?.frameworks.join(", "),
  ].filter(Boolean);
  const canOpen = available || !!initialAnalysis;
  if (!canOpen) return null;
  return (
    <section aria-label="Project overview">
      <div className="project-overview-line">
        {facts.length ? (
          <span>{["Initial project", ...facts].join(" · ")}</span>
        ) : (
          projectName && <span>{projectName}</span>
        )}
        <a
          href="#project-summary"
          aria-expanded={open}
          ref={trigger}
          onClick={(event) => {
            event.preventDefault();
            setOpen((previous) => !previous);
          }}
        >
          View project summary
        </a>
      </div>
      {open && (
        <Suspense fallback={<p role="status">Loading project summary…</p>}>
          <ProjectSummaryPanel
            available={available}
            initialAnalysis={initialAnalysis}
            onClose={() => {
              setOpen(false);
              trigger.current?.focus();
            }}
          />
        </Suspense>
      )}
    </section>
  );
}
