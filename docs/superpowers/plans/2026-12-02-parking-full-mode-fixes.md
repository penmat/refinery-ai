# Parking full-mode fixes

User authorized fixing prerequisite version parsing and monitor blocking reasons, then merging these fixes and full-remediation commit 4c4ee9c into local main.

## Diagnosis and design

Parking-api's saved plan c3b530dea07f4a009d5ca5d9fdb0474a was blocked by numeric prerequisite ordering rejecting Spring Boot 2.2.6.RELEASE. Normalize only the stable .RELEASE suffix for ordering; keep original coordinates and reject other qualifiers. Do not infer compatibility from a stripped version.

Monitor completion events previously stored needs_review without the result message. Record that message in the existing failure_reason field for both initial planning and saved blocked plans. Show the current generation's terminal reason in the run summary and reasons in activity history. Keep graph nodes unchanged. Rebuild packaged static assets.

## Execution and verification

- Regression tests first reproduced the version rejection and missing new/saved-run event reasons.
- UI regression first reproduced the missing blocking-reason display.
- Focused backend tests: 33 passed.
- Monitor tests: 35 passed; TypeScript/Vite production build passed.
- Ruff and mypy passed.
- Independent review found no blocking code issues.
- Full backend suite and merged-main checks recorded in the task completion message.

The separate Lombok failure during the pre-migration Sonar scan is not addressed by these fixes. No live parking-api migration was run.
