# Zfile runtime comparison

This macOS diagnostic launches the real Zfile application on loopback. It creates a disposable Git clone, private home directory, H2 database and local-file drive for every run. It checks installation, Sa-Token login and logout, admin access, seeded configuration, a byte-for-byte file download, database persistence after restart and an authenticated WebDAV listing. It also records the methods advertised for the WebDAV folder and file.

Use Python 3, Maven and a local clone of Zfile with the requested revisions. Maven must have the application's compile/runtime dependencies and the Maven Dependency Plugin 3.8.1 cached because the build runs offline. The probe uses macOS `sandbox-exec`. The Maven and JDK paths must be absolute. Use a new output directory for each invocation. The Java 21 SDK directory must be named `21-tem` for the three supplemental request-policy controls to run in this frozen fixture.

First capture the legacy reference with Java 11. The original revision is `082bb0721372208dbd94b3d85c28baeb63c12740`.

```sh
python3 zfile_probe.py --source "$ZFILE_REPO" \
  --revision 082bb0721372208dbd94b3d85c28baeb63c12740 \
  --jdk "$JAVA11" --maven "$MAVEN" --output "$EVIDENCE/original"
```

Then compare a migrated revision with Java 21.

```sh
python3 zfile_probe.py --source "$ZFILE_TARGET_REPO" \
  --revision "$ZFILE_TARGET_SHA" --jdk "$JAVA21" --maven "$MAVEN" \
  --output "$EVIDENCE/target" --expect "$EVIDENCE/original/result.json"
```

Require process exit zero and `status: completed` with 25 observations in `result.json`. Compare the folder and file method inventories in both `webdav-policy.json` files. The target report also records rejections for the DAV method on two unrelated paths and an unsupported method on the DAV path. The original public local drive does not establish a policy for anonymous reads. The comparison checks authenticated reads and uses separate JSON fields to record that limit.

The probe verifies a fresh installation and a restart against the newly created database. Upgrading a database from an earlier H2 file format requires separate evidence. It uses generated throwaway credentials and synthetic data. Evidence directories contain the private database and must stay out of source control.
