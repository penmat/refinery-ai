# Spring Thymeleaf Shop access regression

`SecurityAccessPreservationTest.java` exercises the actual application, controllers,
Spring Security filters, user-details service and in-memory H2 database. It adds no
service mocks. Three authorization checks use Spring Security's test user support;
the login check authenticates the application's seeded `mroz` user with its password.

Provenance: corpus `spring-thymeleaf-shop`, original revision `4b5e59f`, Java 21 /
Boot 2.7 checkpoint `b627e41`, faulty Boot upgrade `d3d625e`, published `a8a2be6`.
The original configuration has no catch-all authorization rule. A pi repair added
`anyRequest().authenticated()`, making the custom login, error and registration
pages redirect anonymous users to the login page. The original nine checks pass;
that published version fails the three public-page checks. The deterministic
candidate preserves the original authorization engine and explicit user-details
registration, and passes all nine checks without adding blanket permit rules.

Run against a disposable checkout with Java 21 and Maven:

```sh
cp /path/to/refinery-ai/tests/fixtures/security/SecurityAccessPreservationTest.java \
  src/test/java/online/patologia/shop/SecurityAccessPreservationTest.java
mvn -Dtest=SecurityAccessPreservationTest test
```

For the Boot 3.5.16 candidate in a sandbox that prevents Mockito self-attachment,
pass its managed Mockito 5.17.0 JAR as a test JVM agent:

```sh
mvn -Dtest=SecurityAccessPreservationTest \
  -DargLine=-javaagent:$HOME/.m2/repository/org/mockito/mockito-core/5.17.0/mockito-core-5.17.0.jar \
  test
```

Assertions cover anonymous GET `/login.html`, `/login-error.html` and `/user/new`,
anonymous denial of `/panel`, USER denial of `/panel` and `/product/new`, and real
password login. Existing application tests remain in place. Retaining
`authorizeRequests` is intentional for Spring Security 6 compatibility; migration
to Security 7 needs a separate authorization-preserving change.

The last two assertions exercise the actual index template: USER cannot see the administrator link, while ADMIN can. The Boot companion migration replaces the Security 5 dialect with the exact Security 6 dialect version resolved from the destination BOM.
