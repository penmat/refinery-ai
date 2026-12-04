# Runtime documentation verification

From the repository root with the project Python environment active:

```sh
python evals/verify_swagger_documentation.py --offline
```

Omit `--offline` to let Maven download missing public dependencies. The fixture
pins Java 21, Spring Boot 3.5.16 and Springdoc 2.8.9. It needs Maven and a Java 21
JDK. The harness resolves an installed Java 21 JDK independently of the launch
`JAVA_HOME`, checks the selected Java executable, and supplies that environment to
Maven. Every test application also asserts its actual JVM is Java 21 and records
`java-runtime.json`; the aggregate report includes the selected JDK and observed
runtime version. All generated sources, Maven build files, test reports, logs, and endpoint
JSON are written into a new `.refinery/swagger-runtime/<timestamp>/` directory.
`--output` accepts an explicit new directory. Existing output directories are
refused, so reruns cannot replace earlier evidence.

The script copies this fixture and the original corpus configuration, applies
the production `convert_source(..., version=2)` entry point, compiles all generated
Java, starts a real embedded Spring MVC server on a random local port, and sends
an HTTP request to the default `/v3/api-docs`. No canned OpenAPI document or mock
documentation implementation is used. The original configurations come from the
pinned corpus snapshots described in the design document.

Three separate applications exercise:

* Flight Booking's original configuration, including all original Info literals.
* Newbee Mall's original configuration, optional global token header, and ignored
  `MallUser` and `AdminUserToken` argument types.
* A disposable Flight configuration with its Ant selector narrowed from `/**`
  to `/api/**`, proving path exclusion independently of package exclusion.

Each application executes five tests. Assertions check metadata, exact documented
paths, registered but undocumented negative routes, Unicode and escaped annotation
text, tags, operation/query/property descriptions, headers and ignored arguments.
The real router retains excluded routes; documentation filters must not remove
application behavior. The resulting document is retained as `api-docs.json` and
JUnit XML remains in `target/surefire-reports`. `report.json` distinguishes compile
failure (zero executed tests) from executed failures or skipped tests. A passing
scenario requires exactly five executed tests with zero failures/errors/skips.

To reproduce the failing target-stack baseline without conversion:

```sh
python evals/verify_swagger_documentation.py --offline --baseline --scenario flight --scenario newbee
```

This command is expected to exit 1 because original Springfox imports and legacy
Swagger annotations cannot compile against the target Springdoc dependency stack.
Its reports do not claim that JUnit tests executed.

These controllers are representative test fixtures with the corpus's annotation
and argument shapes. The Newbee argument classes expose fields deliberately so
accidental argument expansion becomes observable. They do not include databases,
service implementations, authentication interceptors, or the complete source
applications. Passing this fixture establishes documentation conversion/runtime
behavior only. Actual corpus migration and application-level checks remain
separate evidence.
