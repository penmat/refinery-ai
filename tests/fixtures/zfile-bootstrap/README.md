# Zfile H2 and drive bootstrap fixture

Actual Zfile Java sources from the runtime diagnostic checkout at `62b021e35be5161ac44765c2cecc331f3528b60d`, based on published Boot candidate `e14e950394d5e20ac7bda71a6b1b94f39ef76637`. The single diagnostic `@org.springframework.context.annotation.Lazy` line is removed from DriveConfigService to retain the failing source shape. Other fixture source is unchanged. `sha256.json` freezes the retained bytes.

The regression suite builds minimal POM/YAML owners around these actual classes. It verifies the exact URL and injection-edge edits, source preservation, unknown-owner rejection, original H2 1.4.197 and Java checkpoint 1.4.200, post-rewrite driver enforcement, historical saved plans and normal full-plan composition.

Run `.venv/bin/pytest --no-cov tests/test_legacy_drive_bootstrap_support.py`. These are Python source/planning tests. Actual Java21 application startup/HTTP/auth/file/restart proof is in the ignored `.refinery/real-project-runs/zfile-runtime-audit` evidence, not reproduced by this unit command. No test here opens user databases. Existing H2 1.4 files require manual offline export/import into a new H2 2 database before startup; preserve backups and original files.

`pom.boot-3.5.16.xml` is the exact published POM at `009627416ccdd79242595927cdb6206a23ff6525`. It retains unrelated httpclient5 dependency management. The ownership regression permits that resolved coordinate while rejecting aliased/unknown H2 management and duplicate version elements.
