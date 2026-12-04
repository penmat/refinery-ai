# Newbee application startup compatibility probe

```sh
python evals/verify_newbee_startup.py \
  --repository /absolute/path/to/migrated/newbee-mall-api \
  --output /absolute/path/to/new/evidence
```

The helper copies the input checkout without build output, records source hashes
and the input commit, and adds only `NewbeeApplicationStartupTest`. It selects
Java 21 and runs exactly the two named startup tests. Existing application files,
resources and tests remain unchanged. `--offline` uses only cached Maven artifacts.

The actual `NewBeeMallAPIApplication` performs its normal component scan, including
real controllers, services, token resolvers, MVC configuration and MyBatis mappers.
No service or mapper is mocked. The only replacement is a test datasource whose
connection methods throw before attempting any connection. Original application
properties, including credentials, are not loaded; the test restores only the
public mapper XML resource location and disables SQL initialization.

Assertions require all 13 actual mappers, a real mapped SQL statement loaded from
XML, and all 62 original method/path combinations in a real HTTP `/v3/api-docs`
response. The two original request-body descriptions are also checked. Artifacts
record actual dependency/JVM versions, mapper names, OpenAPI JSON, zero connection
attempts, source provenance, exact test identities and Surefire results.

This probe reproduced the Boot 3.5.16 / MyBatis starter 2.2.2 startup failure:
`Invalid value type for attribute 'factoryBeanObjectType': java.lang.String`.
The production dependency-upgrade replay to starter 3.0.5 passed both tests while
preserving all 120 application Java files and 16 resources. Official compatibility
sources are the [MyBatis requirements table](https://mybatis.org/spring-boot-starter/mybatis-spring-boot-autoconfigure/)
and [3.0.5 release](https://github.com/mybatis/spring-boot-starter/releases/tag/mybatis-spring-boot-3.0.5).

Passing establishes application startup, mapper registration and documentation
behavior with a dummy datasource. It does not establish SQL execution, database
schema/transaction correctness, or login/authorization behavior.
