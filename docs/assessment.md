# Assessment

`analyze` combines discovery, the context graph, a bounded folder structure, and a deterministic
modernization assessment in one pass.

```bash
uv run refinery analyze /path/to/java-project
uv run refinery analyze /path/to/java-project --json
uv run refinery analyze /path/to/java-project --output architecture-summary.md
```

## Outputs

| File | Contents |
| --- | --- |
| `.refinery/assessment.md` (or `.json` with `--json`) | Latest rendered assessment |
| `.refinery/summary.md` (or `.json`) | Latest summary |
| `.refinery/assessments/` | Immutable assessment history |
| `.refinery/assessments/<assessment-id>.report.*` | Historical rendered reports |
| `.refinery/assessments/<assessment-id>.comparison.*` | Comparison reports |
| `.refinery/dependencies/osv-findings-<assessment-id>.json` | Full OSV findings for a run |

## Baselines and comparison

```bash
uv run refinery analyze /path/to/java-project --name baseline
uv run refinery analyze /path/to/java-project --compare baseline
```

## SonarQube

SonarQube analysis is optional and on by default. Refinery starts a temporary local Community
Build container bound to loopback, imports its evidence, and removes it afterward. The first run
downloads the pinned image if it is not cached.

If Docker or the scan is unavailable, the lightweight assessment still completes and records the
SonarQube diagnostic. Disable all Docker activity with `--no-sonarqube`.

For Gradle projects that do not configure `org.sonarqube`, Refinery injects a pinned scanner plugin
through a temporary init script. It does not edit target build files.

## Dependency health

Dependency analysis is optional and on by default. Refinery asks Maven or Gradle for the resolved
runtime graph, including transitive versions, converts each component to a versioned Maven Package
URL, and queries the OSV batch API. A build-resolution or OSV failure is reported, and Dependency
Health is left unassessed. Disable it with `--no-dependencies`.

Readable reports show aggregate OSV counts only. Complete findings are saved per run, and the
report prints the file path.

OSV requests use the bundled `certifi` CA store. On a network that intercepts TLS, add the
private certificate to the trust chain if possible. As a temporary fallback,
`--no-osv-verify-ssl` disables certificate verification for OSV and records a warning in the
assessment.

## Context graph

Planning and run commands rebuild the context graph automatically. CodeGraph builds a local SQLite
index, which Refinery reads in read-only mode and exports into its normalized graph:

```text
.codegraph/
└── codegraph.db
.refinery/context/
└── context-graph.json
```

The normalized graph keeps file, line, relationship, metadata, and provenance fields. Provider
artifacts are kept for diagnostics.

Beyond CodeGraph's symbols and cross-file relationships, semantic providers add:

- **Spring:** beans, dependency injection, HTTP endpoints, configuration, persistence mappings,
  Kafka listeners, and cache usage
- **Infrastructure:** database drivers and SQL migrations, Kafka clients and configuration, and
  Redis templates, keyspaces, and connection configuration

Ask questions about the graph directly:

```bash
uv run refinery graph \
  "Which services depend on the persistence layer?" \
  --repository /path/to/java-project
```
