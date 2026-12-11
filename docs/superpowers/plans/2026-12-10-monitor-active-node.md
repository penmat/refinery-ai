# Monitor active node implementation plan

> **For agentic workers:** Use superpowers:executing-plans for this small UI change.

**Goal:** Make the latest unfinished workflow step easy to find at a glance.

**Architecture:** Derive the latest lifecycle event from existing journal state, ignoring usage and progress events. While connected, emphasize its node only when that event is a start. Preserve the unconfirmed status: transport connectivity is not worker liveness. Use the current amber palette, a small rotating LoaderCircle, and a static border/shadow; reduced motion disables rotation.

**Tech stack:** React, React Flow, lucide-react, CSS, Vitest.

**Spec:** User request in this chat: a subtle spinner or similar indicator matching the current UI.

## Global constraints

- Isolated worktree; leave running monitors and original checkout undisturbed.
- No new packages or backend liveness claims.
- Preserve selection outline, dimensions, keyboard inspection, and status text.

## Review focus

Completion/failure must stop the indicator; subsequent steps must move it; progress/usage must preserve it; reconnecting must hide it; resumed generations must not highlight stale visits. Check reduced motion and selected-node appearance visually.

### Task 1: Add the indicator and verify it

**Files:** web/monitor/src/WorkflowGraph.tsx, WorkflowGraph.test.tsx, App.tsx, styles.css; docs/monitor.md; generated monitor static assets.

**Interface:** WorkflowGraph accepts optional `connected: boolean` (default false), supplied from App's transport state.

- [x] Add a real graph rendering regression covering movement, progress/usage, terminal events, disconnects, and a new generation; run it and observe the missing indicator failure.
- [x] Derive the latest lifecycle event, expose an accessible indicator for its unfinished node, and style it in amber with reduced-motion support.
- [x] Wire connection state; document the indicator's journal-based meaning.
- [x] Run all frontend tests and production build; visually inspect active, completed, selected, and reduced-motion states.
- [x] Review the diff, address findings, and commit on the feature branch.

## Verification

- Corrected rendering test fails against the original graph and passes with the indicator.
- Frontend suite: 74 passed. TypeScript and production build passed.
- Monitor server tests: 5 passed.
- Browser fixture: active indicator, selected outline, completion, and overview zoom inspected; computed animation is 1.2s linear infinite. Reduced-motion behavior is implemented with the CSS media query; the browser session used normal motion.
- Independent read-only review: approved, no actionable findings.
- Feature remains on codex/monitor-active-node; no main checkout or running monitor was changed.
