# Best-effort modernization with deferred findings

When planning repeats a successfully completed batch but objectives remain unresolved,
continue independent work. Persist a stalled-objective record rather than rerunning
that batch. Optional objectives that are not compatibility work, explicitly required,
or prerequisites of unresolved executable objectives become deferred; other stalled
objectives remain blockers. A partial transformation batch must never prove an entire
objective deferrable. Failed or interrupted children still use existing recovery;
this change addresses verified attempts that did not satisfy their objectives.

Recheck actual evidence on analysis and resume. Satisfied objectives leave the stalled
set. A changed objective definition invalidates its previous deferral. Do not rewrite
frozen plans, relax exact targets, or claim deferred work was completed. Other ready
migrations may continue even if a blocker remains, but completion requires all blockers
resolved and final build/tests passing. Deferred items produce a completed-with-findings
presentation and remain visible in the existing saved Findings report.

Each report item names the objective, planned target, observed value, why it was
stopped/deferred, and next action. Blocking messages name what is blocking and explain
why it cannot be skipped. Findings distinguishes deferred optional work from blockers
and advisory findings. Old reports and progress files remain readable.

Approach: augment durable progress and existing Findings reports. A UI-only label
change would not prevent loops; silently marking stalled items satisfied would hide
unfinished work. The user requested best-effort continuation and findings for later
analysis; implementation proceeds without further design questions or mockups.
