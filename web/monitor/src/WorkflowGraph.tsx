import { useCallback, useMemo, useState } from "react";
import { NodeHistory } from "./NodeHistory";
import {
  nodeExecutionHistory,
  type DisplayHistoryEntry,
} from "./executionHistory";
import {
  ReactFlow,
  Background,
  Controls,
  MiniMap,
  Handle,
  Position,
  MarkerType,
  type NodeProps,
  type NodeChange,
} from "@xyflow/react";
import dagre from "@dagrejs/dagre";
import {
  Check,
  Circle,
  AlertCircle,
  ArrowUpRight,
  HelpCircle,
  LoaderCircle,
} from "lucide-react";
import {
  completedRunEvent,
  eventOutcome,
  label,
  nodeStatus,
  outcomeLabel,
  nodeMigrationContext,
  type State,
  type Topology,
  type Run,
} from "./state";
import "@xyflow/react/dist/style.css";
function WorkflowNode({ data }: NodeProps) {
  const status = typeof data.status === "string" ? data.status : null;
  const Icon =
    status === "completed" || status === "completed with findings"
      ? Check
      : status === "unconfirmed"
        ? HelpCircle
        : status === null || status === "not visited"
          ? Circle
          : AlertCircle;
  return (
    <div
      className={`workflow-node ${data.active ? "is-active" : ""} ${data.showHistory ? "has-history" : ""} ${status ? `status-${status.replaceAll(" ", "-")}` : ""} ${data.selected ? "is-selected" : ""}`}
    >
      <Handle type="target" position={Position.Top} />
      <div
        className="node-heading"
        role="button"
        tabIndex={0}
        aria-label={`Inspect ${String(data.label)}`}
        onKeyDown={(event) => {
          if (event.key === "Enter" || event.key === " ") {
            event.preventDefault();
            event.currentTarget.click();
          }
        }}
      >
        <span
          className="node-icon"
          role={data.active ? "img" : undefined}
          aria-label={
            data.active
              ? `Latest unfinished step: ${String(data.label)}. Worker status unconfirmed.`
              : undefined
          }
          title={
            data.active
              ? "Latest unfinished step · worker status unconfirmed"
              : undefined
          }
        >
          {data.active ? (
            <LoaderCircle
              className="node-activity-spinner"
              size={15}
              aria-hidden="true"
            />
          ) : (
            <Icon size={15} />
          )}
        </span>
        <strong>{String(data.label)}</strong>
        {data.childCount ? <ArrowUpRight size={14} /> : null}
      </div>
      {status !== null && (
        <div className="node-meta">
          <span>
            {status === "unconfirmed"
              ? "Started · status unconfirmed"
              : outcomeLabel(status)}
          </span>
          {Number(data.visits) > 0 && (
            <span>
              {String(data.visits)}{" "}
              {Number(data.visits) === 1 ? "visit" : "visits"}
            </span>
          )}
        </div>
      )}
      {data.progressMessage ? (
        <div className="node-migration-context" aria-live="polite">
          <span>{String(data.progressMessage)}</span>
        </div>
      ) : null}
      {!data.showHistory && (data.caption || data.migrationName) ? (
        <div
          className="node-migration-context"
          title={String(data.migrationName ?? data.caption)}
        >
          <span>{String(data.caption ?? "")}</span>
          {data.migrationName ? (
            <strong>{String(data.migrationName)}</strong>
          ) : null}
        </div>
      ) : null}
      {data.showHistory ? (
        <NodeHistory
          key={String(data.runId)}
          entries={data.history as DisplayHistoryEntry[]}
        />
      ) : null}
      <Handle type="source" position={Position.Bottom} />
    </div>
  );
}
const BOUNDARY_SIZE = { width: 186, height: 30 };
const isBoundary = (id: string) => id === "__start__" || id === "__end__";

function WorkflowBoundary({ id, data }: NodeProps) {
  const start = id === "__start__";
  const outcome = typeof data.outcome === "string" ? data.outcome : null;
  const description = outcome
    ? outcomeLabel(outcome).replace(/^./, (initial) => initial.toUpperCase())
    : null;
  const completed =
    outcome === "completed" || outcome === "completed_with_findings";
  const PendingIcon = outcome ? AlertCircle : Circle;
  return (
    <div className="workflow-boundary" style={BOUNDARY_SIZE}>
      {!start && <Handle type="target" position={Position.Top} />}
      <span
        className={`workflow-boundary-label ${outcome ? `status-${outcome.replaceAll("_", "-")}` : ""}`}
        aria-live={start ? undefined : "polite"}
      >
        {completed ? (
          <span className="boundary-completion-icon" aria-hidden="true">
            <Check size={15} />
          </span>
        ) : (
          <PendingIcon size={13} aria-hidden="true" />
        )}
        {start ? "Start" : description ? `End · ${description}` : "End"}
      </span>
      {start && <Handle type="source" position={Position.Bottom} />}
    </div>
  );
}

const nodeTypes = { workflow: WorkflowNode, boundary: WorkflowBoundary };
export function WorkflowGraph({
  topology,
  state,
  selected,
  onSelect,
  childrenByNode,
  migrationRuns = [],
  connected = false,
}: {
  topology: Topology;
  state: State;
  selected: string | null;
  onSelect: (id: string) => void;
  childrenByNode: Record<string, number>;
  migrationRuns?: Run[];
  connected?: boolean;
}) {
  const [measurements, setMeasurements] = useState<
    Record<string, { width: number; height: number }>
  >({});
  const onNodesChange = useCallback((changes: NodeChange[]) => {
    setMeasurements((current) => {
      let next = current;
      for (const change of changes) {
        if (change.type !== "dimensions" || !change.dimensions) continue;
        const previous = current[change.id];
        if (
          previous?.width === change.dimensions.width &&
          previous?.height === change.dimensions.height
        )
          continue;
        if (next === current) next = { ...current };
        next[change.id] = change.dimensions;
      }
      return next;
    });
  }, []);
  const showsHistory = (id: string) =>
    topology.kind === "migration" ? id === "execute_recipe" : id === "migrate";
  const positions = useMemo(() => {
    const graph = new dagre.graphlib.Graph().setDefaultEdgeLabel(() => ({}));
    graph.setGraph({
      rankdir: "TB",
      nodesep: 45,
      ranksep: 48,
      marginx: 30,
      marginy: 20,
    });
    topology.nodes.forEach((n) =>
      graph.setNode(
        n.id,
        isBoundary(n.id)
          ? { ...BOUNDARY_SIZE }
          : { width: 260, height: showsHistory(n.id) ? 360 : 120 },
      ),
    );
    const hasFinalVerification =
      topology.kind === "modernization" &&
      graph.hasNode("migrate") &&
      graph.hasNode("verify");
    topology.edges.forEach(({ source, target }) => {
      if (hasFinalVerification && source === "verify" && target === "plan")
        return;
      graph.setEdge(source, target);
    });
    // Place final verification below migration. The retry edge to Plan is still rendered.
    if (hasFinalVerification) graph.setEdge("migrate", "verify");
    dagre.layout(graph);
    return Object.fromEntries(
      topology.nodes.map((n) => {
        const p = graph.node(n.id);
        return [
          n.id,
          {
            x: p.x - p.width / 2,
            y: p.y - p.height / 2,
          },
        ];
      }),
    );
  }, [topology]);
  // Follow journal position, not every stale open visit. A live transport does
  // not establish worker liveness, so the unconfirmed status remains visible.
  const latestLifecycle = [...state.events]
    .reverse()
    .find(
      (event) => event.lifecycle !== "usage" && event.lifecycle !== "progress",
    );
  const activePhase =
    connected && latestLifecycle?.lifecycle === "started"
      ? latestLifecycle.phase
      : null;
  const completion = completedRunEvent(state);
  const nodes = topology.nodes.map((n) => {
    const base = {
      id: n.id,
      position: positions[n.id],
      // Keep measured sizes across event updates.
      measured: measurements[n.id],
    };
    if (isBoundary(n.id)) {
      return {
        ...base,
        type: "boundary",
        focusable: false,
        data: {
          outcome:
            n.id === "__end__" && completion ? eventOutcome(completion) : null,
        },
      };
    }
    return {
      ...base,
      type: "workflow",
      data: {
        runId: state.runId,
        showHistory: showsHistory(n.id),
        history: nodeExecutionHistory(state, n.id, migrationRuns),
        label: label(n.id),
        status: nodeStatus(state, n.id),
        active: n.id === activePhase,
        progressMessage: Object.values(state.visits)
          .filter((visit) => visit.phase === n.id)
          .sort((a, b) => b.sequence - a.sequence)[0]?.progress_message,
        visits: state.events.filter(
          (e) => e.phase === n.id && e.lifecycle === "started",
        ).length,
        selected: n.id === selected,
        childCount: childrenByNode[n.id] ?? 0,
        caption: nodeMigrationContext(state, n.id, migrationRuns).caption,
        migrationName: nodeMigrationContext(state, n.id, migrationRuns).name,
      },
    };
  });
  const edges = topology.edges.map((e, i) => {
    const observed = state.transitions.includes(`${e.source}→${e.target}`);
    return {
      id: `edge-${i}`,
      source: e.source,
      target: e.target,
      type: "smoothstep",
      style: {
        stroke: observed ? "#437764" : "#c9cec7",
        strokeWidth: observed ? 2.1 : 1.2,
        strokeDasharray: !observed && e.conditional ? "4 5" : undefined,
      },
      markerEnd: {
        type: MarkerType.ArrowClosed,
        color: observed ? "#437764" : "#bbc2b9",
      },
    };
  });
  return (
    <ReactFlow
      nodes={nodes}
      onNodesChange={onNodesChange}
      edges={edges}
      nodeTypes={nodeTypes}
      fitView
      fitViewOptions={{ padding: 0.18 }}
      minZoom={0.2}
      maxZoom={1.8}
      nodesDraggable={false}
      nodesConnectable={false}
      elementsSelectable={false}
      onNodeClick={(_, node) => {
        if (node.type === "workflow") onSelect(node.id);
      }}
      proOptions={{ hideAttribution: false }}
    >
      <Background color="#cfd3ca" gap={22} size={1} />
      <Controls showInteractive={false} />
      <MiniMap
        pannable
        zoomable
        nodeColor="#c5d5cb"
        maskColor="rgba(245,247,242,.7)"
      />
    </ReactFlow>
  );
}
