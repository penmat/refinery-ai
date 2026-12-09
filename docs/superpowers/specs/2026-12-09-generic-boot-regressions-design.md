# Generic Boot migration regression recovery

Approved scope: recover previously working Petclinic behavior through generic repairs and an isolated end-to-end regression, authorized 2026-12-09.

## Approach
Use bounded, source-derived deterministic repairs. Restoring application-specific substitutions would violate the requested generality; relying entirely on an agent would leave ordinary deterministic migrations regressed. No application names, fixed domain properties, or known-source hashes select production behavior.

- Resolve literal JPA queries against explicit entity/column/relationship declarations, including inherited IDs. Rewrite only uniquely mapped scalar predicates in EntityManager.createQuery; preserve native SQL, parameter names, literals and unsupported queries.
- Restore explicitly declared Spring MVC routes with an additional trailing-slash spelling only when failed requests identify that route. Preserve method/security annotations and conditions; decline ambiguous mappings or custom path matching.
- If the replay reproduces the historical redundant remove-plus-bulk-delete failure, derive the deleted identity and supported entity metadata, avoiding broad persistence-context clear() or application-specific deletion ordering.
- Preserve existing generated DTO required/readOnly validation behavior and executable tests.

Acceptance: generic positive and refusal fixtures, all Python tests, lint/type checks, and a fresh separate-copy Petclinic migration with 171 original tests passing plus the seven existing behavior-preservation checks. Record exact historical source/checkpoint, recipe, target, run outcome, and limitations. Original checkouts/processes remain untouched. No model calls or publication required.

References: Spring Framework 6 upgrade guide (trailing-slash default changed); Hibernate 6 migration guide (HQL pass-through removed); Jakarta Persistence 3.1 bulk-delete semantics (context not synchronized, no cascades). Runtime checks must verify behavior beyond textual rewriting.

## Final supported boundaries

Java source analysis is deliberately bounded to single analyzable class declarations, literal mappings and known annotation ownership. Constant/dynamic mapping metadata remains unknown. Query receivers shadowed by locals are refused. Query edits preserve native SQL and values.

Route edits require a complete reported request path, a unique declared literal handler, and no visible path-specific Spring Security matcher configuration or custom path-matching setup. Method-only controllers participate in collision checks; array/unknown mappings cause refusal. Parameterized handlers can block conflicting aliases but are not rewritten.

Deletion repair requires the same getter-derived ID, an unconditional final bulk delete, no early-exit statements, and a plain leaf entity with no version, callbacks or relationship cascades. It evicts only that identity. It does not introduce general reordering of persistence operations.
