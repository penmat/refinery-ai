import type { Run, Snapshot } from "./state";
async function get<T>(path: string, signal?: AbortSignal): Promise<T> {
  const response = await fetch(path, { signal });
  if (!response.ok)
    throw new Error(`Could not load dashboard data (${response.status}).`);
  return response.json() as Promise<T>;
}
export const listRuns = (signal?: AbortSignal) =>
  get<{
    project_name?: string;
    has_project_summary?: boolean;
    runs: Run[];
    diagnostics: string[];
  }>("/api/runs", signal);
export interface ProjectSummaryReport {
  markdown: string;
  saved_at: string;
}
export const getProjectSummary = (signal?: AbortSignal) =>
  get<ProjectSummaryReport>("/api/project-summary", signal);
export const getSnapshot = (id: string, signal?: AbortSignal) =>
  get<Snapshot>(`/api/runs/${encodeURIComponent(id)}`, signal);

export interface FindingsReport {
  run_id: string;
  generation: number;
  message: string;
  findings: Record<string, string>[];
  limitations: string[];
  objectives: Record<string, string>[];
}

export async function getFindings(
  runId: string,
  generation: number,
  signal?: AbortSignal,
): Promise<FindingsReport> {
  const response = await fetch(
    `/api/runs/${encodeURIComponent(runId)}/findings?generation=${generation}`,
    { signal },
  );
  if (response.status === 404) {
    throw new Error(
      "No findings report was saved for this execution. Older runs may only contain the completion summary.",
    );
  }
  if (!response.ok)
    throw new Error(
      "The findings report could not be read. It may be unavailable or invalid.",
    );
  return response.json() as Promise<FindingsReport>;
}
