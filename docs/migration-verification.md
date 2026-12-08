# Independent migration verification

Ordinary explicit JPA `GenerationType.IDENTITY` mappings use Refinery's normal
baseline and migrated build/test verification; they do not require a custom
manifest solely for generated IDs. This includes numeric IDs declared on fields,
getters, and mapped superclasses using supported `javax.persistence` or
`jakarta.persistence` annotations. Plans record the declarations and explain that
existing tests do not establish independent persistence verification or identifier
coverage. A green build does not prove every database configuration behaves the same.

The classifier must understand all discovered generated-ID mappings. AUTO,
unrecognized sequences, named/custom generators, conflicting XML/configuration,
and ambiguous declarations retain the independent-check requirement.
Kotlin, Groovy, and Scala sources also retain that requirement in this Java-only
classifier, as do IDs redeclared in a subclass. Simple assigned numeric or string
IDs may coexist with supported generated IDs; they do not use a generator.
Existing supported legacy sequence handling is unchanged. Explicitly supplied checks
remain required even for otherwise supported IDENTITY mappings. To benefit from
the new classification, create a new plan; previously saved obligations remain
immutable. No database probes, schema edits, or generated tests are introduced.

Supply independent runtime or behavior checks explicitly when a migration needs more than a
successful build. Keep probe scripts and baseline expectations outside the candidate repository.
For example, save this as `/opt/migration-checks/checks.yaml`:

```yaml
schema_version: 1
checks:
  - id: startup-and-wiring
    command: [python3, /opt/migration-checks/startup.py, "{repository}", "{artifacts}"]
    capabilities: [dependency-cycle]
    required: true
    timeout: 120
    java: 21
    inputs:
      - startup.py
      - expected-response.json
```

```bash
uv run refinery run --repository /path/to/project --target-java 21 --mode full \
  --verification-manifest /opt/migration-checks/checks.yaml --apply
```

Commands are argument arrays executed without a shell. `{repository}` and `{artifacts}` expand
at execution. Input paths are relative to the manifest (or absolute); matching command arguments are
resolved to those frozen absolute input paths. Other command paths must be
executable from the candidate repository, so use absolute paths for external probe scripts.
List every probe and expectation file in `inputs`: planning freezes their SHA256 hashes, and
changed, missing, symlinked or candidate-owned inputs are rejected. A hash mapping may also be
supplied to assert previously captured hashes. JSON uses the same schema.

Required checks gate acceptance and bind to migration gaps with matching `capabilities`.
An optional check does not discharge a required gap, and a gap without independent verification
remains unverified even if the build passes. Saved plans retain the check definitions and hashes.
When running `--modernization-plan`, omit the manifest flag and unset
`REFINERY_MIGRATION_VERIFICATION_MANIFEST`; create a new plan to change the checks.
The configured repair backend, provider and budgets still apply; `--repair-mode disabled` keeps
agent-required gaps visible without invoking an agent. Omitting the manifest preserves existing
build-only behavior for migrations without capability gaps. Manifests apply to modernization
mode runs; profile runs reject them. Follow-up plans inherit the original frozen checks.

Repair attempts preserve existing executable test bodies and test-selection settings;
imports may change mechanically. Maven test-plugin configuration, test selectors, and
execution flags are protected. Gradle scripts are conservatively frozen during repairs
because their executable configuration cannot be classified reliably by this guard.
A repair requiring broader test/build changes remains unverified and needs a revised
migration plan with appropriate independent evidence. Both deterministic and agent
repairs roll back if they regress a previously passing required check.


## Corpus checks

A corpus project may set `verification_manifest: checks/startup.yaml`. Paths resolve
relative to the corpus YAML and are passed to its modernization child. Production
rules do not select checks by project name. The evaluation-only preparation tools
and their declared coverage are documented in
[the corpus verification guide](../evals/generic-migration-verification.md).

Missing required verification stops before spending agent attempts. Add appropriate
checks and create a new plan; the repair agent cannot certify its own changes.
