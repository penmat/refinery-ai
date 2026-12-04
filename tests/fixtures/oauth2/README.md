# Legacy Google OAuth2 login

The source fixture contains the observed legacy configuration and user-info extractors
from Kid Bank at commit `bb6376d` (Apache 2.0, license included). Python tests
exercise the migration boundary. The runtime check runs the compiled application
and its actual principal and role lookup code.

With the project Python environment and a completed Maven test build, run

```sh
python tests/fixtures/oauth2/runtime/verify_login.py /path/to/kid-bank /tmp/new-kid-bank-evidence
```

The input Maven Surefire report supplies the real classpath and JDK. All generated
probe classes and logs go under the new output directory. The provider and server
bind to loopback, with synthetic OAuth and messaging credentials, an in-memory H2
database and balance-change notifications disabled. The application runs its own
schema migration by default. Pass `--isolated-schema` to isolate OAuth behavior
from a separate database migration problem; it lets Hibernate create a disposable
schema and disables Flyway for that run. The probe saves two profiles through the
application repository and verifies both generated identifiers can be reloaded.

The probe checks the original login callback, authorization scopes, form credentials,
Google UserInfo request and three logged-in session principals. It verifies access to
the parent deposit page for each user, requires missing/invalid CSRF on a parent
POST to return 403, posts the real CSRF token to logout and checks
that the session again requires login. Its extra controller exposes test session
details inside this disposable application. The provider creates a local signing
key and returns its public keys and synthetic UserInfo to the real OAuth client.
The legacy and migrated applications use the same assertions.
