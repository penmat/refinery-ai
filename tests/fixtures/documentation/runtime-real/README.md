# Verify the actual migrated applications

Run only after the corresponding migration has finished. From the Refinery root:

```sh
python evals/verify_migrated_swagger.py \
  --project flight \
  --repository /absolute/path/to/completed/flight-booking \
  --output /absolute/path/to/new/flight-documentation-evidence

python evals/verify_migrated_swagger.py \
  --project newbee \
  --repository /absolute/path/to/completed/newbee-mall-api \
  --output /absolute/path/to/new/newbee-documentation-evidence
```

`--offline` restricts Maven to its existing cache. Java 21 is selected through
Refinery's JDK resolver and checked both before Maven and inside the actual test
JVM. The test records and checks the project's actual Boot 3.5 and Springdoc 2.8
versions; it does not replace the project's dependencies with fixture versions.

The input checkout is read only. The output must be a new directory outside it.
The verifier records the input commit, Git status and SHA-256 hashes of the POM,
application sources/resources, original test sources and Maven configuration.
It copies the repository without prior build output, then adds this JUnit test.
No original source, dependency, configuration or test is edited or deleted.
A clean Maven compile builds the actual migrated application and test sources;
Surefire runs only `refinery.verification.RealDocumentationTest`. The original
unit suite is not executed by this separate documentation evaluation.

The test starts a real embedded MVC server with every actual application REST
controller (four Flight controllers or fifteen Newbee controllers), their actual
DTOs and the migrated Swagger configuration. It sends a real HTTP request to the
default `/v3/api-docs`. Five executed tests verify:

* Original metadata, including Flight's contact/license/terms literals.
* Every original HTTP method/path in both the real router and generated document, plus a
  deliberately registered controller outside the selected package that must
  remain undocumented.
* Real operation/parameter annotations and response schemas. Newbee's actual
  search, goods-detail and goods-property descriptions are asserted literally.
* Optional string token headers on every Newbee operation and absence of ignored
  authentication arguments in its search and administrator-profile operations.
* Documentation generation does not invoke the recorded service doubles.

The context uses the real Boot/Springdoc/MVC implementation and compiled
controllers/configuration. It deliberately omits whole-application scanning,
database/JPA/MyBatis auto-configuration, data loaders, service implementations,
authentication handlers and application MVC overrides. Only injected application
service/converter collaborators receive Mockito doubles; framework collaborators
such as the multipart resolver remain real. The copied authentication and MVC
source files are preserved unchanged. This isolates documentation generation and
makes no claim about database, business, login or production middleware behavior.

The frozen `baselines/flight.json` and `baselines/newbee.json` inventories come
from original commits `70b0d9fee1e78a5df7bdebe388430756cfa1956f` and
`0879d5a1fac0c2a42c99eaf70d8b2f6e92aa05a4`. They contain all eight Flight
operations and all 62 Newbee operations, every controller name, the original
controller-source SHA-256 hashes, and each operation's originating controller.
Comments are excluded and literal class/method mapping paths are combined;
there are no trailing slash or unconstrained-method mappings in these originals.
The copied `baseline.json` and its hash are retained with each run. Both Java
assertions and the Python report gate independently compare live mappings and
OpenAPI paths against this original inventory, so deleting an endpoint during
migration cannot make two incomplete inventories agree.

Evidence includes `baseline.json`, `provenance.json`, `runtime.json`, `java-version.txt`,
`controllers.json`, `mocked-collaborators.json`, `registered-routes.json`,
`documented-routes.json`, `api-docs.json`, `maven.log`, the actual Surefire XML, and
`report.json`. Success requires Maven exit zero, the exact `refinery.verification.RealDocumentationTest`
suite, and all five expected test names/classes executed exactly once with zero
failures, errors or skips. All six MVC JSON artifacts are mandatory and must
contain valid, mutually consistent data; the actual runtime must report Java 21.
Unrelated Surefire suites and aggregate test totals cannot establish success. The verifier rechecks both original and
copied source hashes after execution, rejecting stale or modified inputs.
