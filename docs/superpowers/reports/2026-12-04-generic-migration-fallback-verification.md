# Generic migration fallback verification

The general-purpose conversion and verified agent-fallback implementation is
complete. **The new implementation has not established 100% corpus migration
success.** Further migration runs and runtime probes stopped at the user's request.
Historical application successes are not proof for this implementation.

## Implementation

Production rules select supported library/API/configuration shapes, without
corpus project names or canned application source replacements. Unsupported
semantics carry explicit capability gaps to the configured repair backend;
source ownership and integrity failures remain terminal. Required external checks
are frozen with the plan and remain required through follow-up plans, receipts,
resume, objective satisfaction and publication. Deterministic and model repairs
share rollback and preservation of previously passing checks.

Missing independent verification now stops with an actionable message instead of
spending agent attempts that cannot establish success. Unpublished checkpoints
from failed attempts no longer contribute modernization prerequisite evidence.
The latter fix was also checked read-only against Newbee's saved failed run: its
Swagger handoff now accepts the two published receipts. No migration was rerun.

## Local regression evidence

The final integrated local suite passed **1,473 tests, with one skipped**, in
187.09 seconds. Ruff and mypy passed (174 source files). The tested merge was
`123aa3f`; the subsequent handoff commit changes documentation only. The receipt
and no-op-publication regression set separately passed 77 tests.

Independent review found eight core defects, all reproduced and fixed before
freezing the first production snapshot. Evaluation review additionally fixed
unpinned Mockito instrumentation, count-only combined inventories, an inadequate
H2 capability binding, and detached subprocess ownership. Evaluator controls
cover dirty source snapshots, exact testcase identities, input mutation, pinned
instrumentation and subprocess cancellation.

## Actual migration attempts

The retained feature worktree is
`/Users/matt/.codex/worktrees/generic-migration-fallback/refinery-ai`.
The fresh affected-project run is retained under that worktree at
`.refinery/corpus-runs/generic-affected-v1/`, using frozen production commit
`5d60ce15958bfc3e0a48c0d50d49cc5db9dfa316`, full mode, Java 21 and the approved
Pi/OpenRouter `moonshotai/kimi-k2.6` configuration. Source-file hashes, upstream
revisions, logs and the raw summary are preserved.

| Project | Observed outcome |
| --- | --- |
| Flight Booking | Interrupted intentionally after its saved plan exposed missing independent custom-identifier coverage. No successful migration claimed. |
| Petclinic | Interrupted intentionally to bind existing JPA insertion/relookup tests to its identifier obligation. No successful migration claimed. |
| Newbee API | Stopped at a documentation-prerequisite publication error. The generic receipt-filter fix passes local tests and the read-only artifact replay; no new end-to-end pass is claimed. |

The raw summary is 0/3 completed; `evaluation-interruptions.json` distinguishes the
two intentional stops from Newbee's observed error. The remaining nine projects
were not migrated with this implementation. All three runs recorded cleanup of
their temporary analysis containers. No further migration run was started after
the user's stop instruction.

## Independent oracle evidence

The evaluation builder preserves pinned upstream test bodies, mechanically adapts
necessary API imports, and requires exact executed testcase identities. Project
selection and application-specific fixtures live under `evals/` and test fixtures,
not production migration decisions. See `evals/generic-migration-verification.md`
for commands, capability scope and exclusions.

The new Blog schema oracle passed on pinned Java 8 upstream source and rejected
removed seed data and skipped initialization controls. It also rejected the
historical Java 21 candidate: that old build success hid missing seeds and a
composite key. The oracle covers three of four generated sequences; Authority's
sequence remains unverified, so it does not discharge the entire identifier gap.

Flight's custom identifier oracle passed the original Java 8 suite plus its new
persistence check (7/7). Wrong-prefix and duplicate-ID controls failed as intended.
Its JUnit5 adaptation has not run against a newly migrated candidate. Petclinic's
identifier binding requires 16 exact original JPA/Spring Data insertion and
relookup cases, limited to its shared IDENTITY mapping with HSQLDB.

## Remaining work and limits

A read-only audit of pinned upstream source identified these unresolved cases;
none was waived or converted into a passing result:

- Explicit IDENTITY mappings in Thymeleaf Shop, Blog REST API and Zfile currently
  receive conservative identifier gaps. Generic recognition of proven no-op
  mappings is a future improvement; no blanket verification binding was added.
- CRUD REST has implicit AUTO IDs on two entities; existing tests do not verify
  both insertion paths. Blog's fourth sequence also needs independent coverage.
- Kid Bank's application H2 dependency and separately scoped Flyway-plugin H2
  dependency trigger conservative ownership rejection. The OAuth and sequence
  helpers recognize their supported source shapes, but planning still needs a
  generic scoped-ownership correction.
- Shop remains excluded by the user's earlier decision. XXL's unexecuted external
  service tests, existing Zfile H2 files, cloud drives and other external services
  remain outside the recorded local runtime scope.

Checks certify only their recorded behavior. Unknown required behavior without an
adequate oracle stays unverified. Repair attempts conservatively freeze executable
test bodies and test-selection configuration; mechanical imports may change.
Gradle script changes require revised evidence because this guard cannot safely
classify executable build configuration. Security findings remain separate from
migration verification.
