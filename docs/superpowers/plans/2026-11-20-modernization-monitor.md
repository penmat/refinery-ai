# Modernization monitor integration

Goal: show the outer mode workflow and its linked normal migration graph in the existing monitor.

Design: introduce modernization as a distinct journal/topology kind. Reuse the existing reporter, invocation context, usage capture, and child-history rendering. Persist topology from the actual compiled graph. Split batch planning into a visible plan node; observe analyze, plan, and migrate, including final checks within analyze. Keep durable execution semantics and mode progress unchanged. The execution monitor starts when a valid saved destination is run; initial destination selection remains outside this execution graph. Existing artifacts are not rewritten.

Implementation (native execution):
- [x] Add regression coverage for discoverable parent topology/events, recipe plans, live child linkage, failures and resume generations.
- [x] Extend reporter/catalog/topology contracts and instrument the modernization graph.
- [x] Extend UI run types and parent-node behavior; test and rebuild bundled assets.
- [x] Run backend/frontend checks, review, and integrate following the established local-main workflow.

Review focus: cancelled/failed operations close events; resumed attempts preserve linkage; no-op runs show final status; blocked destinations remain truthful; profiles and standalone migrations retain existing behavior.

Validation: backend integration covers real child correlation and recovery, blocked/no-op/custom-ID runs, concurrent writers, and interrupted generations. Frontend covers graph history, legacy explicit child links, and latest-generation outcomes. Browser checked outer graph and child drilldown using actual test-run journals.
