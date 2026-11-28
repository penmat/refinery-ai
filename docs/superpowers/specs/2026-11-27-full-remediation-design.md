# Full-mode remediation follow-through

User authorized remaining investigation items 2, 3, and 4: verified MySQL/managed-family repairs, bounded follow-up planning, and explicit accounting of Sonar findings.

## Design and constraints

Preserve the initial destination and the existing analyze/plan/migrate nodes. Add immutable supplemental plans rather than editing a saved destination. Supplements add only security/source work; Java and Spring Boot destinations remain pinned. Effective plans compose the original with supplements, with provenance validation for every historic child digest. Default to at most three supplements and the existing global cycle bound. Persist a finding fingerprint for attempted follow-up planning so unchanged findings do not spend planning calls or repeat no-op work. Complete fresh scans and final build/tests are required. Resume must reuse saved supplements and pending children.

Security repairs must derive exact candidate versions from repository metadata and verify affected resolved packages with OSV. Support mysql:mysql-connector-java to com.mysql:mysql-connector-j relocation. For Spring Boot-managed libraries, prefer owning BOMs/properties and keep version families coherent, restrict to compatible major families, preserve explicit conflicting ownership as a limitation, and verify after execution. No invented versions or major-framework destination drift.

Expose each original/current Sonar finding as fixed, actionable, unsupported, or needs_review (including scan outages and human-review findings). Fixed means absent in a complete fresh source scan; a rule disappearing in a partial scan is not proof. Actionable means a supported saved recipe exists, not merely that the LLM suggested one. Preserve per-finding identity, location and reasons. Include remaining findings in final results rather than silently dropping unplanned findings.

## Approach tradeoffs

Chosen implementation: deterministic bounded supplements using existing grounded resolver, recipe validation, migration engine, and receipt linkage. Re-running an unconstrained destination planner could change Java/framework intent; mutating the original plan invalidates resumability. Both are avoided. This is one cohesive full-run improvement with independently testable security, supplementation, and reporting modules.

## Validation

Unit tests for versions/ownership/relocations, source reporting coverage, append-only supplement digests/foreign receipt rejection, plan bounds and repeated findings, resume and final verification. Full suite and independent review before commit. No live Petclinic changes during implementation.
