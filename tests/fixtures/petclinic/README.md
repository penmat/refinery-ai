# Petclinic migration preservation checks

These seven checks supplement the original 171 tests. Copy them into an isolated
migrated spring-petclinic-rest checkout, retaining their declared Java packages:

```sh
cp /path/to/refinery-ai/tests/fixtures/petclinic/GeneratedDtoValidationPreservationTest.java \
  src/test/java/org/springframework/samples/petclinic/
cp /path/to/refinery-ai/tests/fixtures/petclinic/PetTypeDeletion*PreservationTest.java \
  src/test/java/org/springframework/samples/petclinic/service/clinicService/
mvn -DargLine=-javaagent:$HOME/.m2/repository/org/mockito/mockito-core/5.17.0/mockito-core-5.17.0.jar clean test
```

Use Java 21 and the Boot 3.5.16 managed Mockito 5.17.0 dependency. The explicit
Mockito agent avoids self-attachment restrictions in sandboxed test environments.
The real JPA and Spring Data JPA/HSQLDB profiles run; no repository mocks are added.

Provenance: original corpus revision `517a399`, pre-Boot-3 checkpoint `67b8817`,
faulty Boot migration `0121f9c`, previously published `71e85eb`. The original
`src/main/resources/api-docs.yml` requires PetType.id and User.username, while
PetType.name and User.password remain optional. Generator 5.2.1 annotated the
required/readOnly PetType.id with `@NotNull`; generator 6.6.0 drops that annotation.
The bounded repair restores its Jakarta field annotation using the vendor
extension without changing any required list. The DTO tests verify that behavior;
the existing User controller tests continue to exercise the service's roles check.

The deletion tests prove that unrelated managed veterinarian updates survive a
pet-type deletion and that a detached input does not leave a stale cached type.
Both tests run under both persistence profiles. The earlier `EntityManager.clear()`
repair fails the unrelated-entity checks. Evicting the deleted type's managed
identity passes without clearing unrelated transactional work.
