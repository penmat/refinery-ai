import type { KeyboardEvent } from "react";

const tabs = [
  ["findings", "Findings"],
  ["changes", "Changes"],
  ["timeline", "Step timeline"],
  ["tests", "Tests"],
  ["usage", "Logs & usage"],
] as const;

export type RunTab = (typeof tabs)[number][0];

export function RunTabs({
  active,
  findingsCount,
  onSelect,
}: {
  active: RunTab;
  findingsCount?: number;
  onSelect: (tab: RunTab) => void;
}) {
  function move(event: KeyboardEvent<HTMLButtonElement>, index: number) {
    const next = {
      ArrowRight: (index + 1) % tabs.length,
      ArrowLeft: (index + tabs.length - 1) % tabs.length,
      Home: 0,
      End: tabs.length - 1,
    }[event.key];
    if (next === undefined) return;
    event.preventDefault();
    onSelect(tabs[next][0]);
    document.getElementById(`run-tab-${tabs[next][0]}`)?.focus();
  }
  return (
    <>
      <div className="run-tabs" role="tablist" aria-label="Run evidence">
        {tabs.map(([id, title], index) => (
          <button
            type="button"
            role="tab"
            key={id}
            id={`run-tab-${id}`}
            aria-controls={`run-tab-panel-${id}`}
            aria-selected={active === id}
            tabIndex={active === id ? 0 : -1}
            onClick={() => onSelect(id)}
            onKeyDown={(event) => move(event, index)}
          >
            {title}
            {id === "findings" && findingsCount != null
              ? ` (${findingsCount})`
              : ""}
          </button>
        ))}
      </div>
      {tabs
        .filter(([id]) => id !== active)
        .map(([id]) => (
          <div
            key={id}
            id={`run-tab-panel-${id}`}
            role="tabpanel"
            aria-labelledby={`run-tab-${id}`}
            hidden
          />
        ))}
    </>
  );
}
