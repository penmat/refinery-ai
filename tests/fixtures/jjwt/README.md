# Legacy JWT runtime preservation

These tests invoke the real `JwtTokenProvider` from coma123/spring-boot-blog-rest-api,
source revision `29a2558f5dfe9d65cd4ac8f23184f27ce939d0aa`, migrated Boot checkpoint
`0b0e1adcb498ff4bed916f79a519039523461414`. They need no application context,
database credentials, repository mocks, or network calls.

Copy the Java file to `src/test/java/com/sopromadze/blogapi/` in an isolated clone,
then run `mvn -o -Dtest=JwtCompatibilityAuditTest test` using Java 21.

The published candidate fails issuing tokens because JJWT 0.9.1 requires
`javax.xml.bind.DatatypeConverter`. Java 21 preparation relocated JAXB coordinates;
Boot 3 then managed the Jakarta API at 4.x, removing that class. Restoring the
original javax JAXB 2.3.1 API alongside Jakarta preserves issuance, signature
rejection, and expiry rejection. The saved Boot companion option covers the full
Java 21/Boot 3 migration; it does not repair arbitrary Java-only migrations or
upgrade JJWT itself. Existing JWT advisories remain separate findings.
