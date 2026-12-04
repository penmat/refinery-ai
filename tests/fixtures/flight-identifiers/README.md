# Flight custom identifier oracle

This oracle is derived from upstream `sameerean/flight-booking` revision
`70b0d9fee1e78a5df7bdebe388430756cfa1956f`, not a historical migrated result.
The three entity mappings select `StringSequenceIdGenerator` with `FL`, `PS`,
and `FB` prefixes. The original generator finds the maximum numeric suffix in
that entity's persisted IDs and returns the same prefix with maximum plus one.

The test starts the actual Spring application and its data loaders. It verifies
all seeded IDs (`FL-1` through `FL-19`, `PS-1` through `PS-20`, and `FB-1` through
`FB-27`), then commits two new flights, passengers, and bookings through the actual
JPA repositories. The expected new IDs are `FL-20/21`, `PS-21/22`, and `FB-28/29`.
A third transaction reloads the bookings and verifies passenger identities,
booking-flight membership, inverse flight-booking membership, and the repository
lookup by passenger. Final ID inventories prove that the original records survived
and the six new identities are distinct.

The fixture uses the normal mocked web test environment, with no HTTP listener.
It supplies a random in-memory H2 database name solely to isolate its data from
other tests. It does not replace the generator, entity mappings, data loaders,
Hibernate settings, or seed resources. This is a serial allocation/persistence
contract; it makes no concurrency-safety claim about the upstream max-plus-one
algorithm.

## Fixture versions and execution

Install exactly one fixture at
`src/test/java/com/dxbair/services/flightbooking/test/FlightIdentifierPreservationTest.java`
in a disposable checkout. Use the `junit4` version for upstream Java 8/Boot 2.0;
use the `junit5` version for Java 21/Boot 3 candidates. The two frozen files differ
only by replacing the JUnit Test import and removing the JUnit4 SpringRunner
annotation/imports. AssertJ assertions and every test/helper body are identical.
`provenance.json` records the exact substitutions and both hashes.

```sh
JAVA_HOME=/absolute/path/to/jdk \
  /absolute/path/to/maven/bin/mvn --offline --batch-mode test \
  -Dtest=com.dxbair.services.flightbooking.test.FlightIdentifierPreservationTest \
  -DskipTests=false -Dmaven.test.skip=false -DfailIfNoTests=true
```

Require Maven exit zero and exactly one unskipped Surefire testcase:

```text
com.dxbair.services.flightbooking.test.FlightIdentifierPreservationTest.customPrefixesRemainUniqueAndRelationsReloadAcrossTransactions
```

For the combined evaluator check, add the original `ApplicationTests` and
`BookingTest` classes to the comma-separated `-Dtest` argument. This exact combined
selection is baseline-proven at seven passing testcase identities. The original
HTTP tests use a random port; the new oracle uses no web port and its own random
database. Require all seven original-plus-oracle testcase identities with no skips.

## Captured proof, 2026-12-04

Maven 3.9.16 and Zulu Java 1.8.0_504 ran disposable `git archive` copies in
`/tmp/refinery-flight-identifiers-20261204`. The historical source checkout was
read-only. The first sandboxed Surefire attempt terminated its fork before running
any tests and is not baseline proof. The permitted run below used the same source
and fixture. No migrated candidate supplied any baseline expectations.

| Run | Tests | Failures | Errors | Skips | Result |
| --- | ---: | ---: | ---: | ---: | --- |
| Pinned upstream, oracle only | 1 | 0 | 0 | 0 | Baseline passed |
| Pinned upstream, original six plus oracle | 7 | 0 | 0 | 0 | Combined baseline passed |
| Wrong prefix on newly allocated Flight after seeds | 1 | 1 | 0 | 0 | `WRONG-20` rejected instead of `FL-20` |
| Reuse existing booking ID after seeds | 1 | 0 | 1 | 0 | Duplicate `FB-27` rejected by actual persistence |

Both mutations affect only a disposable copy's generator after seed creation,
so application startup and the initial seed inventories still succeed. They
exercise the new allocation and persistence checks, not a failing context setup.
The JUnit5 adaptation is mechanically checked; these baseline runs use JUnit4.
Frozen source hashes, testcase identities, failures, log hashes, and commands are
recorded in `provenance.json`. New migration results must be recorded separately.
