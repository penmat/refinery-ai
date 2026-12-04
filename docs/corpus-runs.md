# Corpus runs

`run-corpus` runs profile migrations across a corpus of projects described in a YAML file. It is
mainly used to evaluate Refinery and to catch regressions after changing prompts or migration
architecture.

Unlike `migrate` and profile `run`, `run-corpus` enables AI repair by default. Pass
`--no-ai-patching` to disable it. Repair backend and coding-agent settings are forwarded to each
child profile run; see [Repair backends](repair-backends.md).

## Selecting projects

Run only projects whose IDs have never appeared in an earlier run summary:

```bash
uv run refinery run-corpus \
  evals/corpora/refinery-java8-spring-boot-test-corpus.yaml \
  --only-new \
  --no-ai-patching \
  --jobs 3
```

Run the known-good regression set (projects marked `baseline_test: true`):

```bash
uv run refinery run-corpus \
  evals/corpora/refinery-java8-spring-boot-test-corpus.yaml \
  --baseline-tests-only \
  --jobs 3
```

`--baseline-only` is an alias. Selections can be combined with `--project`, `--tier`, and
`--no-ai-patching`.

Projects marked as needing test configuration are skipped unless you pass
`--include-test-configuration-needed`.

## Applying several profiles in order

Repeat `--profile` in the required order. A project moves to the next profile only after the
previous one succeeds:

```bash
uv run refinery run-corpus \
  evals/corpora/refinery-java8-spring-boot-test-corpus.yaml \
  --baseline-tests-only \
  --profile spring-boot-3.2-java-17 \
  --profile spring-boot-3.5-java-21 \
  --jobs 3
```

## History and concurrency

- Run history is read from `.refinery/corpus-runs` by default. Use `--run-history PATH` for
  another location.
- `--jobs` runs isolated projects concurrently and defaults to `1`. Start with `2` or `3`; Maven
  and Gradle processes still share CPU, memory, disk, and dependency caches.

## Per-project verification

A corpus entry may set `verification_manifest: checks/startup.yaml`; the path is
relative to its corpus file. Checks flow through the normal modernization path
and are frozen before repairs. See [Independent migration verification](migration-verification.md)
for the reusable schema and [the evaluation coverage guide](../evals/generic-migration-verification.md)
for the pinned baseline corpus. Runtime evidence and remaining findings are
reported separately; a build alone does not establish behavior preservation.
