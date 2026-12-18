import {
  FindingsReportPanel,
  useFindingsReport,
  type FindingsView,
} from "./FindingsPanel";
import {
  modernizationReadings,
  outstandingFindings,
  RunComparison,
  RunDetails,
  RunVerdict,
  TestSafetyNet,
} from "./ModernizationSummary";
import { RunTabs, type RunTab } from "./RunTabs";
import { ProgressSummary } from "./ProgressSummary";
import { ProjectSummary } from "./ProjectSummary";
import {
  InitialTestCoverage,
  selectInitialCoverage,
  TestCoverage,
} from "./InitialTestCoverage";
import { Fragment, useEffect, useMemo, useRef, useState } from "react";
import {
  Activity,
  ArrowLeft,
  ArrowUpRight,
  Check,
  ChevronDown,
  ChevronRight,
  Circle,
  Clock3,
  Coins,
  GitBranch,
  Layers3,
  PanelLeftClose,
  RefreshCw,
  Search,
  ShieldCheck,
  Sparkles,
  X,
  AlertCircle,
} from "lucide-react";
import { getSnapshot, listRuns } from "./api";
import {
  applyEvents,
  emptyState,
  summarize,
  completedRunEvent,
  latestMigrationChild,
  outcomeLabel,
  eventOutcome,
  label,
  duration,
  shortId,
  type Run,
  type Snapshot,
  type State,
  type MonitorEvent,
} from "./state";
import { WorkflowGraph } from "./WorkflowGraph";

function reviewAgentName(agent: string): string {
  const names: Record<string, string> = {
    internal: "Internal",
    codex: "Codex",
    pi: "Pi",
    claude: "Claude",
    opencode: "OpenCode",
  };
  return names[agent] ?? agent;
}

export default function App() {
  const [runs, setRuns] = useState<Run[]>([]);
  const [projectName, setProjectName] = useState<string | null>(null);
  const [hasProjectSummary, setHasProjectSummary] = useState(false);
  const [selectedRun, setSelectedRun] = useState<string | null>(null);
  const [snapshot, setSnapshot] = useState<Snapshot | null>(null);
  const [state, setState] = useState<State>(emptyState);
  const [selectedNode, setSelectedNode] = useState<string | null>(null);
  const [selectedExecutionId, setSelectedExecutionId] = useState<string | null>(
    null,
  );
  const findingsTrigger = useRef<HTMLAnchorElement | null>(null);
  const workspaceTrigger = useRef<HTMLButtonElement>(null);
  const historySearch = useRef<HTMLInputElement>(null);
  const [historyOpen, setHistoryOpen] = useState(false);
  const [selectedTab, setSelectedTab] = useState<RunTab | null>(null);
  const restoreFindingsFocus = useRef(false);
  const [connection, setConnection] = useState("Connecting");
  const [error, setError] = useState<string | null>(null);
  const [discoveryErrors, setDiscoveryErrors] = useState<string[]>([]);
  const [filter, setFilter] = useState("");
  const [reload, setReload] = useState(0);
  const [findingsSelection, setFindingsSelection] = useState<{
    runId: string;
    generation: number;
    view: FindingsView;
  } | null>(null);
  useEffect(() => {
    const controller = new AbortController();
    let busy = false;
    const load = async () => {
      if (busy) return;
      busy = true;
      try {
        const data = await listRuns(controller.signal);
        if (controller.signal.aborted) return;
        setRuns(data.runs);
        setProjectName(data.project_name || null);
        setHasProjectSummary(data.has_project_summary === true);
        setDiscoveryErrors(data.diagnostics);
        setSelectedRun((id) => id ?? data.runs[0]?.run_id ?? null);
      } catch (e) {
        if (!controller.signal.aborted) setError(String(e));
      } finally {
        busy = false;
      }
    };
    void load();
    const timer = setInterval(() => void load(), 4000);
    return () => {
      controller.abort();
      clearInterval(timer);
    };
  }, []);
  useEffect(() => {
    if (!selectedRun) return;
    const controller = new AbortController();
    let source: EventSource | null = null;
    setSnapshot(null);
    setState(emptyState());
    setSelectedNode(null);
    setSelectedExecutionId(null);
    setFindingsSelection(null);
    setSelectedTab(null);
    setHistoryOpen(false);
    setError(null);
    setConnection("Connecting");
    void getSnapshot(selectedRun, controller.signal)
      .then((data) => {
        if (controller.signal.aborted) return;
        setSnapshot(data);
        setState(applyEvents(emptyState(), data.events));
        source = new EventSource(
          `/api/runs/${selectedRun}/events?after=${data.cursor}`,
        );
        source.onopen = () => {
          if (!controller.signal.aborted) setConnection("Connected");
        };
        source.onerror = () => {
          if (!controller.signal.aborted) setConnection("Reconnecting");
        };
        source.onmessage = (message) => {
          if (controller.signal.aborted) return;
          try {
            const event = JSON.parse(message.data) as MonitorEvent;
            setState((current) => applyEvents(current, [event]));
          } catch {
            setError("An update could not be read. Reload this run.");
          }
        };
        source.addEventListener("diagnostic", (message) => {
          if (controller.signal.aborted) return;
          setError(JSON.parse((message as MessageEvent).data).message);
          setConnection("Needs reload");
          source?.close();
        });
      })
      .catch((e) => {
        if (!controller.signal.aborted) {
          setError(String(e));
          setConnection("Disconnected");
        }
      });
    return () => {
      controller.abort();
      source?.close();
    };
  }, [selectedRun, reload]);
  const current = snapshot?.run;
  const modernization =
    (current ?? runs.find((run) => run.run_id === selectedRun))?.kind ===
    "modernization";
  useEffect(() => {
    if (historyOpen) historySearch.current?.focus();
  }, [historyOpen]);
  const initialAnalysis = state.events.find(
    (event) =>
      event.phase === "analyze" &&
      event.lifecycle === "completed" &&
      event.analysis,
  )?.analysis;
  const children = useMemo(
    () =>
      runs.filter(
        (r) =>
          r.parent_run_id === selectedRun ||
          state.events.some((e) => e.child_run_id === r.run_id),
      ),
    [runs, selectedRun, state.events],
  );
  const summary = summarize(state, children);
  const latestGeneration = state.events.at(-1)?.generation;
  useEffect(() => {
    setFindingsSelection(null);
  }, [selectedRun, latestGeneration]);
  const blockingReason = [...state.events]
    .reverse()
    .find(
      (event) =>
        (event.phase === "run" || event.lifecycle === "failed") &&
        (event.lifecycle === "completed" || event.lifecycle === "failed") &&
        event.generation === latestGeneration,
    )?.failure_reason;
  const childrenByNode = useMemo(() => {
    const counts: Record<string, number> = {};
    children.forEach((child) => {
      const event = state.events.find(
        (e) =>
          e.execution_id === child.parent_execution_id ||
          e.child_run_id === child.run_id,
      );
      if (event) counts[event.phase] = (counts[event.phase] ?? 0) + 1;
    });
    return counts;
  }, [children, state]);
  const visits = Object.values(state.visits)
    .filter((v) => v.phase === selectedNode)
    .sort((a, b) => b.sequence - a.sequence);
  const currentVisit =
    visits.find((visit) => visit.execution_id === selectedExecutionId) ??
    visits[0];
  const currentChild = latestMigrationChild(currentVisit, children);
  const reviewOutcome = (outcome: string) =>
    outcome === "completed_with_findings" || outcome === "review_required";
  const canReview = modernization && reviewOutcome(summary.status);
  const latestFindings = useFindingsReport(
    canReview ? current?.run_id : undefined,
    latestGeneration,
  );
  const selectedFindings =
    findingsSelection?.runId === selectedRun ? findingsSelection : null;
  const historical =
    selectedFindings?.generation !== latestGeneration || !canReview;
  const historicalFindings = useFindingsReport(
    historical ? selectedFindings?.runId : undefined,
    selectedFindings?.generation,
  );
  const findings = outstandingFindings(latestFindings.report);
  const findingsGeneration =
    selectedFindings?.generation ?? (canReview ? latestGeneration : undefined);
  const terminal = completedRunEvent(state);
  const activeTab =
    selectedTab ?? (canReview ? "findings" : terminal ? "changes" : "timeline");
  const readings = modernizationReadings(state.events);
  const initialCoverage = selectInitialCoverage(state, children);
  const verified =
    summary.status === "completed_with_findings" ||
    (summary.status === "completed" && terminal?.outcome === "completed");
  const finalCoverage = verified
    ? readings.current?.assessment_score?.test_coverage
    : null;
  const profile = current?.profile;
  const mode = profile?.match(/^full(?: · Java (.+))?$/i);
  const runMode = mode ? "Full modernization" : profile || "Modernization";
  const java = readings.rows.find((item) => item.name === "JDK");
  const boot = readings.rows.find((item) => item.name === "Spring Boot");
  const versions = (component: typeof java) =>
    component &&
    [component.before, component.after]
      .filter(
        (value, index, values) =>
          value !== "Unavailable" && values.indexOf(value) === index,
      )
      .join(" → ");
  const javaVersions = versions(java);
  const javaTarget = mode?.[1];
  const observedJava =
    java?.after !== "Unavailable" ? java?.after : java.before;
  const showJavaTarget = javaTarget && javaTarget !== observedJava;
  const bootVersions = versions(boot);
  const build = readings.starting?.build_system;
  const buildName =
    build === "maven" ? "Maven" : build === "gradle" ? "Gradle" : build;
  const selectTab = (tab: RunTab) => {
    setSelectedTab(tab);
    if (tab !== "findings") setFindingsSelection(null);
  };
  const openTab = (tab: RunTab) => {
    selectTab(tab);
    const button = document.getElementById(`run-tab-${tab}`);
    button?.focus({ preventScroll: true });
    button?.scrollIntoView?.({ block: "nearest" });
  };
  const findingsLink = (
    generation: number,
    title = "View findings",
    className = "findings-link",
  ) => (
    <a
      className={className}
      href="#run-findings"
      id={title === "View findings" ? "step-review-link" : undefined}
      onClick={(event) => {
        event.preventDefault();
        if (!current) return;
        findingsTrigger.current = event.currentTarget;
        setFindingsSelection({
          runId: current.run_id,
          generation,
          view: "details",
        });
        setSelectedTab("findings");
        const heading = document.getElementById("findings-heading");
        heading?.focus({ preventScroll: true });
        heading?.scrollIntoView?.({ block: "nearest" });
      }}
    >
      {title} <ArrowUpRight size={14} aria-hidden="true" />
    </a>
  );
  const closeHistory = () => {
    setHistoryOpen(false);
    workspaceTrigger.current?.focus();
  };
  useEffect(() => {
    if (!restoreFindingsFocus.current || activeTab !== "timeline") return;
    restoreFindingsFocus.current = false;
    document.getElementById("step-review-link")?.focus();
  }, [activeTab]);
  const showTime = (value: string | null | undefined) =>
    value
      ? new Date(value).toLocaleTimeString([], {
          hour: "2-digit",
          minute: "2-digit",
          second: "2-digit",
        })
      : "—";
  return (
    <div
      className={`app-shell${modernization ? " modernization-monitor" : ""}`}
      onKeyDown={(event) => {
        if (historyOpen && event.key === "Escape") closeHistory();
      }}
    >
      <aside
        id="monitor-run-history"
        aria-label="Run history"
        className="sidebar"
        hidden={modernization && !historyOpen}
      >
        <a className="brand" href="/">
          <img
            className="brand-logo"
            src={new URL("./refinery-logo.png", import.meta.url).href}
            alt="Refinery"
            width={76}
            height={76}
          />
        </a>
        <div className="workspace-label">
          WORKSPACE <span>LOCAL</span>
        </div>
        <div className="nav-current">
          <Activity size={16} />
          Run monitor<span className="count">{runs.length}</span>
        </div>
        <div className="sidebar-heading">
          RUN HISTORY{" "}
          <button
            title="Refresh selected run"
            onClick={() => setReload((n) => n + 1)}
          >
            <RefreshCw size={13} />
          </button>
        </div>
        <label className="search">
          <Search size={14} />
          <input
            ref={historySearch}
            type="search"
            aria-label="Filter runs"
            placeholder="Find a run…"
            value={filter}
            onChange={(e) => setFilter(e.target.value)}
          />
        </label>
        <div className="run-list">
          {runs
            .filter((r) =>
              `${r.profile ?? ""} ${r.run_id} ${r.kind}`
                .toLowerCase()
                .includes(filter.toLowerCase()),
            )
            .map((run) => (
              <button
                key={run.run_id}
                className={`run-item ${selectedRun === run.run_id ? "selected" : ""}`}
                onClick={() => {
                  if (modernization) closeHistory();
                  setSelectedRun(run.run_id);
                }}
              >
                <div className="run-title">
                  <span
                    className={`run-dot ${run.status === "completed" ? "done" : run.status === "failed" ? "failed" : ""}`}
                  />
                  <strong>
                    {run.profile ??
                      (run.kind === "migration"
                        ? "Migration"
                        : run.kind === "modernization"
                          ? "Modernization run"
                          : "Profile run")}
                  </strong>
                </div>
                <div className="run-item-meta">
                  <span>{shortId(run.run_id)}</span>
                  <span>{run.kind}</span>
                </div>
                <div className="run-date">
                  {run.first_seen
                    ? new Date(run.first_seen).toLocaleString([], {
                        month: "short",
                        day: "numeric",
                        hour: "2-digit",
                        minute: "2-digit",
                      })
                    : "No recorded events"}
                </div>
              </button>
            ))}
        </div>
        <div className="sidebar-bottom">
          <ShieldCheck size={16} />
          <div>
            Read-only monitoring<small>Your runs continue independently.</small>
          </div>
        </div>
      </aside>
      <main>
        {modernization ? (
          <header className="summary-appbar">
            <div className="summary-appbar-inner">
              <nav aria-label="Breadcrumb">
                <a href="/" className="summary-brand">
                  Refinery
                </a>
                <button
                  type="button"
                  aria-controls="monitor-run-history"
                  aria-expanded={historyOpen}
                  onClick={() => setHistoryOpen(!historyOpen)}
                >
                  Runs
                </button>
                {projectName && (
                  <>
                    <span aria-hidden="true">/</span>
                    <span>{projectName}</span>
                  </>
                )}
                {selectedRun && (
                  <>
                    <span aria-hidden="true">/</span>
                    <strong aria-current="page">
                      Run {shortId(selectedRun)}
                    </strong>
                  </>
                )}
              </nav>
              <button
                type="button"
                ref={workspaceTrigger}
                className="workspace-selector"
                aria-expanded={historyOpen}
                aria-controls="monitor-run-history"
                onClick={() => setHistoryOpen(!historyOpen)}
              >
                <span
                  className={`workspace-indicator ${connection === "Connected" ? "connected" : ""}`}
                  title={connection}
                />
                Local workspace <ChevronDown size={14} aria-hidden="true" />
              </button>
            </div>
          </header>
        ) : (
          <header className="topbar">
            <div className="breadcrumb">
              Workspace
              <ChevronRight size={13} />
              <strong>Run monitor</strong>
            </div>
            <span
              className={`connection ${connection === "Connected" ? "connected" : ""}`}
            >
              <span />
              {selectedRun ? connection : "Local dashboard"}
            </span>
          </header>
        )}
        <div className="page-content">
          {!modernization && (
            <div className="page-heading">
              <div>
                <div className="eyebrow">EXECUTION OBSERVATORY</div>
                <h1>Every step, in view.</h1>
                <p>Follow the workflow. Understand the outcome.</p>
              </div>
              <div className="local-badge">
                <Circle size={10} /> Local workspace
              </div>
            </div>
          )}
          {!modernization && (
            <ProjectSummary
              available={hasProjectSummary}
              projectName={projectName}
              initialAnalysis={initialAnalysis}
            />
          )}
          {discoveryErrors.map((text, i) => (
            <div className="error-banner" key={i}>
              <AlertCircle size={16} />
              {text}
            </div>
          ))}
          {error && (
            <div className="error-banner">
              <AlertCircle size={16} />
              {error}
              <button onClick={() => setReload((n) => n + 1)}>Reload</button>
            </div>
          )}
          {!selectedRun ? (
            <div className="empty-state">
              <GitBranch size={42} />
              <h2>Ready when your next run starts.</h2>
              <p>
                Run Refinery in this repository, then return here to follow its
                progress.
                <br />
                Saved modernization, profile and migration runs appear
                automatically.
              </p>
              <code>refinery monitor</code>
              <small>
                The dashboard reads your existing .refinery journals.
              </small>
            </div>
          ) : !snapshot ? (
            <div className="empty-state">
              <RefreshCw size={26} />
              <h2>Loading run history…</h2>
            </div>
          ) : (
            <>
              {current?.parent_run_id && (
                <button
                  className="back-link"
                  onClick={() => setSelectedRun(current.parent_run_id)}
                >
                  <ArrowLeft size={13} /> Back to parent workflow
                </button>
              )}
              {modernization ? (
                <>
                  <div className="summary-identity">
                    <div>
                      <h1>{projectName || "Modernization run"}</h1>
                      <p>
                        {[
                          runMode,
                          javaVersions && `Java ${javaVersions}`,
                          showJavaTarget && `target Java ${javaTarget}`,
                          bootVersions && `Spring Boot ${bootVersions}`,
                        ]
                          .filter(Boolean)
                          .join(" · ")}
                      </p>
                      <div className="summary-run-meta">
                        <span>
                          Run <code>{shortId(selectedRun)}</code>
                        </span>
                        {buildName && <span>{buildName}</span>}
                        {current?.first_seen && (
                          <span>
                            Started{" "}
                            {new Date(current.first_seen).toLocaleString(
                              undefined,
                              { dateStyle: "medium", timeStyle: "short" },
                            )}
                          </span>
                        )}
                        {summary.elapsed != null && (
                          <span>Took {duration(summary.elapsed)}</span>
                        )}
                      </div>
                    </div>
                    <div className="summary-actions">
                      <button
                        className="summary-button"
                        onClick={() => openTab("changes")}
                      >
                        View changes
                      </button>
                      {canReview &&
                        latestGeneration != null &&
                        findingsLink(
                          latestGeneration,
                          "Review findings",
                          "summary-button primary",
                        )}
                    </div>
                  </div>
                  <RunVerdict
                    status={summary.status}
                    confirmedSuccess={verified}
                    blockingReason={blockingReason}
                    findings={findings}
                    reviewAction={
                      canReview && latestGeneration != null
                        ? findingsLink(
                            latestGeneration,
                            "Review findings",
                            "summary-button warning-action",
                          )
                        : null
                    }
                  />
                  <RunComparison
                    readings={readings}
                    javaTarget={javaTarget}
                    onOpenChanges={() => openTab("changes")}
                  />
                  <TestSafetyNet
                    initial={initialCoverage}
                    latest={finalCoverage}
                    verified={verified}
                    onOpenTests={() => openTab("tests")}
                  />
                  <RunDetails
                    summary={summary}
                    started={current?.first_seen}
                    completed={terminal?.timestamp}
                  />
                </>
              ) : (
                <>
                  <div className="run-heading">
                    <div>
                      <span className="kind-tag">
                        {current?.kind === "profile"
                          ? "PROFILE WORKFLOW"
                          : current?.kind === "modernization"
                            ? "MODERNIZATION WORKFLOW"
                            : "MIGRATION"}
                      </span>
                      <h2>
                        {projectName && `${projectName} · `}
                        {current?.profile ??
                          (current?.kind === "modernization"
                            ? "Modernization execution"
                            : "Migration execution")}
                      </h2>
                      <div className="run-subtitle">
                        <code>{shortId(selectedRun)}</code>
                        <span>
                          Started{" "}
                          {current?.first_seen
                            ? new Date(current.first_seen).toLocaleString()
                            : "—"}
                        </span>
                      </div>
                    </div>
                    <div className="run-outcome">
                      <span
                        className={`outcome-pill ${summary.status === "completed" ? "good" : summary.status === "completed_with_findings" || summary.status === "review_required" ? "review" : summary.status === "failed" ? "failed" : ""}`}
                      >
                        {summary.status === "completed" ||
                        summary.status === "completed_with_findings" ? (
                          <Check size={13} />
                        ) : (
                          <Circle size={11} />
                        )}{" "}
                        {summary.status === "unknown"
                          ? "Outcome unconfirmed"
                          : outcomeLabel(summary.status)}
                      </span>
                    </div>
                  </div>
                  {blockingReason && (
                    <p className="detail-note" role="alert">
                      {blockingReason}
                    </p>
                  )}
                  {current?.kind === "profile" && (
                    <ProgressSummary
                      key={current.run_id}
                      events={state.events}
                      coverage={initialCoverage}
                    />
                  )}
                  <div className="metrics">
                    <Metric
                      icon={<Clock3 size={16} />}
                      label={
                        summary.elapsed === null ? "Recorded time" : "Wall time"
                      }
                      value={duration(summary.elapsed ?? summary.recordedSpan)}
                      note={
                        summary.elapsed === null
                          ? "First to latest recorded event"
                          : "Start to recorded completion"
                      }
                    />
                    <Metric
                      icon={<Layers3 size={16} />}
                      label="Verified recipes"
                      value={String(summary.recipes)}
                      note={
                        current?.kind !== "migration"
                          ? "Verified steps across child migrations"
                          : "Unique checkpointed steps"
                      }
                    />
                    <Metric
                      icon={<Sparkles size={16} />}
                      label="Recorded tokens"
                      value={summary.tokens?.toLocaleString() ?? "Unavailable"}
                      note={
                        summary.tokens === null
                          ? "No token usage recorded"
                          : `${summary.inputTokens?.toLocaleString() ?? "—"} input · ${summary.outputTokens?.toLocaleString() ?? "—"} output`
                      }
                    />
                    <Metric
                      icon={<Coins size={16} />}
                      label="Estimated cost"
                      value={
                        summary.cost == null
                          ? "Unavailable"
                          : summary.cost.toLocaleString(undefined, {
                              style: "currency",
                              currency: "USD",
                              maximumFractionDigits: 6,
                            })
                      }
                      note={
                        summary.cost == null
                          ? "No priced usage recorded"
                          : summary.costPartial
                            ? "Partial estimate · some usage unpriced"
                            : "Standard text-token rates · recorded usage"
                      }
                    />
                    <Metric
                      icon={<AlertCircle size={16} />}
                      label="Execution errors"
                      value={String(summary.errors)}
                      note="Exceptions across all attempts"
                    />
                  </div>
                </>
              )}
              {snapshot.diagnostics.map((text, i) => (
                <div className="error-banner" key={i}>
                  <AlertCircle size={14} />
                  {text}
                </div>
              ))}
              {modernization && (
                <RunTabs
                  active={activeTab}
                  findingsCount={findings?.length}
                  onSelect={selectTab}
                />
              )}
              {modernization && activeTab === "findings" && (
                <div
                  id="run-tab-panel-findings"
                  role="tabpanel"
                  aria-labelledby="run-tab-findings"
                  tabIndex={0}
                >
                  {findingsGeneration == null ? (
                    <p className="empty-run-tab">
                      No findings report for the current outcome. Earlier
                      reports are available from their steps in the timeline.
                    </p>
                  ) : (
                    <FindingsReportPanel
                      key={`${selectedRun}:${findingsGeneration}`}
                      runId={selectedRun}
                      generation={findingsGeneration}
                      view={
                        selectedFindings?.view ??
                        (findings?.length ? "summary" : "details")
                      }
                      resource={
                        selectedFindings && historical
                          ? historicalFindings
                          : latestFindings
                      }
                      focusHeading={!!selectedFindings}
                      onChangeView={(view) =>
                        setFindingsSelection({
                          runId: selectedRun,
                          generation: findingsGeneration,
                          view,
                        })
                      }
                      onOpenRun={setSelectedRun}
                      onClose={() => {
                        setFindingsSelection(null);
                        setSelectedTab("timeline");
                        if (findingsTrigger.current?.id === "step-review-link")
                          restoreFindingsFocus.current = true;
                        else if (findingsTrigger.current?.isConnected)
                          findingsTrigger.current.focus();
                        else
                          document.getElementById("run-tab-timeline")?.focus();
                        findingsTrigger.current = null;
                      }}
                    />
                  )}
                </div>
              )}
              {modernization && activeTab === "changes" && (
                <div
                  id="run-tab-panel-changes"
                  role="tabpanel"
                  aria-labelledby="run-tab-changes"
                  tabIndex={0}
                >
                  <section className="summary-card changes-tab">
                    <h3>Migration runs</h3>
                    {children.length ? (
                      <ul>
                        {children.map((child) => (
                          <li key={child.run_id}>
                            <button
                              className="summary-text-button"
                              onClick={() => setSelectedRun(child.run_id)}
                            >
                              {child.migration_name ||
                                `Migration ${shortId(child.run_id)}`}{" "}
                              <ArrowUpRight size={14} aria-hidden="true" />
                            </button>
                            <span>
                              {shortId(child.run_id)} ·{" "}
                              {outcomeLabel(child.step_status ?? child.status)}
                            </span>
                          </li>
                        ))}
                      </ul>
                    ) : (
                      <p>No child migrations recorded.</p>
                    )}
                  </section>
                </div>
              )}
              {modernization && activeTab === "tests" && (
                <div
                  id="run-tab-panel-tests"
                  role="tabpanel"
                  aria-labelledby="run-tab-tests"
                  tabIndex={0}
                  className="summary-card tests-tab"
                >
                  {verified && <h3>Final build and tests verified</h3>}
                  <InitialTestCoverage coverage={initialCoverage} />
                  {finalCoverage && (
                    <TestCoverage
                      coverage={finalCoverage}
                      label="Final test coverage"
                    />
                  )}
                  {!verified && (
                    <p>Final test verification has not been recorded.</p>
                  )}
                </div>
              )}
              {modernization && activeTab === "usage" && (
                <div
                  id="run-tab-panel-usage"
                  role="tabpanel"
                  aria-labelledby="run-tab-usage"
                  tabIndex={0}
                  className="summary-card usage-tab"
                >
                  <h3>Recorded token usage</h3>
                  {summary.tokens == null ? (
                    <p>No token usage recorded.</p>
                  ) : (
                    <dl>
                      <div>
                        <dt>Input</dt>
                        <dd>
                          {summary.inputTokens?.toLocaleString() ??
                            "Unavailable"}
                        </dd>
                      </div>
                      <div>
                        <dt>Output</dt>
                        <dd>
                          {summary.outputTokens?.toLocaleString() ??
                            "Unavailable"}
                        </dd>
                      </div>
                      <div>
                        <dt>Total</dt>
                        <dd>{summary.tokens.toLocaleString()}</dd>
                      </div>
                    </dl>
                  )}
                  {summary.cost != null && (
                    <p>
                      Estimated cost{" "}
                      {summary.cost.toLocaleString(undefined, {
                        style: "currency",
                        currency: "USD",
                        maximumFractionDigits: 6,
                      })}
                    </p>
                  )}
                  <p>
                    {summary.costPartial
                      ? "Some usage could not be priced."
                      : "Estimates use standard text-token rates for recorded usage."}
                  </p>
                  <button
                    className="summary-text-button"
                    onClick={() => openTab("timeline")}
                  >
                    View event log <ArrowUpRight size={14} aria-hidden="true" />
                  </button>
                </div>
              )}
              {(!modernization || activeTab === "timeline") && (
                <div
                  id={modernization ? "run-tab-panel-timeline" : undefined}
                  role={modernization ? "tabpanel" : undefined}
                  aria-labelledby={
                    modernization ? "run-tab-timeline" : undefined
                  }
                  tabIndex={modernization ? 0 : undefined}
                >
                  <div
                    className={`graph-layout ${selectedNode ? "with-details" : ""}`}
                  >
                    <section className="panel graph-panel">
                      <div className="panel-heading">
                        <div>
                          <GitBranch size={17} />
                          <h3>Workflow graph</h3>
                          <span className="subtle">
                            {snapshot.topology.nodes.length} nodes
                          </span>
                        </div>
                        <span className="topology-label">
                          {snapshot.topology.historical
                            ? "Recorded definition"
                            : "Current definition · historical topology unavailable"}
                        </span>
                      </div>
                      <div className="graph-canvas">
                        <WorkflowGraph
                          key={selectedRun}
                          topology={snapshot.topology}
                          state={state}
                          connected={connection === "Connected"}
                          selected={selectedNode}
                          onSelect={(node) => {
                            setSelectedNode(node);
                            setSelectedExecutionId(null);
                          }}
                          childrenByNode={childrenByNode}
                          migrationRuns={
                            current?.kind === "migration"
                              ? [
                                  runs.find(
                                    (run) => run.run_id === selectedRun,
                                  ) ?? current,
                                ]
                              : children
                          }
                        />
                      </div>
                      <div className="graph-footer">
                        <span>
                          <i className="legend-dot complete" />
                          Completed
                        </span>
                        <span>
                          <i className="legend-dot pending" />
                          Started, unconfirmed
                        </span>
                        <span>
                          <i className="legend-dot review" />
                          Findings / review required
                        </span>
                        <span>
                          <i className="legend-dot failure" />
                          Execution failed
                        </span>
                        <span className="legend-note">
                          Solid green edges show observed routes
                        </span>
                      </div>
                    </section>
                    {selectedNode && (
                      <aside className="panel detail-panel">
                        <div className="panel-heading">
                          <h3>Step details</h3>
                          <button
                            aria-label="Close details"
                            onClick={() => setSelectedNode(null)}
                          >
                            <X size={15} />
                          </button>
                        </div>
                        <div className="detail-content">
                          <span className="eyebrow">WORKFLOW NODE</span>
                          <h2>{label(selectedNode)}</h2>
                          {currentVisit?.failure_reason && (
                            <p className="detail-note">
                              {currentVisit.failure_reason}
                            </p>
                          )}
                          {current?.kind === "modernization" &&
                            currentVisit &&
                            reviewOutcome(eventOutcome(currentVisit)) &&
                            findingsLink(currentVisit.generation)}
                          {selectedNode === "analyze" ? (
                            <AnalysisDetails visit={currentVisit} />
                          ) : selectedNode === "migrate" ? (
                            <MigrationDetails
                              child={currentChild}
                              onOpen={setSelectedRun}
                            />
                          ) : (
                            <>
                              <p className="subtle">
                                {visits.length} recorded{" "}
                                {visits.length === 1 ? "visit" : "visits"}
                              </p>
                              {!visits.length && (
                                <p className="detail-note">
                                  This node has no recorded execution.
                                </p>
                              )}
                              {visits.map((visit, i) => (
                                <div className="visit" key={visit.execution_id}>
                                  <div className="visit-title">
                                    <strong>Visit {visits.length - i}</strong>
                                    <span>
                                      {visit.lifecycle === "started"
                                        ? "Unconfirmed"
                                        : label(visit.lifecycle)}
                                    </span>
                                  </div>
                                  {visit.lifecycle === "started" && (
                                    <p className="detail-note">
                                      A start was recorded. Worker liveness is
                                      unknown.
                                    </p>
                                  )}
                                  {visit.repair_review && (
                                    <div className="plan-migrations">
                                      <h4>Review findings</h4>
                                      <p className="subtle">
                                        {reviewAgentName(visit.repair_review.agent)} · {visit.repair_review.repairs.map((kind) =>
                                          kind === "ai" ? "AI repair" : "Deterministic repair",
                                        ).join(", ")}
                                      </p>
                                      {visit.repair_review.unavailable_reason ? (
                                        <p className="detail-note">
                                          {visit.repair_review.unavailable_reason}
                                        </p>
                                      ) : visit.repair_review.findings.length ? (
                                        <ol>
                                          {visit.repair_review.findings.map((finding, index) => (
                                            <li key={index}>
                                              <code>{finding.path}:{finding.line}</code>
                                              <span>{finding.message}</span>
                                            </li>
                                          ))}
                                        </ol>
                                      ) : (
                                        <p className="detail-note">No findings.</p>
                                      )}
                                    </div>
                                  )}
                                  {visit.migrations != null && (
                                    <div className="plan-migrations">
                                      <h4>
                                        {visit.migrations.length} migrations
                                        planned
                                      </h4>
                                      <ol>
                                        {visit.migrations.map(
                                          (migration, index) => (
                                            <li
                                              key={`${index}-${migration.recipe}`}
                                            >
                                              <strong>{migration.name}</strong>
                                              <code>{migration.recipe}</code>
                                            </li>
                                          ),
                                        )}
                                      </ol>
                                    </div>
                                  )}
                                  {visit.migration_name && (
                                    <p className="migration-progress">
                                      {visit.step != null && (
                                        <span>
                                          Migration {visit.step}
                                          {visit.total_steps != null
                                            ? `/${visit.total_steps}`
                                            : ""}{" "}
                                          ·{" "}
                                        </span>
                                      )}
                                      {visit.migration_name}
                                    </p>
                                  )}
                                  <dl>
                                    <dt>Duration</dt>
                                    <dd>{duration(visit.duration_seconds)}</dd>
                                    <dt>Outcome</dt>
                                    <dd>
                                      {visit.outcome
                                        ? label(visit.outcome)
                                        : "Not recorded"}
                                    </dd>
                                    <dt>Generation</dt>
                                    <dd>{visit.generation}</dd>
                                    {visit.step != null && (
                                      <>
                                        <dt>Recipe step</dt>
                                        <dd>{visit.step}</dd>
                                      </>
                                    )}
                                    {visit.repair_attempt != null && (
                                      <>
                                        <dt>Repair attempt</dt>
                                        <dd>{visit.repair_attempt}</dd>
                                      </>
                                    )}
                                    {visit.java && (
                                      <>
                                        <dt>JDK</dt>
                                        <dd>{visit.java}</dd>
                                      </>
                                    )}
                                  </dl>
                                  {visit.recipe && (
                                    <code className="recipe-name">
                                      {visit.recipe}
                                    </code>
                                  )}
                                  {visit.checkpoint && (
                                    <p className="checkpoint">
                                      Checkpoint{" "}
                                      <code>
                                        {visit.checkpoint.slice(0, 12)}
                                      </code>
                                    </p>
                                  )}
                                </div>
                              ))}
                            </>
                          )}
                        </div>
                      </aside>
                    )}
                  </div>
                  {children.length > 0 && (
                    <div className="child-strip">
                      <span>CHILD MIGRATIONS</span>
                      {children.map((child) => (
                        <button
                          key={child.run_id}
                          onClick={() => setSelectedRun(child.run_id)}
                        >
                          <GitBranch size={13} />
                          {shortId(child.run_id)}
                          <ArrowUpRight size={13} />
                        </button>
                      ))}
                    </div>
                  )}
                  <section className="panel activity-panel">
                    <div className="panel-heading">
                      <div>
                        <Activity size={17} />
                        <h3>Activity</h3>
                        <span className="subtle">
                          {state.events.length} events
                        </span>
                      </div>
                      <span className="subtle">Newest first</span>
                    </div>
                    <div className="activity-table">
                      <div className="activity-row table-head">
                        <span>TIME</span>
                        <span>STEP</span>
                        <span>EVENT / OUTCOME</span>
                        <span>DURATION</span>
                      </div>
                      {[...state.events]
                        .reverse()
                        .slice(0, 100)
                        .map((event) => (
                          <button
                            key={event.event_id}
                            className="activity-row"
                            onClick={() => {
                              setSelectedNode(event.phase);
                              setSelectedExecutionId(event.execution_id);
                            }}
                          >
                            <span className="event-time">
                              {showTime(event.timestamp)}
                            </span>
                            <span className="event-phase">
                              <i
                                className={`legend-dot ${event.lifecycle === "completed" && event.outcome === "needs_review" ? "review" : event.lifecycle === "completed" ? "complete" : event.lifecycle === "started" || event.lifecycle === "progress" ? "pending" : event.lifecycle === "usage" ? "" : "failure"}`}
                              />
                              {label(event.phase)}
                              {event.repair_attempt ? (
                                <small>#{event.repair_attempt}</small>
                              ) : null}
                            </span>
                            <span className="event-outcome">
                              {event.failure_reason ??
                                event.progress_message ??
                                outcomeLabel(event.lifecycle)}
                              {event.outcome && (
                                <> · {outcomeLabel(eventOutcome(event))}</>
                              )}
                            </span>
                            <span className="event-time">
                              {event.duration_seconds == null
                                ? "—"
                                : duration(event.duration_seconds)}
                            </span>
                          </button>
                        ))}
                      {state.events.length === 0 && (
                        <p className="detail-note">
                          Waiting for the first complete event.
                        </p>
                      )}
                    </div>
                    {state.events.length > 100 && (
                      <div className="table-note">
                        Showing the latest 100 events. All visits remain
                        available in step details.
                      </div>
                    )}
                  </section>
                </div>
              )}
              {modernization && (
                <ProjectSummary
                  available={hasProjectSummary}
                  projectName={projectName}
                  initialAnalysis={initialAnalysis}
                />
              )}
            </>
          )}
          {!modernization && (
            <footer className="page-footer">
              <span>REFINERY AI</span>
              <span>Local history. Live perspective.</span>
            </footer>
          )}
        </div>
      </main>
    </div>
  );
}
function Metric({
  icon,
  label,
  value,
  note,
}: {
  icon: React.ReactNode;
  label: string;
  value: string;
  note: string;
}) {
  return (
    <div className="metric">
      <div className="metric-label">
        {icon}
        {label}
      </div>
      <div
        className={`metric-value ${value === "Unavailable" ? "unavailable" : ""}`}
      >
        {value}
      </div>
      <div className="metric-note">{note}</div>
    </div>
  );
}

function AnalysisDetails({ visit }: { visit?: MonitorEvent }) {
  const analysis = visit?.analysis;
  const facts = analysis
    ? [
        ["Project Java", analysis.java_version],
        ["Spring Boot", analysis.spring_boot_version],
        [
          "Build system",
          analysis.build_system === "maven"
            ? "Maven"
            : analysis.build_system === "gradle"
              ? "Gradle"
              : analysis.build_system,
        ],
        ["Frameworks", analysis.frameworks.join(", ")],
      ].filter(([, value]) => value)
    : [];
  return (
    <div className="visit">
      {visit?.progress_message && (
        <p aria-live="polite">{visit.progress_message}</p>
      )}
      {facts.length ? (
        <dl>
          {facts.map(([name, value]) => (
            <Fragment key={name}>
              <dt>{name}</dt>
              <dd>{value}</dd>
            </Fragment>
          ))}
        </dl>
      ) : (
        <p className="detail-note">
          {!visit
            ? "No analysis visit recorded."
            : visit.lifecycle === "started"
              ? "Analysis started. No summary recorded yet."
              : "No discovery summary was recorded for this visit."}
        </p>
      )}
    </div>
  );
}

function MigrationDetails({
  child,
  onOpen,
}: {
  child?: Run;
  onOpen: (id: string) => void;
}) {
  return (
    <div className="visit">
      {child?.migration_name ? (
        <>
          <div className="visit-title">
            <strong>
              {child.step != null
                ? `Migration ${child.step}${child.total_steps != null ? `/${child.total_steps}` : ""}`
                : "Migration"}
            </strong>
            {child.step_status && (
              <span>
                {child.step_status === "started"
                  ? "Started · unconfirmed"
                  : label(child.step_status)}
              </span>
            )}
          </div>
          <h3>{child.migration_name}</h3>
          {child.recipe && <code className="recipe-name">{child.recipe}</code>}
          {child.failure_reason && (
            <p className="detail-note">{child.failure_reason}</p>
          )}
        </>
      ) : (
        <p className="detail-note">
          No recipe has been recorded for this visit yet.
        </p>
      )}
      {child && (
        <button className="child-link" onClick={() => onOpen(child.run_id)}>
          <GitBranch size={15} />
          <span>
            Open migration run<small>{shortId(child.run_id)}</small>
          </span>
          <ArrowUpRight size={15} />
        </button>
      )}
    </div>
  );
}
