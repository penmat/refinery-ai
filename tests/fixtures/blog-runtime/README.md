# Blog H2 schema and seed oracle

`BlogSchemaSeedPreservationTest.java` is an independent runtime oracle for the
`h2-schema` capability of `skarware/spring-boot-blog-app`. Its expectations come
from upstream revision `28b0f6b477a37fa329e18c3591e62f0deb9ac4f0`, the revision
pinned in `evals/corpora/refinery-java21-baseline.yaml`. They do not come from a
migrated candidate. `provenance.json` pins the upstream resource/model hashes,
the fixture bytes, exact testcase identities, and observed baseline/control results.

The test starts the actual application with `@SpringBootTest` and uses its own
`JdbcTemplate`, datasource, and JPA repositories. It does not execute replacement
SQL, override initialization locations, or create/fix schema and seed data. Each
test runs in a transaction that rolls back its changes.

It verifies:

- Every declared column, NOT NULL requirement, primary key, foreign key, and the
  username/authority unique indexes across the five upstream tables.
- Exact seeded user IDs, names, enabled values and fixture password hashes;
  authority IDs/names and user-role assignments; post IDs/authors/titles/dates;
  and all six comment IDs, authors, parent posts and bodies. It also checks that
  post bodies are nonempty and comment timestamps exist.
- Actual `saveAndFlush` of a new user, post and comment. Each starts at ID 10 as
  declared by the upstream sequence generators, persisted relationships survive,
  timestamps are assigned, and the original rows remain present.

The three required, unskipped testcase identities are:

```text
org.martynas.blogapp.BlogSchemaSeedPreservationTest.originalSchemaConstraintsSurvive
org.martynas.blogapp.BlogSchemaSeedPreservationTest.originalSeedIdentitiesRolesAndRelationshipsSurvive
org.martynas.blogapp.BlogSchemaSeedPreservationTest.generatedIdsPersistNewUserPostAndCommentWithoutCollidingWithSeeds
```

## Running in a disposable checkout

Copy the fixture into the disposable application's
`src/test/java/org/martynas/blogapp/BlogSchemaSeedPreservationTest.java`. Keep the
frozen fixture outside the candidate, and do not replace an existing test. Run
only this test in a fresh JVM/database so its sequence expectations are stable.
Use Java 8 for the pinned upstream baseline and Java 21 for migrated candidates.
The same fixture compiles and executes on both; no Java or Jakarta adaptation is
needed because it uses Spring, JDBC, and unchanged application model interfaces.

```sh
JAVA_HOME=/absolute/path/to/jdk \
  /absolute/path/to/maven/bin/mvn --offline --batch-mode test \
  -Dtest=org.martynas.blogapp.BlogSchemaSeedPreservationTest \
  -DskipTests=false -Dmaven.test.skip=false -DfailIfNoTests=true \
  -Dh2.bindAddress=127.0.0.1
```

The upstream application unconditionally starts an H2 TCP server on port 9092.
The last flag confines it to loopback without changing SQL/JPA behavior. Run
these checks serially with that port free and permission for a loopback listener.
Do not kill another process using the port. Maven dependencies must be cached.
Require Maven exit zero and fresh Surefire XML containing exactly the three
identities above, with zero failures, errors, or skips. A green `contextLoads`
test is insufficient.

## Captured proof, 2026-12-04

All runs used fresh `git archive` copies in
`/tmp/refinery-blog-oracle-20261204`, Maven 3.9.16, and the same frozen fixture.
The original and historical evidence checkouts were unchanged. The initial
sandboxed baseline was unable to bind port 9092; it is an infrastructure failure,
not baseline proof. The subsequent permitted loopback run is the passing baseline.

| Source/control | Runtime | Tests | Failures | Errors | Skips | Result |
| --- | --- | ---: | ---: | ---: | ---: | --- |
| Upstream `28b0f6b` | Zulu 1.8.0_504 | 3 | 0 | 0 | 0 | Baseline established |
| Upstream, original `contextLoads` plus oracle | Zulu 1.8.0_504 | 4 | 0 | 0 | 0 | Combined evaluator invocation established |
| Upstream, delete only seeded comment ID 6 | Zulu 1.8.0_504 | 3 | 2 | 0 | 0 | Missing row rejected |
| Upstream, add `-Dspring.datasource.initialization-mode=never` | Zulu 1.8.0_504 | 3 | 3 | 0 | 0 | Skipped initialization rejected |
| Historical migration `fcde35aee6a3b0630efc6fc2a22ab9ba50a9a5d0` | Temurin 21+35-LTS | 3 | 3 | 0 | 0 | Historical negative candidate |

The removed-row control fails the exact comment inventory and final row count.
The skipped-initialization control fails the user inventory, the
`users_authorities` composite primary key, and final row count. The historical
Boot 3.5.16 candidate has the same missing seeds and composite key. Its application
context starts, demonstrating why `contextLoads` did not preserve this behavior.
The historical run is **not evidence of a migration produced by the new code**.

Raw log paths, SHA-256 hashes, Surefire XML hashes, and each testcase's result are
recorded in `provenance.json`. This oracle does not establish HTTP authorization,
exact long post-body content, every database type/length, or upgrades of existing
persistent H2 database files. Those require separate checks.

The evaluator's combined invocation is also baseline-proven: set `-Dtest` to
`org.martynas.blogapp.SpringMvcBlogAppApplicationTests,org.martynas.blogapp.BlogSchemaSeedPreservationTest`
and require those three oracle identities plus
`org.martynas.blogapp.SpringMvcBlogAppApplicationTests.contextLoads`. Its fresh
Java 8 run executed all four tests with no failures, errors, or skips.
